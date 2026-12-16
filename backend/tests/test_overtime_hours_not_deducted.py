"""A day is never paid overtime and deducted for the same hours (pre-pilot audit PAY-1, the part
that is a bug whatever the holiday rules; owner, 15 Dec 2026).

The basic pays the standard day; hours beyond it are overtime (DEC-01). Before, payroll deducted
the whole measured shortfall (plan minus worked), so:
- 3 h worked on a weekly-off cover scheduled for 8 h gave 3 h OT2 and 5 h deducted;
- a plan longer than the standard day (10 h of jobs, or a driver's camp-to-camp day, DEC-76)
  worked for 9 h gave 1 h OT1 and 1 h deducted, and missing the day deducted 10 h, not a day.

Now payroll deducts only the shortfall in regular hours: the plan up to the standard day, and
nothing on a holiday or weekly off worked in part. Attendance still shows the measured shortfall.
Holidays and weekly offs, worked or not, are paid days off since DEC-89 (O10; see
``test_holidays_paid_days_off.py``).
"""

from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.attendance import AttendanceCalculation, AttendanceRecord
from fw.modules.payroll.models import EmployeeSalary
from fw.rules.attendance import (
    ConstructedVisit,
    DailyCalculationInputs,
    DailyCalculationResult,
    ScheduledAssignment,
    compute_daily_attendance,
)
from fw.rules.payroll import regular_shortfall_minutes
from fw.rules.time_rules import ResolvedTimeSchedule
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user
from tests.test_shortfall_deduction import _delete_days

NOV = (date(2026, 11, 1), date(2026, 11, 30))

SCHEDULE = ResolvedTimeSchedule(
    accommodation_start=time(5, 0),
    first_site_start=time(6, 0),
    break_minutes=30,
    last_site_end=time(16, 30),
    accommodation_end=time(17, 30),
    planned_total_minutes=750,
    planned_worked_minutes=600,
    standard_hours_change_minutes=0,
    has_accommodation=True,
    winning_rule_id=None,
    winning_rule_name="Default Company Rule",
)


def _engine_day(
    day: date,
    job_hours: list[float],
    on_site_until: time | None,
    *,
    weekly_off: bool = False,
    holiday: bool = False,
) -> DailyCalculationResult:
    """The real engine for an 8 h-standard worker on site from 06:00 (break 30)."""
    site = uuid4()
    visits = []
    if on_site_until is not None:
        entry = datetime.combine(day, time(6, 0), tzinfo=UTC)
        leave = datetime.combine(day, on_site_until, tzinfo=UTC)
        visits.append(
            ConstructedVisit(
                work_date=day,
                place_type="SITE",
                worksite_id=site,
                accommodation_id=None,
                entry_event_id=uuid4(),
                exit_event_id=uuid4(),
                entry_at=entry,
                exit_at=leave,
                exit_inferred=False,
                last_inside_at=leave,
                counts_as_completed=True,
                duration_minutes=int((leave - entry).total_seconds() // 60),
            )
        )
    return compute_daily_attendance(
        DailyCalculationInputs(
            employee_id=uuid4(),
            tally_id="PAY1",
            work_date=day,
            is_driver=False,
            has_accommodation=False,
            standard_hours=8.0,
            schedule=SCHEDULE,
            assignments=[
                ScheduledAssignment(scheduled_work_id=uuid4(), worksite_id=site, assigned_hours=h)
                for h in job_hours
            ],
            visits=visits,
            gaps=[],
            is_public_holiday=holiday,
            is_weekly_off=weekly_off,
        )
    )


@pytest.mark.parametrize(
    ("required", "worked", "standard", "ot2_day", "expected"),
    [
        (480, 420, 480, False, 60),  # plan = standard: the whole shortfall, as before
        (360, 300, 480, False, 60),  # plan under the standard: the whole shortfall
        (600, 540, 480, False, 0),  # 10 h plan, 9 h worked: the missing hour is overtime
        (600, 420, 480, False, 60),  # 7 h worked: only the 8th hour is regular time
        (600, 0, 480, False, 480),  # absent: one standard day
        (720, 645, 720, False, 75),  # a driver whose plan is their standard (DEC-76)
        (480, 180, 480, True, 0),  # holiday or weekly off worked in part: all OT2
        (480, 0, 0, False, 0),  # no standard day: every hour is overtime
    ],
)
def test_only_the_shortfall_in_regular_hours_is_deductible(
    required: int, worked: int, standard: int, ot2_day: bool, expected: int
) -> None:
    measured = max(0, required - worked)
    assert (
        regular_shortfall_minutes(
            measured,
            required_minutes=required,
            worked_minutes=worked,
            standard_minutes=standard,
            is_ot2_day=ot2_day,
        )
        == expected
    )


async def _store(
    session: AsyncSession,
    emp_id: UUID,
    day: date,
    calc: DailyCalculationResult,
    review_status: str = "APPROVED",
) -> None:
    rec = AttendanceRecord(employee_id=emp_id, work_date=day, review_status=review_status)
    session.add(rec)
    await session.flush()
    row = AttendanceCalculation(
        attendance_record_id=rec.id,
        version_no=1,
        input_hash=uuid4().hex,
        standard_hours_minutes=calc.standard_hours_minutes,
        worked_minutes=calc.worked_minutes,
        required_minutes=calc.required_minutes,
        variation_minutes=calc.variation_minutes,
        shortfall_minutes=calc.shortfall_minutes,
        grace_minutes=calc.grace_minutes,
        grace_applied=calc.grace_applied,
        satisfied=calc.satisfied,
        ot1_minutes=calc.ot1_minutes,
        ot2_minutes=calc.ot2_minutes,
        day_type=calc.day_type,
        assigned_count=calc.assigned_count,
        completed_count=calc.completed_count,
        business_status=calc.business_status,
        flags=calc.flags,
        review_reasons=calc.review_reasons,
    )
    session.add(row)
    await session.flush()
    rec.current_calculation_id = row.id


async def _worker(session: AsyncSession) -> UUID:
    emp = await _create_test_employee(session, f"P1{uuid4().hex[:6]}", "Pay One Worker")
    session.add(
        EmployeeSalary(
            employee_id=emp.id,
            effective_from=date(2026, 1, 1),
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("2080.00"),  # 10.00 an hour at the 208 divisor
        )
    )
    return emp.id


@pytest.mark.asyncio
async def test_a_day_is_never_paid_overtime_and_deducted_for_the_same_hours(
    db_session: AsyncSession,
) -> None:
    session = db_session
    await _cleanup_period(session, *NOV)

    # A weekly-off cover scheduled for 8 h, worked 06:00-09:30 (3 h after the break). Since
    # DEC-89 the engine measures no shortfall on it either (before: 300).
    off_cover = _engine_day(date(2026, 11, 8), [8.0], time(9, 30), weekly_off=True)
    assert (off_cover.day_type, off_cover.ot2_minutes, off_cover.shortfall_minutes) == (
        "OT2_DAY",
        180,
        0,
    )

    # 10 h of jobs on an 8 h standard: hours 9 and 10 are overtime.
    nine_of_ten = _engine_day(date(2026, 11, 9), [6.0, 4.0], time(15, 30))
    assert (nine_of_ten.ot1_minutes, nine_of_ten.shortfall_minutes) == (60, 60)
    seven_of_ten = _engine_day(date(2026, 11, 10), [6.0, 4.0], time(13, 30))
    assert (seven_of_ten.ot1_minutes, seven_of_ten.shortfall_minutes) == (0, 180)
    absent_ten = _engine_day(date(2026, 11, 11), [6.0, 4.0], None)
    assert (absent_ten.business_status, absent_ten.shortfall_minutes) == ("ABSENT", 600)
    pending_nine = _engine_day(date(2026, 11, 12), [6.0, 4.0], time(15, 30))
    assert {"Overtime", "Short hours"} <= set(pending_nine.review_reasons)

    off_worker = await _worker(session)
    await _store(session, off_worker, date(2026, 11, 8), off_cover)
    long_plan = await _worker(session)
    await _store(session, long_plan, date(2026, 11, 9), nine_of_ten)
    await _store(session, long_plan, date(2026, 11, 10), seven_of_ten)
    await _store(session, long_plan, date(2026, 11, 11), absent_ten)
    await _store(session, long_plan, date(2026, 11, 12), pending_nine, "PENDING_REVIEW")
    await session.commit()

    _, token = await _create_test_user(session, None, "ADMIN")
    headers = {"Authorization": f"Bearer {token}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(
            "/api/v1/payroll/runs",
            headers=headers,
            json={"period_start": str(NOV[0]), "period_end": str(NOV[1]), "country": "AE"},
        )
        assert r.status_code == 201, r.text
        run = r.json()
        issues = (await c.get(f"/api/v1/payroll/runs/{run['id']}/issues", headers=headers)).json()
    recs = {x["employee_id"]: x for x in run["records"]}

    # Weekly-off cover: 3 h OT2 (15.00 an hour), nothing deducted (before: 5 h, 50.00).
    off = recs[str(off_worker)]
    assert Decimal(off["ot2_hours"]) == Decimal("3.00")
    assert Decimal(off["shortfall_hours"]) == Decimal("0.00")
    assert Decimal(off["missed_hours_deduction"]) == Decimal("0.00")
    assert off["snapshot"]["shortfall_minutes_measured"] == 0
    assert off["snapshot"]["shortfall_minutes_deducted"] == 0

    # 10 h plan, 8 h standard: 9 h worked -> 1 h OT1, nothing deducted (before: 1 h);
    # 7 h worked -> 1 h deducted (before: 3 h); absent -> one standard day, 8 h (before: 10 h).
    # The day still in review is not deducted, and its shortfall is all overtime hours, so it
    # is not pending either (before: 1 h pending and a PENDING_SHORTFALL issue).
    lp = recs[str(long_plan)]
    assert Decimal(lp["ot1_hours"]) == Decimal("1.00")
    assert lp["snapshot"]["shortfall_minutes_measured"] == 60 + 180 + 600
    assert lp["snapshot"]["shortfall_minutes_in_overtime_hours"] == 60 + 120 + 120
    assert lp["snapshot"]["shortfall_minutes_deducted"] == 0 + 60 + 480
    assert lp["snapshot"]["shortfall_minutes_pending"] == 0
    assert Decimal(lp["shortfall_hours"]) == Decimal("9.00")
    assert Decimal(lp["missed_hours_deduction"]) == Decimal("90.00")

    mine = [i for i in issues["issues"] if i["employee_id"] == str(long_plan)]
    assert [i["work_date"] for i in mine if i["issue_type"] == "UNAPPROVED_OVERTIME"] == [
        "2026-11-12"
    ]
    assert not [i for i in mine if i["issue_type"] == "PENDING_SHORTFALL"]

    await _cleanup_period(session, *NOV)
    await _delete_days(session, off_worker)
    await _delete_days(session, long_plan)
