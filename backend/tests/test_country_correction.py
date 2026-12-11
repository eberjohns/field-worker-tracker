"""Correcting a country entered by mistake (DEC-87, owner 11 Dec 2026).

Not a move: ``employees.country`` changes in place, with no COUNTRY history row, so every day
reads the corrected country. Allowed only while nothing depends on the old one: no attendance
days, no phone events, no record in an approved payroll run, no move done or pending. Draft
runs are listed, to be re-run. On the Profile the Admin confirms the salary amounts in the new
currency; the import corrects under the same checks and lists each correction with "salary now
read in <currency>, check it". Audited as CORRECT_EMPLOYEE_COUNTRY.
"""

import calendar
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from httpx import AsyncClient
from sqlalchemy import delete, func, select

from fw.core.clock import site_today
from fw.core.db import async_session_factory
from fw.modules.attendance import AttendanceRecord
from fw.modules.audit.models import AuditLog
from fw.modules.events import MobileEventLog
from fw.modules.imports.service import ImportService
from fw.modules.org import country_on
from fw.modules.org.models import Employee, EmployeeAttributeHistory, RegisteredDevice
from fw.modules.payroll.models import PayrollRecord, PayrollRun
from fw.modules.sync.models import SyncChange
from fw.rules.payroll.salary import compute_next_payroll_month_start
from tests.test_batch6_features import create_user_with_token, get_admin_user_and_token
from tests.test_country_move import (
    _admin_headers,
    _client,
    _move,
    _workbook,
    _worker,
    pytestmark,  # noqa: F401  (asyncio + db_required)
)

LONG_AGO = date(2020, 1, 15)


async def _correct(
    c: AsyncClient,
    headers: dict[str, str],
    emp_id: UUID,
    country: str = "SA",
    *,
    confirmed: bool = True,
    reason: str = "Entered as UAE by mistake",
) -> Any:
    return await c.post(
        f"/api/v1/employees/{emp_id}/country-correction",
        headers=headers,
        json={"country": country, "reason": reason, "salary_confirmed": confirmed},
    )


async def _attendance_day(emp_id: UUID, day: date = date(2031, 3, 20)) -> None:
    async with async_session_factory() as session:
        session.add(AttendanceRecord(employee_id=emp_id, work_date=day, review_status="AUTO"))
        await session.commit()


async def _sync_changes(emp_id: UUID) -> int:
    async with async_session_factory() as session:
        n = await session.scalar(
            select(func.count()).select_from(SyncChange).where(SyncChange.employee_id == emp_id)
        )
        return int(n or 0)


async def test_a_correction_and_its_refusals() -> None:
    headers = await _admin_headers()
    emp_id = await _worker()
    async with _client() as c:
        r = await c.post(
            f"/api/v1/employees/{emp_id}/salary",
            headers=headers,
            json={"effective_from": "2026-01-01", "basic_salary": "1800"},
        )
        assert r.status_code == 201, r.text

        async with async_session_factory() as session:
            _, engineer = await create_user_with_token(session, "ENGINEER")
        eng = {"Authorization": f"Bearer {engineer}"}
        assert (await _correct(c, eng, emp_id)).status_code == 403
        r = await c.get(f"/api/v1/employees/{emp_id}/country-correction", headers=eng)
        assert r.status_code == 403

        r = await c.get(
            f"/api/v1/employees/{emp_id}/country-correction",
            headers=headers,
            params={"country": "SA"},
        )
        assert r.status_code == 200, r.text
        check = r.json()
        assert (check["allowed"], check["blockers"], check["salary_rows"]) == (True, [], 1)
        assert check["current_country"] == "AE" and check["message"] is None

        r = await _correct(c, headers, emp_id, "AE")
        assert (r.status_code, r.json()["code"]) == (422, "COUNTRY_UNCHANGED")
        r = await _correct(c, headers, emp_id, confirmed=False)
        assert (r.status_code, r.json()["code"]) == (422, "SALARY_NOT_CONFIRMED")
        assert "SAR" in r.json()["detail"]
        r = await _correct(c, headers, emp_id, reason="   ")
        assert (r.status_code, r.json()["code"]) == (422, "REASON_REQUIRED")

        before = await _sync_changes(emp_id)
        r = await _correct(c, headers, emp_id)
        assert r.status_code == 200, r.text
        body = r.json()
        assert (body["previous_country"], body["country"], body["currency"]) == ("AE", "SA", "SAR")
        assert body["employee"]["country"] == "SA" and body["salary_rows"] == 1

    async with async_session_factory() as session:
        emp = await session.get(Employee, emp_id)
        assert emp is not None and emp.country == "SA"
        # No dated history: every day, however old, reads the corrected country.
        rows = await session.scalar(
            select(func.count())
            .select_from(EmployeeAttributeHistory)
            .where(
                EmployeeAttributeHistory.employee_id == emp_id,
                EmployeeAttributeHistory.attribute_name == "COUNTRY",
            )
        )
        assert rows == 0
        assert await country_on(session, emp_id, emp.country, LONG_AGO) == "SA"
        audit = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.entity_id == str(emp_id),
                    AuditLog.action == "CORRECT_EMPLOYEE_COUNTRY",
                )
            )
        ).scalar_one()
        assert audit.entity_type == "employee" and audit.reason == "Entered as UAE by mistake"
        assert audit.diff["country"] == {"old": "AE", "new": "SA"}
        assert audit.diff["currency"] == {"old": "AED", "new": "SAR"}
        assert audit.diff["salary_confirmed"] is True and audit.diff["import_batch_id"] is None
    # The phone gets its profile and day plans again.
    assert await _sync_changes(emp_id) > before

    # Nothing depends on it yet, so it can be corrected back.
    async with _client() as c:
        r = await _correct(c, headers, emp_id, "AE")
        assert r.status_code == 200, r.text


async def _phone_event(emp_id: UUID) -> None:
    async with async_session_factory() as session:
        dev = RegisteredDevice(
            employee_id=emp_id,
            device_identifier=f"d{uuid4().hex[:8]}",
            platform="ANDROID",
            is_active=True,
        )
        session.add(dev)
        await session.flush()
        session.add(
            MobileEventLog(
                event_id=uuid4(),
                employee_id=emp_id,
                device_id=dev.id,
                event_type="PING",
                event_timestamp_utc=datetime(2031, 3, 20, 4, 0, tzinfo=UTC),
            )
        )
        await session.commit()


async def _run(country: str, month: date, status: str, *with_ids: UUID) -> UUID:
    async with async_session_factory() as session:
        run = PayrollRun(
            period_start=month,
            period_end=month.replace(day=calendar.monthrange(month.year, month.month)[1]),
            country=country,
            status=status,
            run_no=1,
        )
        session.add(run)
        await session.flush()
        for emp_id in with_ids:
            session.add(PayrollRecord(payroll_run_id=run.id, employee_id=emp_id))
        await session.commit()
        return run.id


async def _drop_runs(run_ids: list[UUID]) -> None:
    async with async_session_factory() as session:
        await session.execute(
            delete(PayrollRecord).where(PayrollRecord.payroll_run_id.in_(run_ids))
        )
        await session.execute(delete(PayrollRun).where(PayrollRun.id.in_(run_ids)))
        await session.commit()


async def test_what_blocks_a_correction() -> None:
    headers = await _admin_headers()
    with_days, with_events, with_approved, moved, pending = [await _worker() for _ in range(5)]
    await _attendance_day(with_days)
    await _phone_event(with_events)
    approved = await _run("AE", date(2033, 6, 1), "APPROVED", with_approved)
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        session.add(
            EmployeeAttributeHistory(
                employee_id=moved,
                attribute_name="COUNTRY",
                old_value="SA",
                new_value="AE",
                effective_from=date(2026, 6, 1),
                changed_by_user_id=admin.id,
                reason="Transferred",
            )
        )
        await session.commit()
    nxt = compute_next_payroll_month_start(site_today("AE"))
    try:
        async with _client() as c:
            r = await _move(c, headers, pending, nxt)
            assert r.status_code == 200 and r.json()["status"] == "PENDING", r.text

            for emp_id, code in (
                (with_days, "ATTENDANCE_DAYS"),
                (with_events, "PHONE_EVENTS"),
                (with_approved, "PAYROLL_APPROVED"),
                (moved, "COUNTRY_MOVED"),
                (pending, "COUNTRY_MOVE_PENDING"),
            ):
                r = await c.get(f"/api/v1/employees/{emp_id}/country-correction", headers=headers)
                check = r.json()
                assert check["allowed"] is False, code
                assert [b["code"] for b in check["blockers"]] == [code]
                assert "move the worker" in check["message"]
                r = await _correct(c, headers, emp_id)
                assert r.status_code == 409, code
                assert r.json()["code"] == "COUNTRY_CORRECTION_NOT_ALLOWED"
                assert r.json()["blockers"] == [code]
                async with async_session_factory() as session:
                    emp = await session.get(Employee, emp_id)
                    assert emp is not None and emp.country == "AE", code

            r = await c.get(f"/api/v1/employees/{with_days}/country-correction", headers=headers)
            assert "1 attendance day (from 2031-03-20)" in r.json()["message"]
            r = await c.get(
                f"/api/v1/employees/{with_approved}/country-correction", headers=headers
            )
            assert "the approved payroll of June 2033" in r.json()["message"]
    finally:
        await _drop_runs([approved])


async def test_draft_runs_are_listed_to_rerun() -> None:
    headers = await _admin_headers()
    emp_id = await _worker()
    month = date(2033, 5, 1)
    ae = await _run("AE", month, "DRAFT", emp_id)
    sa = await _run("SA", month, "DRAFT")
    try:
        async with _client() as c:
            r = await c.get(
                f"/api/v1/employees/{emp_id}/country-correction",
                headers=headers,
                params={"country": "SA"},
            )
            drafts = {(d["run_id"], d["change"]) for d in r.json()["drafts_to_rerun"]}
            assert r.json()["allowed"] is True  # a draft doesn't block it
            assert {(str(ae), "LEAVES"), (str(sa), "JOINS")} <= drafts
            r = await _correct(c, headers, emp_id, confirmed=False)  # no salary rows
            assert r.status_code == 200, r.text
            drafts = {(d["run_id"], d["change"]) for d in r.json()["drafts_to_rerun"]}
            assert {(str(ae), "LEAVES"), (str(sa), "JOINS")} <= drafts
        async with async_session_factory() as session:
            audit = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.entity_id == str(emp_id),
                        AuditLog.action == "CORRECT_EMPLOYEE_COUNTRY",
                    )
                )
            ).scalar_one()
            assert "AE May 2033 (run 1): the worker leaves it" in audit.diff["drafts_to_rerun"]
            assert "SA May 2033 (run 1): the worker joins it" in audit.diff["drafts_to_rerun"]
    finally:
        await _drop_runs([ae, sa])


async def test_the_import_corrects_a_country_or_keeps_it() -> None:
    fixable, worked, raced = await _worker(), await _worker(), await _worker()
    await _attendance_day(worked)
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        tallies = {}
        for emp_id in (fixable, worked, raced):
            emp = await session.get(Employee, emp_id)
            assert emp is not None
            tallies[emp_id] = emp.tally_id
    row = {"name": "Fixed Country", "role": "WORKER", "grade_code": "G2A", "country": "SA"}
    content = _workbook([{**row, "tally_id": tallies[e]} for e in (fixable, worked, raced)])
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session, content, "emp.xlsx", admin.id, selected_sheets=["Employees"]
        )
        await session.commit()
    by_tally = {r.natural_key: r for r in prev.rows if r.sheet == "Employees"}

    fixed_row = by_tally[tallies[fixable]]
    assert fixed_row.status == "WARNING" and "COUNTRY_CORRECTED" in fixed_row.codes
    assert fixed_row.action == "UPDATED"
    assert fixed_row.diff["country"] == {"old": "AE", "new": "SA"}
    assert any("Salary now read in SAR, check it" in m["message"] for m in fixed_row.messages)
    kept_row = by_tally[tallies[worked]]
    assert "COUNTRY_MOVE_NOT_IMPORTED" in kept_row.codes
    assert any("1 attendance day" in m["message"] for m in kept_row.messages)

    # Attendance arrives between the preview and the commit: checked again, kept, and said.
    await _attendance_day(raced)
    async with async_session_factory() as session:
        res = await ImportService.commit_batch(session, prev.batch_id, admin.id)
        await session.commit()

    listed = {c.tally_id: c for c in res.country_corrections}
    assert set(listed) == {tallies[fixable], tallies[raced]}
    done = listed[tallies[fixable]]
    assert (done.applied, done.name, done.old_country, done.new_country, done.currency) == (
        True,
        "Fixed Country",
        "AE",
        "SA",
        "SAR",
    )
    assert "Salary now read in SAR, check it" in done.message
    late = listed[tallies[raced]]
    assert late.applied is False and "stays AE" in late.message

    async with async_session_factory() as session:
        countries = {
            e: (await session.get(Employee, e)).country  # type: ignore[union-attr]
            for e in (fixable, worked, raced)
        }
        assert countries == {fixable: "SA", worked: "AE", raced: "AE"}
        audit = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.entity_id == str(fixable),
                    AuditLog.action == "CORRECT_EMPLOYEE_COUNTRY",
                )
            )
        ).scalar_one()
        assert audit.diff["import_batch_id"] == str(prev.batch_id)
        assert audit.diff["salary_confirmed"] is False
        assert audit.reason == "Corrected by the import emp.xlsx"

    # Committing again returns the same list (the batch keeps it).
    async with async_session_factory() as session:
        again = await ImportService.commit_batch(session, prev.batch_id, admin.id)
    assert [c.tally_id for c in again.country_corrections] == [
        c.tally_id for c in res.country_corrections
    ]
