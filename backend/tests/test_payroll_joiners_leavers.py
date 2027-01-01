"""Joiners and leavers (DEC-90, owner answer O11, 16 Dec 2026).

Before, the draft took the workers active on the day it was run and paid each of them the whole
month: a worker who joined on the 10th got a full month's fixed pay, and one deactivated before
the draft got nothing, not even the days they worked.

Now a worker is in the month's draft for the days they were employed in it, from the join date
up to the last working day (the employment end date; the deactivation dialog asks for it), and
their fixed monthly pay (basic and every fixed allowance) and the employer provisions are
prorated by calendar days: amount / days in the month x days employed. Overtime and deduction
rates still come from the full basic. The draft lists each joiner and leaver as an information
line, and a change to the days employed after the draft makes it out of date (PAY-3).

Worked examples, September 2027 (30 days), fixed pay 3,100.00 a month (basic 2,080.00,
special allowance 520.00, housing and transport 500.00):
- joined 10 Sep: 21 days, 3,100.00 x 21 / 30 = 2,170.00;
- last working day 12 Sep: 12 days, 3,100.00 x 12 / 30 = 1,240.00;
- joined 8 Sep, last working day 21 Sep: 14 days, 3,100.00 x 14 / 30 = 1,446.67;
- the whole month: 3,100.00, as before.
"""

from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.attendance import AttendanceCalculation, AttendanceRecord
from fw.modules.audit import AuditLog
from fw.modules.identity import AuthService, User
from fw.modules.org import Employee
from fw.modules.org.end_date_shift import AUDIT_ACTION, SHIFT_ACTION, shift_deactivation_end_dates
from fw.modules.payroll.models import EmployeeSalary, PayrollRun
from fw.modules.payroll.service import PayrollService
from fw.modules.scheduling import ScheduledWork
from fw.rules.payroll import days_in, employed_period, prorated
from fw.worker import ONE_OFF_JOBS, WorkerScheduler
from tests.system_admin import get_or_create_system_admin
from tests.test_day_close_absent import _item, _plan
from tests.test_payroll_api import _cleanup_period
from tests.test_shortfall_deduction import _delete_days

SEP = (date(2027, 9, 1), date(2027, 9, 30))
MONTH = {"period_start": "2027-09-01", "period_end": "2027-09-30", "country": "AE"}
ADMIN_PW = "AdminDec90Pass!99"
FULL = Decimal("3100.00")


# Pure rule ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("join", "last", "expected"),
    [
        (None, None, (SEP[0], SEP[1])),  # employed all month
        (date(2025, 3, 1), None, (SEP[0], SEP[1])),
        (date(2027, 9, 10), None, (date(2027, 9, 10), SEP[1])),  # joiner
        (None, date(2027, 9, 12), (SEP[0], date(2027, 9, 12))),  # leaver
        (date(2027, 9, 8), date(2027, 9, 21), (date(2027, 9, 8), date(2027, 9, 21))),
        (date(2027, 9, 30), None, (SEP[1], SEP[1])),  # joined on the last day: one day
        (None, date(2027, 9, 1), (SEP[0], SEP[0])),  # left on the 1st: one day
        (date(2027, 10, 1), None, None),  # joins after the month
        (None, date(2027, 8, 31), None),  # left before it
    ],
)
def test_the_days_employed_in_the_month(
    join: date | None, last: date | None, expected: tuple[date, date] | None
) -> None:
    assert employed_period(*SEP, join, last) == expected


DEC = (date(2027, 12, 1), date(2027, 12, 31))
FEB_LEAP = (date(2028, 2, 1), date(2028, 2, 29))


@pytest.mark.parametrize(
    ("month", "first", "last", "amount", "expected"),
    [
        (SEP, date(2027, 9, 10), SEP[1], FULL, Decimal("2170.00")),  # 21 of 30
        (SEP, SEP[0], date(2027, 9, 12), FULL, Decimal("1240.00")),  # 12 of 30
        (SEP, date(2027, 9, 8), date(2027, 9, 21), FULL, Decimal("1446.67")),  # 14 of 30
        (SEP, SEP[0], SEP[1], FULL, FULL),  # a full month is unchanged
        (DEC, date(2027, 12, 20), DEC[1], FULL, Decimal("1200.00")),  # 12 of 31
        (FEB_LEAP, date(2028, 2, 15), FEB_LEAP[1], Decimal("2900.00"), Decimal("1500.00")),
    ],
)
def test_prorated_by_calendar_days(
    month: tuple[date, date], first: date, last: date, amount: Decimal, expected: Decimal
) -> None:
    assert prorated(amount, days_in(first, last), days_in(*month)) == expected


# Through the API ----------------------------------------------------------------------------


@pytest_asyncio.fixture
async def admin(db_session: AsyncSession) -> AsyncIterator[dict[str, str]]:
    """The Admin's headers, with a known password for the deactivation (restored after)."""
    before = (
        await db_session.execute(select(User).where(User.role == "ADMIN").order_by(User.created_at))
    ).scalar()
    old_hash = before.credential_hash if before else None
    user = await get_or_create_system_admin(db_session, password=ADMIN_PW)
    await db_session.commit()
    yield {"Authorization": f"Bearer {AuthService.create_access_token(user)}"}
    if old_hash is not None:
        user.credential_hash = old_hash
        await db_session.commit()


async def _worker(
    session: AsyncSession,
    *,
    join: date | None = date(2026, 1, 1),
    end: date | None = None,
    active: bool = True,
) -> tuple[UUID, str]:
    tally = f"JL{uuid4().hex[:7]}"
    emp = Employee(
        tally_id=tally,
        name="Joiner Leaver Worker",
        role="WORKER",
        country="AE",
        join_date=join,
        employment_end_date=end,
        is_active=active,
    )
    session.add(emp)
    await session.flush()
    session.add(
        EmployeeSalary(
            employee_id=emp.id,
            effective_from=date(2026, 1, 1),
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("2080.00"),  # 10.00 an hour at the 208 divisor
            special_allowance=Decimal("520.00"),
            housing_transport_allowance=Decimal("500.00"),
        )
    )
    await session.commit()
    return emp.id, tally


async def _absent(session: AsyncSession, emp_id: UUID, day: date) -> None:
    """A whole day missed and the absence approved: 8 h deductible."""
    rec = AttendanceRecord(
        employee_id=emp_id, work_date=day, review_status="APPROVED", business_status="ABSENT"
    )
    session.add(rec)
    await session.flush()
    calc = AttendanceCalculation(
        attendance_record_id=rec.id,
        version_no=1,
        input_hash=uuid4().hex,
        standard_hours_minutes=480,
        required_minutes=480,
        worked_minutes=0,
        shortfall_minutes=480,
        grace_minutes=0,
        day_type="NORMAL",
        business_status="ABSENT",
        review_reasons=["Absent"],
    )
    session.add(calc)
    await session.flush()
    rec.current_calculation_id = calc.id
    await session.commit()


async def _deactivate(client: AsyncClient, headers: dict[str, str], emp_id: UUID, **day: str):
    return await client.post(
        f"/api/v1/employees/{emp_id}/deactivate",
        headers=headers,
        json={
            "reason": "Contract ended",
            "confirmation_text": "DEACTIVATE",
            "admin_password": ADMIN_PW,
            **day,
        },
    )


def _rows(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["employee_id"]: r for r in run["records"]}


def _m(value: Any) -> Decimal:
    return Decimal(str(value))


@pytest.mark.asyncio
async def test_joiners_and_leavers_are_paid_their_calendar_days(
    db_session: AsyncSession, admin: dict[str, str]
) -> None:
    session = db_session
    await _cleanup_period(session, *SEP)
    full, _ = await _worker(session)
    joiner, joiner_tally = await _worker(session, join=date(2027, 9, 10))
    leaver, leaver_tally = await _worker(session)
    both, _ = await _worker(session, join=date(2027, 9, 8), end=date(2027, 9, 21))
    gone_unknown, _ = await _worker(session, active=False)  # inactive, no end date
    left_before, _ = await _worker(session, end=date(2027, 8, 31))  # active, end date in Aug
    joins_after, _ = await _worker(session, join=date(2027, 10, 1))
    await _absent(session, leaver, date(2027, 9, 6))  # worked days: deducted
    # Day close marked the 15th absent before the deactivation was entered with a last working
    # day of the 12th: after the last working day, so not deducted.
    await _absent(session, leaver, date(2027, 9, 15))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        # Deactivated before the draft (DEC-90): still in it for the days worked.
        r = await _deactivate(c, admin, leaver, last_working_day="2027-09-12")
        assert r.status_code == 200, r.text
        assert r.json()["last_working_day"] == "2027-09-12"
        r = await c.post("/api/v1/payroll/runs", headers=admin, json=MONTH)
        assert r.status_code == 201, r.text
        run = r.json()
        issues = (await c.get(f"/api/v1/payroll/runs/{run['id']}/issues", headers=admin)).json()
    rows = _rows(run)

    # Who is in the month: everyone employed for at least one day of it.
    for emp_id in (full, joiner, leaver, both):
        assert str(emp_id) in rows
    for emp_id in (gone_unknown, left_before, joins_after):
        assert str(emp_id) not in rows
    # ... but the one with no last working day is listed in the issues, not dropped silently.
    assert {i["issue_type"] for i in issues["issues"] if i["employee_id"] == str(gone_unknown)} == {
        "INACTIVE_NO_LAST_WORKING_DAY"
    }

    f, j, lv, b = (rows[str(e)] for e in (full, joiner, leaver, both))
    assert _m(f["salary_portion"]) == FULL
    assert _m(j["salary_portion"]) == Decimal("2170.00")  # 21 of 30 days
    assert _m(lv["salary_portion"]) == Decimal("1240.00")  # 12 of 30 days
    assert _m(b["salary_portion"]) == Decimal("1446.67")  # 14 of 30 days
    assert j["snapshot"]["employment"] == {
        "days_in_month": 30,
        "days_employed": 21,
        "employed_from": "2027-09-10",
        "employed_to": "2027-09-30",
        "joined_in_month": True,
        "left_in_month": False,
        "attendance_days_not_employed": 0,
    }
    assert j["snapshot"]["salary"]["salary_portion_full_month"] == "3100.00"

    # Hourly rates from the full basic: 10.00 an hour, OT1 x 1.25 (the seeded multiplier).
    assert _m(j["ot1_rate"]) == _m(f["ot1_rate"])

    # The leaver: the 6th deducted (8 h at 10.00), the 15th, after the last day, not.
    assert _m(lv["missed_hours_deduction"]) == Decimal("80.00")
    assert _m(lv["gross_pay"]) == Decimal("1160.00")
    assert lv["snapshot"]["employment"]["attendance_days_not_employed"] == 1

    # Provisions prorated the same way: gratuity 2,080 / 365 x 30 = 170.96 a month, leave
    # salary 2,080 / 12 = 173.33, and the company provisions.
    assert _m(f["gratuity"]) == Decimal("170.96")
    assert _m(j["gratuity"]) == Decimal("119.67")  # 170.96 x 21 / 30
    assert _m(j["leave_salary"]) == Decimal("121.33")  # 173.33 x 21 / 30
    assert _m(j["provisions"]) == prorated(_m(f["provisions"]), 21, 30)
    assert _m(lv["provisions"]) == prorated(_m(f["provisions"]), 12, 30)

    # Information lines: one per joiner or leaver; a worker who joined and left is a leaver.
    lines = {i["employee_id"]: i for i in issues["issues"] if i["issue_type"].endswith("_MONTH")}
    assert lines[str(joiner)]["issue_type"] == "JOINED_IN_MONTH"
    assert lines[str(joiner)]["details"].startswith("Joined on 10 Sep 2027: fixed pay")
    assert "21 of 30 days" in lines[str(joiner)]["details"]
    assert lines[str(leaver)]["issue_type"] == "LEFT_IN_MONTH"
    assert lines[str(leaver)]["details"].startswith("Last working day 12 Sep 2027")
    assert (
        "1 attendance day outside these days is not paid or deducted"
        in (lines[str(leaver)]["details"])
    )
    assert lines[str(both)]["issue_type"] == "LEFT_IN_MONTH"
    assert lines[str(both)]["details"].startswith(
        "Joined on 08 Sep 2027 and last working day 21 Sep 2027"
    )
    assert str(full) not in lines
    assert issues["joined_in_month_count"] >= 1 and issues["left_in_month_count"] >= 2
    assert run["totals_snapshot"]["joiners_count"] >= 1
    assert run["totals_snapshot"]["leavers_count"] >= 2
    assert joiner_tally and leaver_tally

    await _cleanup_period(session, *SEP)
    await _delete_days(session, leaver)


@pytest.mark.asyncio
async def test_a_change_to_the_days_employed_makes_the_draft_out_of_date(
    db_session: AsyncSession, admin: dict[str, str]
) -> None:
    session = db_session
    await _cleanup_period(session, *SEP)
    stays, tally = await _worker(session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        draft = (await c.post("/api/v1/payroll/runs", headers=admin, json=MONTH)).json()
        assert _m(_rows(draft)[str(stays)]["salary_portion"]) == FULL
        r = await _deactivate(c, admin, stays, last_working_day="2027-09-20")
        assert r.status_code == 200, r.text

        # Before: approved with the full month, and the month locked.
        refused = await c.post(f"/api/v1/payroll/runs/{draft['id']}/approve", headers=admin)
        assert refused.status_code == 409, refused.text
        body = refused.json()
        assert body["code"] == "PAYROLL_DRAFT_STALE"
        assert body["changed_employment"] >= 1
        assert tally in body["changed_employment_examples"]
        assert "joined, left or reactivated" in body["detail"]

        rerun = (await c.post("/api/v1/payroll/runs", headers=admin, json=MONTH)).json()
        assert _m(_rows(rerun)[str(stays)]["salary_portion"]) == Decimal("2066.67")  # 20 of 30
    run = await session.get(PayrollRun, UUID(rerun["id"]))
    assert run is not None
    await PayrollService.check_draft_is_current(session, run)  # the re-run is current

    await _cleanup_period(session, *SEP)


@pytest.mark.asyncio
async def test_an_inactive_worker_with_no_last_working_day_is_listed_not_dropped(
    db_session: AsyncSession, admin: dict[str, str]
) -> None:
    """Owner, 16 Dec 2026: when they left is unknown, so the draft can't pay them, but the
    draft's issues list them until the Admin sets the last working day and re-runs."""
    session = db_session
    await _cleanup_period(session, *SEP)
    emp_id, tally = await _worker(session, join=date(2027, 3, 1), active=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        run = (await c.post("/api/v1/payroll/runs", headers=admin, json=MONTH)).json()
        assert str(emp_id) not in _rows(run)
        issues = (await c.get(f"/api/v1/payroll/runs/{run['id']}/issues", headers=admin)).json()
        mine = [i for i in issues["issues"] if i["employee_id"] == str(emp_id)]
        assert [i["issue_type"] for i in mine] == ["INACTIVE_NO_LAST_WORKING_DAY"]
        assert mine[0]["tally_id"] == tally
        assert mine[0]["details"].startswith(
            "Inactive with no last working day: set it, then re-run."
        )
        assert issues["inactive_no_last_working_day_count"] >= 1

        # A last working day before the join date is refused.
        version = (await c.get(f"/api/v1/employees/{emp_id}", headers=admin)).json()["version"]
        early = await c.patch(
            f"/api/v1/employees/{emp_id}",
            headers=admin,
            json={"version": version, "employment_end_date": "2027-02-28"},
        )
        assert early.status_code == 400, early.text
        assert "before the join date" in early.json()["detail"]

        # The Admin sets it (Employees > the worker > Last working day) and re-runs.
        saved = await c.patch(
            f"/api/v1/employees/{emp_id}",
            headers=admin,
            json={"version": version, "employment_end_date": "2027-09-18"},
        )
        assert saved.status_code == 200, saved.text
        rerun = (await c.post("/api/v1/payroll/runs", headers=admin, json=MONTH)).json()
        row = _rows(rerun)[str(emp_id)]
        assert _m(row["salary_portion"]) == Decimal("1860.00")  # 18 of 30 days
        after = (await c.get(f"/api/v1/payroll/runs/{rerun['id']}/issues", headers=admin)).json()
        types = {i["issue_type"] for i in after["issues"] if i["employee_id"] == str(emp_id)}
        assert "LEFT_IN_MONTH" in types and "INACTIVE_NO_LAST_WORKING_DAY" not in types

    await _cleanup_period(session, *SEP)


@pytest.mark.asyncio
async def test_deactivation_takes_the_last_working_day(
    db_session: AsyncSession, admin: dict[str, str]
) -> None:
    session = db_session
    item = await _item(session)
    emp_id, _ = await _worker(session, join=date(2031, 5, 1))
    emp = await session.get(Employee, emp_id)
    assert emp is not None
    for day in (date(2031, 5, 12), date(2031, 5, 13)):
        await _plan(session, emp, item, day)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        impact = await c.get(
            f"/api/v1/employees/{emp_id}/deactivation-impact",
            headers=admin,
            params={"last_working_day": "2031-05-12"},
        )
        assert impact.status_code == 200, impact.text
        assert impact.json()["last_working_day"] == "2031-05-12"
        assert impact.json()["effective_date"] == "2031-05-13"  # first day cancelled
        # A page loaded before DEC-90 sends the first day off: the day before is the last.
        old = await c.get(
            f"/api/v1/employees/{emp_id}/deactivation-impact",
            headers=admin,
            params={"effective_date": "2031-05-13"},
        )
        assert old.json()["last_working_day"] == "2031-05-12"

        early = await _deactivate(c, admin, emp_id, last_working_day="2031-04-30")
        assert early.status_code == 400
        assert "before the join date" in early.json()["detail"]

        r = await _deactivate(c, admin, emp_id, last_working_day="2031-05-12")
        assert r.status_code == 200, r.text
        assert r.json()["effective_date"] == "2031-05-13"
        assert "last working day 2031-05-12" in r.json()["message"]

    await session.refresh(emp)
    assert emp.employment_end_date == date(2031, 5, 12)
    shifts = {
        s.work_date: s.status
        for s in (
            await session.execute(
                select(ScheduledWork)
                .where(ScheduledWork.employee_id == emp_id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    }
    assert shifts[date(2031, 5, 12)] == "ACTIVE"  # the last working day keeps its plan
    assert shifts[date(2031, 5, 13)] != "ACTIVE"  # the day after is cancelled
    entry = (
        await session.execute(
            select(AuditLog)
            .where(AuditLog.action == "DEACTIVATE_EMPLOYEE", AuditLog.entity_id == str(emp_id))
            .order_by(AuditLog.created_at.desc())
        )
    ).scalar()
    assert entry is not None
    assert entry.diff["last_working_day"] == "2031-05-12"
    assert entry.diff["effective_date"] == "2031-05-13"
    await session.execute(delete(ScheduledWork).where(ScheduledWork.employee_id == emp_id))
    await session.commit()


async def _deactivated(session: AsyncSession, end: date, entry: dict[str, Any] | None) -> UUID:
    emp_id, _ = await _worker(session, end=end, active=False)
    if entry is not None:
        session.add(
            AuditLog(
                action="DEACTIVATE_EMPLOYEE",
                entity_type="employee",
                entity_id=str(emp_id),
                diff=entry,
                actor_role="ADMIN",
            )
        )
        await session.commit()
    return emp_id


@pytest.mark.asyncio
async def test_one_off_moves_old_deactivation_end_dates_to_the_last_working_day(
    db_session: AsyncSession,
) -> None:
    session = db_session
    # Deactivated before DEC-90, "effective 15 Sep": the 15th saved, the 14th the last day.
    old = await _deactivated(session, date(2027, 9, 15), {"effective_date": "2027-09-15"})
    # Deactivated from DEC-90 on: already the last working day.
    new = await _deactivated(
        session,
        date(2027, 9, 12),
        {"last_working_day": "2027-09-12", "effective_date": "2027-09-13"},
    )
    # An earlier end date (an import) the deactivation kept: not from the deactivation.
    kept = await _deactivated(session, date(2027, 9, 1), {"effective_date": "2027-09-20"})
    # No deactivation entry at all.
    none = await _deactivated(session, date(2027, 9, 5), None)
    ids = [old, new, kept, none]

    counts = await shift_deactivation_end_dates(session, employee_ids=ids)
    await session.commit()
    assert counts == {"found": 4, "shifted": 1, "left_alone": 3}
    ends = {
        e.id: e.employment_end_date
        for e in (
            await session.execute(
                select(Employee)
                .where(Employee.id.in_(ids))
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    }
    assert ends == {
        old: date(2027, 9, 14),
        new: date(2027, 9, 12),
        kept: date(2027, 9, 1),
        none: date(2027, 9, 5),
    }
    moved = (
        await session.execute(
            select(AuditLog).where(AuditLog.action == SHIFT_ACTION, AuditLog.entity_id == str(old))
        )
    ).scalar_one()
    assert moved.diff == {"employment_end_date": {"old": "2027-09-15", "new": "2027-09-14"}}
    assert (
        await session.execute(
            select(AuditLog)
            .where(AuditLog.action == AUDIT_ACTION)
            .order_by(AuditLog.created_at.desc())
        )
    ).scalar() is not None

    # Idempotent: a second run moves nothing.
    again = await shift_deactivation_end_dates(session, employee_ids=ids)
    await session.commit()
    assert again == {"found": 4, "shifted": 0, "left_alone": 4}


def test_the_one_off_is_scheduled_once() -> None:
    assert "shift_end_dates_dec90" in ONE_OFF_JOBS
    assert "shift_end_dates_dec90" in WorkerScheduler.due_jobs({}, "AE")


@pytest.mark.asyncio
async def test_a_worker_with_no_join_date_is_listed_and_paid_the_month(
    db_session: AsyncSession, admin: dict[str, str]
) -> None:
    """Owner, 22 Dec 2026: the join date is never guessed. The draft keeps paying the whole
    month, as before, and lists the worker until the join date is set and the draft re-run."""
    session = db_session
    await _cleanup_period(session, *SEP)
    emp_id, tally = await _worker(session, join=None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        run = (await c.post("/api/v1/payroll/runs", headers=admin, json=MONTH)).json()
        assert _m(_rows(run)[str(emp_id)]["salary_portion"]) == FULL
        issues = (await c.get(f"/api/v1/payroll/runs/{run['id']}/issues", headers=admin)).json()
        mine = [
            i
            for i in issues["issues"]
            if i["employee_id"] == str(emp_id) and i["issue_type"] == "NO_JOIN_DATE"
        ]
        assert len(mine) == 1
        assert mine[0]["tally_id"] == tally
        assert mine[0]["details"].startswith("No join date: set it, then re-run")
        assert issues["no_join_date_count"] >= 1

        # Set it (a joiner on the 10th), re-run: prorated, and no longer listed.
        emp = (await c.get(f"/api/v1/employees/{emp_id}", headers=admin)).json()
        r = await c.patch(
            f"/api/v1/employees/{emp_id}",
            headers=admin,
            json={"join_date": "2027-09-10", "version": emp["version"]},
        )
        assert r.status_code == 200, r.text
        rerun = (await c.post("/api/v1/payroll/runs", headers=admin, json=MONTH)).json()
        assert _m(_rows(rerun)[str(emp_id)]["salary_portion"]) == Decimal("2170.00")
        issues = (await c.get(f"/api/v1/payroll/runs/{rerun['id']}/issues", headers=admin)).json()
        assert "NO_JOIN_DATE" not in {
            i["issue_type"] for i in issues["issues"] if i["employee_id"] == str(emp_id)
        }

    await _cleanup_period(session, *SEP)
