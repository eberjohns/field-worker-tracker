"""Batch 10 C: public holidays as ranges, the moon-sighting flag, Admin-only writes, payroll lock."""

import io
from datetime import date, timedelta
from uuid import uuid4

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.attendance.models import AttendanceRecord
from fw.modules.imports import ImportService, generate_import_template_bytes
from fw.modules.payroll.models import PayrollRecord, PayrollRun
from fw.modules.settings.models import PublicHoliday
from tests.test_batch6_features import (
    create_user_with_token,
    db_required,
    get_admin_user_and_token,
)
from tests.test_dec57_scope import _person

pytestmark = [pytest.mark.asyncio, db_required]


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t")


async def _headers(role: str = "ADMIN") -> dict[str, str]:
    async with async_session_factory() as session:
        if role == "ADMIN":
            _, token = await get_admin_user_and_token(session)
        else:
            _, token = await create_user_with_token(session, role)
    return {"Authorization": f"Bearer {token}"}


def _free_start() -> date:
    """A random 2090s date so tests never meet each other's holidays."""
    return date(2090, 1, 1) + timedelta(days=int(uuid4().hex[:6], 16) % 3000)


async def _rows(country: str, start: date, end: date) -> list[PublicHoliday]:
    async with async_session_factory() as session:
        return list(
            (
                await session.execute(
                    select(PublicHoliday)
                    .where(
                        PublicHoliday.country == country,
                        PublicHoliday.holiday_date >= start,
                        PublicHoliday.holiday_date <= end,
                    )
                    .order_by(PublicHoliday.holiday_date)
                )
            )
            .scalars()
            .all()
        )


async def test_range_create_edit_and_remove() -> None:
    h = await _headers()
    start = _free_start()
    async with _client() as c:
        r = await c.post(
            "/api/v1/public-holidays",
            headers=h,
            json={
                "holiday_date": str(start),
                "to_date": str(start + timedelta(days=2)),
                "name": "Eid Test",
                "country": "AE",
                "is_tentative": True,
            },
        )
        assert r.status_code == 201, r.text
        created = r.json()
        assert [x["holiday_date"] for x in created] == [
            str(start + timedelta(days=i)) for i in range(3)
        ]
        assert all(x["is_tentative"] for x in created)

        # A day already taken is refused.
        dup = await c.post(
            "/api/v1/public-holidays",
            headers=h,
            json={"holiday_date": str(start + timedelta(days=1)), "name": "X", "country": "AE"},
        )
        assert dup.status_code == 409 and dup.json()["code"] == "DUPLICATE_HOLIDAY"

        # Move the range one day later, rename it and clear the flag, in one step.
        r = await c.put(
            "/api/v1/public-holidays/group",
            headers=h,
            json={
                "ids": [x["id"] for x in created],
                "from_date": str(start + timedelta(days=1)),
                "to_date": str(start + timedelta(days=3)),
                "name": "Eid Al Test",
                "is_tentative": False,
            },
        )
        assert r.status_code == 200, r.text
        rows = await _rows("AE", start, start + timedelta(days=5))
        assert [x.holiday_date for x in rows] == [start + timedelta(days=i) for i in (1, 2, 3)]
        assert {x.name for x in rows} == {"Eid Al Test"} and not any(x.is_tentative for x in rows)

        # Remove the whole holiday.
        r = await c.delete(
            "/api/v1/public-holidays", headers=h, params=[("ids", str(x.id)) for x in rows]
        )
        assert r.status_code == 204, r.text
        assert await _rows("AE", start, start + timedelta(days=5)) == []

        too_long = await c.post(
            "/api/v1/public-holidays",
            headers=h,
            json={
                "holiday_date": str(start),
                "to_date": str(start + timedelta(days=20)),
                "name": "Long",
                "country": "AE",
            },
        )
        assert too_long.status_code == 422


@pytest.mark.parametrize("role", ["ENGINEER", "SUPERVISOR"])
async def test_writes_are_admin_only_reads_open(role: str) -> None:
    h = await _headers(role)
    start = _free_start()
    async with _client() as c:
        assert (
            await c.get("/api/v1/public-holidays?country=AE&year=2026", headers=h)
        ).status_code == 200
        r = await c.post(
            "/api/v1/public-holidays",
            headers=h,
            json={"holiday_date": str(start), "name": "X", "country": "AE"},
        )
        assert r.status_code == 403
        r = await c.put(
            "/api/v1/public-holidays/group",
            headers=h,
            json={
                "ids": [str(uuid4())],
                "from_date": str(start),
                "to_date": str(start),
                "name": "X",
            },
        )
        assert r.status_code == 403
        assert (
            await c.delete("/api/v1/public-holidays", headers=h, params={"ids": str(uuid4())})
        ).status_code == 403


async def test_change_refused_where_payroll_is_approved_with_attendance() -> None:
    h = await _headers()
    day = date(2019, 2, 11)
    async with async_session_factory() as session:
        emp, _ = await _person(session, "WORKER", "Locked")
        run = PayrollRun(
            period_start=date(2019, 2, 1),
            period_end=date(2019, 2, 28),
            country="AE",
            status="APPROVED",
            run_no=1,
            calculation_version="v1.0",
        )
        session.add(run)
        await session.flush()
        session.add(PayrollRecord(payroll_run_id=run.id, employee_id=emp.id))
        session.add(AttendanceRecord(employee_id=emp.id, work_date=day, review_status="AUTO"))
        free = PublicHoliday(holiday_date=day + timedelta(days=1), name="Free", country="AE")
        session.add(free)
        await session.commit()
        run_id, emp_id, free_id = run.id, emp.id, free.id
    try:
        async with _client() as c:
            r = await c.post(
                "/api/v1/public-holidays",
                headers=h,
                json={"holiday_date": str(day), "name": "Late", "country": "AE"},
            )
            assert r.status_code == 409 and r.json()["code"] == "HOLIDAY_PAYROLL_LOCKED"
            # Moving a holiday onto the locked day is refused too...
            r = await c.put(
                "/api/v1/public-holidays/group",
                headers=h,
                json={
                    "ids": [str(free_id)],
                    "from_date": str(day),
                    "to_date": str(day),
                    "name": "F",
                },
            )
            assert r.status_code == 409 and r.json()["code"] == "HOLIDAY_PAYROLL_LOCKED"
            # ...but renaming it in place (no attendance that day) is fine.
            r = await c.put(
                "/api/v1/public-holidays/group",
                headers=h,
                json={
                    "ids": [str(free_id)],
                    "from_date": str(day + timedelta(days=1)),
                    "to_date": str(day + timedelta(days=1)),
                    "name": "Renamed",
                    "is_tentative": True,
                },
            )
            assert r.status_code == 200, r.text
    finally:
        async with async_session_factory() as session:
            await session.execute(delete(PublicHoliday).where(PublicHoliday.id == free_id))
            await session.execute(
                delete(PayrollRecord).where(PayrollRecord.payroll_run_id == run_id)
            )
            await session.execute(delete(PayrollRun).where(PayrollRun.id == run_id))
            await session.execute(
                delete(AttendanceRecord).where(AttendanceRecord.employee_id == emp_id)
            )
            await session.commit()


async def test_import_sets_the_flag_and_blank_keeps_it() -> None:
    start = _free_start()

    def workbook(flag: str | None) -> bytes:
        wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
        ws = wb["Public_Holidays"]
        headers = {ws.cell(4, c).value: c for c in range(2, ws.max_column + 1)}
        assert "is_tentative" in headers  # appended at the end of the sheet
        assert headers["is_tentative"] == max(headers.values())
        for r in range(5, ws.max_row + 1):
            ws.cell(r, 1, value="#")
        row = ws.max_row + 1
        ws.cell(row, headers["holiday_date"], value=start)
        ws.cell(row, headers["holiday_name"], value="Moon Day")
        ws.cell(row, headers["country"], value="AE")
        ws.cell(row, headers["is_tentative"], value=flag)
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()

    async def run(content: bytes) -> None:
        async with async_session_factory() as session:
            admin, _ = await get_admin_user_and_token(session)
            prev = await ImportService.parse_and_preview(
                session, content, "h.xlsx", admin.id, selected_sheets=["Public_Holidays"]
            )
            await session.commit()
            assert prev.can_commit, prev
            await ImportService.commit_batch(session, prev.batch_id, admin.id)
            await session.commit()

    await run(workbook("Y"))
    (row,) = await _rows("AE", start, start)
    assert row.is_tentative is True
    await run(workbook(None))  # blank keeps the flag
    (row,) = await _rows("AE", start, start)
    assert row.is_tentative is True
    await run(workbook("N"))
    (row,) = await _rows("AE", start, start)
    assert row.is_tentative is False
