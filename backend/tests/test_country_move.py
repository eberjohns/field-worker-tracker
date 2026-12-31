"""Moving a worker to another country (DEC-86, owner 11 Dec 2026).

A move takes effect on the 1st of a month, never in the past, with the salary in the new
currency. Dated today it applies now; dated later it waits as a pending change for the daily
job, and cancelling it takes its salary row with it. Every day before the move keeps the old
country: recalculation, late phone events, day close, payroll months, attendance times and the
attendance reports. A plain PATCH can't change an existing worker's country, nor can the import
once they have attendance (without it, a mistake is corrected: DEC-87).
"""

import calendar
import io
from collections.abc import Awaitable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from fw.core.clock import FrozenClock, SystemClock, set_system_clock, site_today
from fw.core.db import async_session_factory
from fw.core.events import event_bus
from fw.main import create_app
from fw.modules.attendance import (
    AttendanceCalculation,
    AttendanceRecord,
    AttendanceService,
    SiteVisit,
)
from fw.modules.attendance.day_close import DayCloseService
from fw.modules.events import MobileEventLog
from fw.modules.events.schemas import EventBatchRequest, EventType, MobileEventItem
from fw.modules.events.service import EventsService
from fw.modules.imports import generate_import_template_bytes
from fw.modules.imports.service import ImportService
from fw.modules.org import OrgService, country_on, employee_country_on
from fw.modules.org.models import Employee, EmployeeAttributeHistory, RegisteredDevice
from fw.modules.payroll.models import EmployeeSalary
from fw.modules.payroll.repository import PayrollRepository
from fw.modules.settings.models import PublicHoliday
from fw.modules.sync.models import SyncChange
from fw.rules.payroll.salary import compute_next_payroll_month_start
from tests.test_batch6_features import (
    create_user_with_token,
    db_required,
    get_admin_user_and_token,
)
from tests.test_day_close_absent import _item, _not_on, _plan
from tests.test_dec57_scope import _person

pytestmark = [pytest.mark.asyncio, db_required]

SALARY = {"basic_salary": "2500.00", "standard_hours": "8"}


async def _admin_headers() -> dict[str, str]:
    async with async_session_factory() as session:
        _, token = await get_admin_user_and_token(session)
    return {"Authorization": f"Bearer {token}"}


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t")


async def _worker(country: str = "AE") -> UUID:
    async with async_session_factory() as session:
        emp, _ = await _person(session, "WORKER", "Mover")
        emp.country = country
        emp.grade_code = "G2A"
        await session.commit()
        return emp.id


async def _move(
    c: AsyncClient, headers: dict[str, str], emp_id: UUID, eff: date, country: str = "SA"
) -> Any:
    return await c.post(
        f"/api/v1/employees/{emp_id}/country-move",
        headers=headers,
        json={
            "country": country,
            "effective_from": str(eff),
            "reason": "Transferred to the Riyadh team",
            "salary": SALARY,
        },
    )


async def _salaries(emp_id: UUID) -> list[EmployeeSalary]:
    async with async_session_factory() as session:
        rows = await session.execute(
            select(EmployeeSalary)
            .where(EmployeeSalary.employee_id == emp_id)
            .order_by(EmployeeSalary.effective_from)
        )
        return list(rows.scalars().all())


async def test_move_rules_and_a_pending_move() -> None:
    headers = await _admin_headers()
    emp_id = await _worker()
    nxt = compute_next_payroll_month_start(site_today("AE"))
    long_ago = (nxt - timedelta(days=70)).replace(day=1)

    async with _client() as c:
        r = await _move(c, headers, emp_id, nxt + timedelta(days=1))
        assert (r.status_code, r.json()["code"]) == (422, "COUNTRY_MOVE_NOT_MONTH_START")
        r = await _move(c, headers, emp_id, long_ago)
        assert (r.status_code, r.json()["code"]) == (422, "COUNTRY_MOVE_IN_PAST")
        r = await _move(c, headers, emp_id, nxt, country="AE")
        assert (r.status_code, r.json()["code"]) == (422, "COUNTRY_UNCHANGED")
        async with async_session_factory() as session:
            _, engineer = await create_user_with_token(session, "ENGINEER")
        r = await _move(c, {"Authorization": f"Bearer {engineer}"}, emp_id, nxt)
        assert r.status_code == 403

        # A plain edit can't change the country; sending the same one is fine.
        version = (await c.get(f"/api/v1/employees/{emp_id}", headers=headers)).json()["version"]
        r = await c.patch(
            f"/api/v1/employees/{emp_id}",
            headers=headers,
            json={"country": "SA", "version": version},
        )
        assert (r.status_code, r.json()["code"]) == (422, "COUNTRY_MOVE_REQUIRED")
        r = await c.patch(
            f"/api/v1/employees/{emp_id}",
            headers=headers,
            json={"country": "AE", "version": version},
        )
        assert r.status_code == 200, r.text

        # Next month's 1st: pending, with the salary in the new currency from that date.
        r = await _move(c, headers, emp_id, nxt)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "PENDING"
        assert r.json()["employee"]["country"] == "AE"  # unchanged until the date
        listed = (
            await c.get(f"/api/v1/employees/{emp_id}/pending-profile-changes", headers=headers)
        ).json()
        assert [(x["attribute_name"], x["new_value"], x["effective_from"]) for x in listed] == [
            ("COUNTRY", "SA", str(nxt))
        ]
        assert [
            (s.effective_from, s.basic_salary, s.change_source) for s in await _salaries(emp_id)
        ] == [(nxt, Decimal("2500.00"), "COUNTRY_MOVE")]

        # One move at a time.
        r = await _move(c, headers, emp_id, nxt)
        assert (r.status_code, r.json()["code"]) == (409, "COUNTRY_MOVE_PENDING")

        # Cancelling takes the salary row with it.
        r = await c.delete(
            f"/api/v1/employees/{emp_id}/pending-profile-changes/{listed[0]['id']}",
            headers=headers,
        )
        assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
        assert await _salaries(emp_id) == []

        # Again; the daily job applies it on the date.
        assert (await _move(c, headers, emp_id, nxt)).status_code == 200

    async with async_session_factory() as session:
        result = await OrgService.apply_due_profile_changes(
            session, today=nxt, employee_ids=[emp_id]
        )
        await session.commit()
    assert result == {"applied": 1, "failed": 0}
    async with async_session_factory() as session:
        emp = await session.get(Employee, emp_id)
        assert emp is not None and emp.country == "SA"
        history = (
            await session.execute(
                select(EmployeeAttributeHistory).where(
                    EmployeeAttributeHistory.employee_id == emp_id,
                    EmployeeAttributeHistory.attribute_name == "COUNTRY",
                )
            )
        ).scalars()
        assert [(h.old_value, h.new_value, h.effective_from) for h in history] == [
            ("AE", "SA", nxt)
        ]
        assert await country_on(session, emp_id, emp.country, nxt - timedelta(days=1)) == "AE"
        assert await country_on(session, emp_id, emp.country, nxt) == "SA"
        # The phone gets its day plans again, resolved for the new country.
        plans = await session.scalar(
            select(func.count())
            .select_from(SyncChange)
            .where(SyncChange.employee_id == emp_id, SyncChange.entity_type == "DAY_PLAN")
        )
        assert plans and plans > 0


async def test_a_later_salary_in_the_old_currency_blocks_the_move() -> None:
    headers = await _admin_headers()
    emp_id = await _worker()
    nxt = compute_next_payroll_month_start(site_today("AE"))
    async with _client() as c:
        r = await c.post(
            f"/api/v1/employees/{emp_id}/salary",
            headers=headers,
            json={"effective_from": str(nxt + timedelta(days=40)), "basic_salary": "1800"},
        )
        assert r.status_code == 201, r.text
        r = await _move(c, headers, emp_id, nxt)
        assert (r.status_code, r.json()["code"]) == (409, "SALARY_AFTER_MOVE")
        listed = (
            await c.get(f"/api/v1/employees/{emp_id}/pending-profile-changes", headers=headers)
        ).json()
    assert listed == []  # nothing kept: one transaction
    assert [s.change_source for s in await _salaries(emp_id)] == [None]


MOVE = date(2031, 4, 1)
PREV = date(2031, 3, 20)  # a recorded day, and a public holiday in the UAE only
CLOSED = date(2031, 3, 21)  # planned, nothing recorded: day close marks it
AT = datetime(2031, 3, 20, 4, 0, tzinfo=UTC)  # 08:00 in Dubai, 07:00 in Riyadh


async def _recorded_day(session: Any, emp: Employee) -> AttendanceRecord:
    dev = RegisteredDevice(
        employee_id=emp.id,
        device_identifier=f"d{uuid4().hex[:8]}",
        platform="ANDROID",
        is_active=True,
    )
    session.add(dev)
    await session.flush()
    entry = uuid4()
    session.add(
        MobileEventLog(
            event_id=entry,
            employee_id=emp.id,
            device_id=dev.id,
            event_type="ENTRY",
            event_timestamp_utc=AT,
        )
    )
    await session.flush()
    rec = AttendanceRecord(employee_id=emp.id, work_date=PREV, review_status="AUTO")
    session.add(rec)
    await session.flush()
    calc = AttendanceCalculation(
        attendance_record_id=rec.id,
        version_no=1,
        input_hash=uuid4().hex,
        review_reasons=[],
        flags=[],
        first_site_entry_at=AT,
        last_site_exit_at=AT + timedelta(hours=8),
        business_status="PRESENT",
    )
    session.add(calc)
    await session.flush()
    rec.current_calculation_id = calc.id
    session.add(
        SiteVisit(
            employee_id=emp.id,
            work_date=PREV,
            place_type="SITE",
            entry_event_id=entry,
            entry_at=AT,
            exit_at=AT + timedelta(hours=8),
            last_inside_at=AT + timedelta(hours=8),
            counts_as_completed=True,
            duration_minutes=480,
        )
    )
    return rec


async def test_days_before_a_move_keep_the_old_country(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = await _admin_headers()
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        item = await _item(session)
        emp = Employee(
            tally_id=f"MV{uuid4().hex[:8]}",
            name="Mover Past",
            role="WORKER",
            country="AE",
            weekly_off_day=_not_on(CLOSED),
            join_date=date(2025, 1, 1),
            is_active=True,
        )
        session.add(emp)
        await session.flush()
        rec = await _recorded_day(session, emp)
        holiday = await session.scalar(
            select(PublicHoliday).where(
                PublicHoliday.country == "AE", PublicHoliday.holiday_date == PREV
            )
        )
        if holiday is None:
            session.add(PublicHoliday(country="AE", holiday_date=PREV, name="Test holiday"))
        await session.commit()
        emp_id, tally, rec_id = emp.id, emp.tally_id, rec.id
        await _plan(session, emp, item, CLOSED)

    clock = FrozenClock(datetime(2031, 4, 1, 10, 0, tzinfo=UTC))  # the 1st in both countries
    set_system_clock(clock)
    try:
        async with async_session_factory() as session:
            _, pending = await OrgService.move_country(
                session, emp_id, "SA", MOVE, "Transferred", admin.id, "ADMIN"
            )
            await session.commit()
        assert pending is None  # dated today: applied now
    finally:
        set_system_clock(SystemClock())

    async with async_session_factory() as session:
        moved = await session.get(Employee, emp_id)
        assert moved is not None and moved.country == "SA"
        on = select(employee_country_on(PREV)).where(Employee.id == emp_id)
        assert (await session.execute(on)).scalar_one() == "AE"
        on = select(employee_country_on(MOVE)).where(Employee.id == emp_id)
        assert (await session.execute(on)).scalar_one() == "SA"

        # Payroll months: March in the UAE run, April in Saudi Arabia's.
        def ids(rows: list[Employee]) -> set[UUID]:
            return {e.id for e in rows}

        def get(country: str, start: date) -> Awaitable[list[Employee]]:
            end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
            return PayrollRepository.get_employees_for_month(session, country, start, end)

        assert emp_id in ids(await get("AE", date(2031, 3, 1)))
        assert emp_id not in ids(await get("SA", date(2031, 3, 1)))
        assert emp_id in ids(await get("SA", MOVE))
        assert emp_id not in ids(await get("AE", MOVE))
        march = (date(2031, 3, 1), date(2031, 3, 31))
        ae = await PayrollRepository.get_attendance_calculations_for_period(session, *march, "AE")
        sa = await PayrollRepository.get_attendance_calculations_for_period(session, *march, "SA")
        assert rec_id in {r.id for r, _ in ae} and rec_id not in {r.id for r, _ in sa}

    # The past day reads as it did: the UAE's zone in the API and the reports. The reports
    # refuse attendance after today (reports/checks.py), and this test lives in 2031.
    monkeypatch.setattr("fw.modules.reports.checks.report_today", lambda _country: MOVE)
    day = {"date_from": str(PREV), "date_to": str(PREV), "page_size": 1000}
    async with _client() as c:
        r = await c.get(f"/api/v1/attendance/{rec_id}", headers=headers)
        assert r.status_code == 200, r.text
        assert (r.json()["employee_country"], r.json()["time_zone"]) == ("AE", "Asia/Dubai")
        listed = (
            await c.get(
                "/api/v1/attendance",
                headers=headers,
                params={"from_date": str(PREV), "to_date": str(PREV), "employee_id": str(emp_id)},
            )
        ).json()["items"]
        assert [x["time_zone"] for x in listed if x["id"] == str(rec_id)] == ["Asia/Dubai"]

        for report, field, value in (
            ("daily-attendance", "actual_first_site", "08:00"),
            ("site-visits", "entry_time", "08:00:00"),
        ):
            ae_rows = (
                await c.get(
                    f"/api/v1/reports/{report}", headers=headers, params={**day, "country": "AE"}
                )
            ).json()["data"]
            mine = [x for x in ae_rows if x["worker_id"] == tally]
            assert mine and mine[0][field] == value and mine[0]["time_zone"] == "Dubai", report
            sa_rows = (
                await c.get(
                    f"/api/v1/reports/{report}", headers=headers, params={**day, "country": "SA"}
                )
            ).json()["data"]
            assert tally not in {x["worker_id"] for x in sa_rows}, report

    set_system_clock(clock)
    try:
        # Day close for a past day closes it with the country of that day.
        async with async_session_factory() as session:
            await DayCloseService.close_day(session, CLOSED, "SA")
            await session.commit()
        assert await _record_on(emp_id, CLOSED) is None
        async with async_session_factory() as session:
            await DayCloseService.close_day(session, CLOSED, "AE")
            await session.commit()
        assert await _record_on(emp_id, CLOSED) is not None

        # Recalculating the past day uses the UAE's holidays, not Saudi Arabia's.
        async with async_session_factory() as session:
            await AttendanceService.recalculate_day(session, emp_id, PREV)
            await session.commit()
        async with async_session_factory() as session:
            rec_now = await session.get(AttendanceRecord, rec_id)
            assert rec_now is not None
            calc = await session.get(AttendanceCalculation, rec_now.current_calculation_id)
            # PREV is not their weekly off: OT2 only because it is a UAE holiday.
            assert calc is not None and calc.version_no > 1 and calc.day_type == "OT2_DAY"
    finally:
        set_system_clock(SystemClock())

    # Approving March in the UAE locks the day; Saudi Arabia's March doesn't touch it.
    async with async_session_factory() as session:
        await PayrollRepository.lock_attendance_records(session, *march, "SA")
        await session.commit()
        assert (await session.get(AttendanceRecord, rec_id)).locked is False  # type: ignore[union-attr]
    async with async_session_factory() as session:
        await PayrollRepository.lock_attendance_records(session, *march, "AE")
        await session.commit()
        assert (await session.get(AttendanceRecord, rec_id)).locked is True  # type: ignore[union-attr]


async def _record_on(emp_id: UUID, day: date) -> AttendanceRecord | None:
    async with async_session_factory() as session:
        return await session.scalar(
            select(AttendanceRecord).where(
                AttendanceRecord.employee_id == emp_id, AttendanceRecord.work_date == day
            )
        )


async def test_a_late_phone_event_lands_on_the_old_countrys_day(monkeypatch: Any) -> None:
    clock = FrozenClock(datetime(2031, 6, 1, 10, 0, tzinfo=UTC))
    set_system_clock(clock)
    try:
        async with async_session_factory() as session:
            admin, _ = await get_admin_user_and_token(session)
            emp, _ = await _person(session, "WORKER", "Late")
            emp.country = "SA"
            dev = RegisteredDevice(
                employee_id=emp.id,
                device_identifier=f"d{uuid4().hex[:8]}",
                platform="ANDROID",
                is_active=True,
            )
            session.add(dev)
            await session.commit()
            emp_id, dev_id = emp.id, dev.id
        async with async_session_factory() as session:
            await OrgService.move_country(
                session, emp_id, "AE", date(2031, 6, 1), "Transferred", admin.id, "ADMIN"
            )
            await session.commit()

        seen: list[Any] = []

        async def keep(event: Any, session: Any = None) -> None:
            seen.append(event)

        monkeypatch.setattr(event_bus, "publish", keep)
        # 20:30 UTC on 29 May: 23:30 in Riyadh (the worker's country then), 00:30 on the 30th
        # in Dubai (their country now).
        batch = EventBatchRequest(
            batch_id=uuid4(),
            device_clock_utc=datetime(2031, 6, 1, 10, 0, tzinfo=UTC),
            events=[
                MobileEventItem(
                    event_id=uuid4(),
                    event_type=EventType.PING,
                    event_timestamp_utc=datetime(2031, 5, 29, 20, 30, tzinfo=UTC),
                    latitude=Decimal("24.7136"),
                    longitude=Decimal("46.6753"),
                    accuracy_meters=10,
                )
            ],
        )
        async with async_session_factory() as session:
            results = await EventsService.ingest_batch(session, emp_id, dev_id, batch)
            await session.commit()
        assert [r.status for r in results] == ["ACCEPTED"], results
        ingested = [e for e in seen if type(e).__name__ == "EventsIngested"]
        assert ingested and ingested[0].affected_work_dates == [date(2031, 5, 29)]
    finally:
        set_system_clock(SystemClock())


def _workbook(rows: list[dict[str, str]]) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
    ws = wb["Employees"]
    headers = {ws.cell(4, c).value: c for c in range(2, ws.max_column + 1)}
    for r in range(5, ws.max_row + 1):
        ws.cell(r, 1, value="#")
    for i, values in enumerate(rows):
        for col in range(1, ws.max_column + 1):
            ws.cell(5 + i, col).value = None
        for key, val in values.items():
            ws.cell(5 + i, headers[key], value=val)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


async def test_the_import_keeps_the_country_of_a_worker_with_attendance() -> None:
    emp_id = await _worker()
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        # A day on record: their country matters, so only a move changes it. Without one it
        # is a mistake, corrected by the import (DEC-87, tests/test_country_correction.py).
        session.add(AttendanceRecord(employee_id=emp_id, work_date=PREV, review_status="AUTO"))
        await session.commit()
        emp = await session.get(Employee, emp_id)
        assert emp is not None
        tally = emp.tally_id
    content = _workbook(
        [
            {
                "tally_id": tally,
                "name": "Renamed Mover",
                "role": "WORKER",
                "grade_code": "G2A",
                "country": "SA",
            }
        ]
    )
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session, content, "emp.xlsx", admin.id, selected_sheets=["Employees"]
        )
        await session.commit()
    row = next(r for r in prev.rows if r.sheet == "Employees")
    assert "COUNTRY_MOVE_NOT_IMPORTED" in row.codes and row.status == "WARNING"
    async with async_session_factory() as session:
        await ImportService.commit_batch(session, prev.batch_id, admin.id)
        await session.commit()
    async with async_session_factory() as session:
        emp = await session.get(Employee, emp_id)
        assert emp is not None
        assert (emp.name, emp.country) == ("Renamed Mover", "AE")
