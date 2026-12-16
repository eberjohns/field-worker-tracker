"""The one-off recalculation of holidays and weekly offs calculated before DEC-89 (owner,
16 Dec 2026): run once by the scheduler after the deploy, idempotent, never in an approved
payroll month, with the counts logged (job record and audit entry).

The test days are in 2031, far from other tests' months, with the app clock pinned to 1 Apr 2031
so manual times can be entered for them.
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.attendance import AttendanceCalculation, AttendanceRecord, AttendanceService
from fw.modules.attendance.models import AttendanceManualTime
from fw.modules.attendance.paid_days_off_recalc import (
    AUDIT_ACTION,
    RECALC_REASON,
    recalculate_paid_days_off,
)
from fw.modules.audit import AuditLog
from fw.modules.payroll.models import EmployeeSalary, PayrollRun
from fw.modules.scheduling import ScheduledWork
from fw.modules.settings import PublicHoliday
from fw.modules.tasks import ScheduledJobRun
from fw.worker import ONE_OFF_RETRY_AFTER, WorkerScheduler
from tests.clock_helpers import pinned_clock
from tests.system_admin import get_or_create_system_admin
from tests.test_day_close_absent import _employee, _item, _plan
from tests.test_shortfall_deduction import _delete_days

JOB = "recalc_paid_days_off_dec89"
FEB_HOLIDAY = date(2031, 2, 11)  # in a month whose payroll is approved
ABSENT_PENDING = date(2031, 3, 11)  # holiday, closed ABSENT, in review
ABSENT_APPROVED = date(2031, 3, 12)  # holiday, ABSENT, the absence approved
NORMAL_DAY = date(2031, 3, 13)  # not a holiday: ABSENT stays
WEEKLY_OFF = date(2031, 3, 14)  # the worker's Friday off, a cover not worked
WORKED_APPROVED = date(2031, 3, 18)  # holiday worked 3 h, overtime approved
WORKED_REJECTED = date(2031, 3, 19)  # holiday worked 3 h, rejected
HOLIDAYS = (FEB_HOLIDAY, ABSENT_PENDING, ABSENT_APPROVED, WORKED_APPROVED, WORKED_REJECTED)


@pytest.fixture(autouse=True)
def _april_2031() -> Iterator[None]:
    with pinned_clock(datetime(2031, 4, 1, 10, 0, tzinfo=UTC)):
        yield


async def _old_absence(
    session: AsyncSession, emp_id: UUID, day: date, status: str, day_type: str = "OT2_DAY"
) -> UUID:
    """A day closed ABSENT before DEC-89: the plan as its shortfall, in review for it."""
    rec = AttendanceRecord(
        employee_id=emp_id, work_date=day, review_status=status, business_status="ABSENT"
    )
    session.add(rec)
    await session.flush()
    calc = AttendanceCalculation(
        attendance_record_id=rec.id,
        version_no=1,
        reason="DAY_CLOSE",
        input_hash=uuid4().hex,
        standard_hours_minutes=480,
        worked_minutes=0,
        required_minutes=480,
        variation_minutes=-480,
        shortfall_minutes=480,
        grace_minutes=10,
        satisfied=False,
        day_type=day_type,
        assigned_count=1,
        business_status="ABSENT",
        flags=["SHORTFALL_BEYOND_GRACE", "NO_ATTENDANCE_EVENTS"],
        review_reasons=["Short hours", "No attendance data"],
    )
    session.add(calc)
    await session.flush()
    rec.current_calculation_id = calc.id
    return calc.id


async def _worked_before_dec89(session: AsyncSession, emp_id: UUID, day: date, status: str) -> None:
    """3 h of manual times on a holiday, then the day made to look as calculated before DEC-89:
    the plan as required hours, the rest of it short, and an older fingerprint."""
    admin = await get_or_create_system_admin(session)
    record = await AttendanceService.set_manual_times(
        session,
        employee_id=emp_id,
        work_date=day,
        first_site_entry=time(6, 0),
        last_site_exit=time(9, 30),
        accommodation_departure=None,
        accommodation_return=None,
        reason="Phone dead on the holiday",
        actor=admin,
    )
    calc = await session.get(AttendanceCalculation, record.current_calculation_id)
    assert calc is not None and calc.ot2_minutes > 0
    calc.required_minutes = 480
    calc.shortfall_minutes = 480 - calc.worked_minutes
    calc.variation_minutes = calc.worked_minutes - 480
    calc.flags = [*calc.flags, "SHORTFALL_BEYOND_GRACE"]
    calc.review_reasons = [*calc.review_reasons, "Short hours"]
    calc.input_hash = uuid4().hex
    record.review_status = status
    await session.flush()


async def _state(session: AsyncSession, emp_id: UUID, day: date) -> tuple:
    rec = (
        await session.execute(
            select(AttendanceRecord)
            .where(AttendanceRecord.employee_id == emp_id, AttendanceRecord.work_date == day)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    calc = await session.get(
        AttendanceCalculation, rec.current_calculation_id, populate_existing=True
    )
    assert calc is not None
    return (
        rec.business_status,
        rec.review_status,
        calc.required_minutes,
        calc.shortfall_minutes,
        calc,
    )


async def _cleanup(session: AsyncSession, emp_id: UUID, run_id: UUID) -> None:
    await session.rollback()
    await session.execute(
        delete(AttendanceManualTime).where(AttendanceManualTime.employee_id == emp_id)
    )
    await session.commit()
    await _delete_days(session, emp_id)
    await session.execute(delete(ScheduledWork).where(ScheduledWork.employee_id == emp_id))
    await session.execute(delete(EmployeeSalary).where(EmployeeSalary.employee_id == emp_id))
    await session.execute(
        delete(PublicHoliday).where(
            PublicHoliday.holiday_date.in_(HOLIDAYS), PublicHoliday.country == "AE"
        )
    )
    await session.execute(delete(PayrollRun).where(PayrollRun.id == run_id))
    await session.commit()


@pytest.mark.asyncio
async def test_old_holidays_and_weekly_offs_are_recalculated_once_outside_approved_months(
    db_session: AsyncSession,
) -> None:
    session = db_session
    item = await _item(session)
    emp = await _employee(session, "FRIDAY")
    session.add(
        EmployeeSalary(
            employee_id=emp.id,
            effective_from=date(2026, 1, 1),
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("2080.00"),
        )
    )
    for day in HOLIDAYS:
        session.add(PublicHoliday(holiday_date=day, name="Test holiday", country="AE"))
    run = PayrollRun(
        period_start=date(2031, 2, 1), period_end=date(2031, 2, 28), country="AE", status="APPROVED"
    )
    session.add(run)
    await session.commit()
    try:
        for day in (*HOLIDAYS, NORMAL_DAY, WEEKLY_OFF):
            await _plan(session, emp, item, day)
        feb_calc = await _old_absence(session, emp.id, FEB_HOLIDAY, "PENDING_REVIEW")
        await _old_absence(session, emp.id, ABSENT_PENDING, "PENDING_REVIEW")
        await _old_absence(session, emp.id, ABSENT_APPROVED, "APPROVED")
        normal_calc = await _old_absence(session, emp.id, NORMAL_DAY, "PENDING_REVIEW", "NORMAL")
        await _old_absence(session, emp.id, WEEKLY_OFF, "PENDING_REVIEW")
        await _worked_before_dec89(session, emp.id, WORKED_APPROVED, "APPROVED")
        await _worked_before_dec89(session, emp.id, WORKED_REJECTED, "REJECTED")
        await session.commit()

        counts = await recalculate_paid_days_off(session, employee_ids=[emp.id])
        await session.commit()
        assert counts == {
            "found": 5,
            "recalculated": 5,
            "absent_now_rest": 3,
            "left_review": 2,
            "unchanged": 0,
            "left_in_approved_months": 1,
        }

        # Absent holidays and the weekly-off cover: rest days, out of review, nothing required.
        for day in (ABSENT_PENDING, ABSENT_APPROVED, WEEKLY_OFF):
            status, review, required, short, calc = await _state(session, emp.id, day)
            assert (status, review, required, short) == ("REST", "AUTO", 0, 0), day
            assert calc.review_reasons == [] and calc.reason == RECALC_REASON
            assert "NO_ATTENDANCE_EVENTS" not in calc.flags

        # Worked holidays: the shortfall goes, the overtime and the decision stay.
        for day, decision in ((WORKED_APPROVED, "APPROVED"), (WORKED_REJECTED, "REJECTED")):
            status, review, required, short, calc = await _state(session, emp.id, day)
            assert (status, review, required, short) == ("PRESENT", decision, 0, 0), day
            assert calc.ot2_minutes > 0 and "Short hours" not in calc.review_reasons

        # Never touched: the approved month, and a normal working day.
        _, review, required, _, calc = await _state(session, emp.id, FEB_HOLIDAY)
        assert (calc.id, review, required) == (feb_calc, "PENDING_REVIEW", 480)
        status, review, _, _, calc = await _state(session, emp.id, NORMAL_DAY)
        assert (calc.id, status, review) == (normal_calc, "ABSENT", "PENDING_REVIEW")

        # The count is logged for the Admin (Settings > Audit Logs).
        entry = await session.scalar(
            select(AuditLog)
            .where(AuditLog.action == AUDIT_ACTION)
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
        assert entry is not None and (entry.diff or {}).get("recalculated") == 5

        # Idempotent: a second run finds nothing and changes nothing.
        versions = await session.scalar(
            select(func.count(AttendanceCalculation.id))
            .join(
                AttendanceRecord, AttendanceRecord.id == AttendanceCalculation.attendance_record_id
            )
            .where(AttendanceRecord.employee_id == emp.id)
        )
        again = await recalculate_paid_days_off(session, employee_ids=[emp.id])
        await session.commit()
        assert (again["found"], again["recalculated"]) == (0, 0)
        latest = await session.scalar(
            select(func.count(AttendanceCalculation.id))
            .join(
                AttendanceRecord, AttendanceRecord.id == AttendanceCalculation.attendance_record_id
            )
            .where(AttendanceRecord.employee_id == emp.id)
        )
        assert latest == versions
    finally:
        await _cleanup(session, emp.id, run.id)


def test_the_one_off_is_due_until_it_succeeds() -> None:
    now = datetime(2031, 4, 1, 10, 0, tzinfo=UTC)
    assert JOB in WorkerScheduler.due_jobs({}, "AE")
    done = ScheduledJobRun(job_name=JOB, last_success_at=now - timedelta(days=1))
    assert JOB not in WorkerScheduler.due_jobs({JOB: done}, "AE")
    # A failure is retried after ONE_OFF_RETRY_AFTER, not on every 60-second pass.
    just_failed = ScheduledJobRun(job_name=JOB, last_failure_at=now - timedelta(minutes=5))
    assert JOB not in WorkerScheduler.due_jobs({JOB: just_failed}, "AE")
    failed_long_ago = ScheduledJobRun(
        job_name=JOB, last_failure_at=now - ONE_OFF_RETRY_AFTER - timedelta(minutes=1)
    )
    assert JOB in WorkerScheduler.due_jobs({JOB: failed_long_ago}, "AE")


@pytest.mark.asyncio
async def test_the_scheduler_runs_it_once_and_records_the_counts(db_session: AsyncSession) -> None:
    await db_session.execute(delete(ScheduledJobRun).where(ScheduledJobRun.job_name == JOB))
    await db_session.commit()
    try:
        worker = WorkerScheduler()
        first = await worker.run_due_jobs(only={JOB})
        assert first == {JOB: "ok"}
        row = await db_session.scalar(
            select(ScheduledJobRun)
            .where(ScheduledJobRun.job_name == JOB)
            .execution_options(populate_existing=True)
        )
        assert row is not None and row.success_count == 1
        assert set((row.last_result or {}).keys()) >= {"found", "recalculated", "unchanged"}
        assert await worker.run_due_jobs(only={JOB}) == {}  # not due again
    finally:
        await db_session.execute(delete(ScheduledJobRun).where(ScheduledJobRun.job_name == JOB))
        await db_session.commit()
