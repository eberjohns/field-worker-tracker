"""Public holidays and weekly offs are paid days off (O10, DEC-89; owner, 15 Dec 2026).

Never deducted: work scheduled on them (ADR-032 keeps holidays scheduled) is paid as OT2 when
worked, approved like other overtime (DEC-01), and not working it is a rest day, not an absence.
Before:
- a holiday scheduled for 8 h and not worked was ABSENT with 480 min short, in review, and
  deducted 8 h once approved (audit PAY-1 probe: SA National Day, 80.00);
- day close marked every scheduled worker ABSENT on a public holiday (it skipped weekly offs);
- 3 h worked on a weekly off scheduled for 8 h measured 300 min short ("Short hours").

Worked examples: 8 h standard, basic 2,080.00, so 10.00 an hour and OT2 at 15.00 an hour.
"""

from datetime import date, time
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.attendance import AttendanceCalculation, AttendanceRecord
from fw.modules.attendance.day_close import DayCloseService
from fw.modules.settings import PublicHoliday
from fw.rules.payroll import regular_shortfall_minutes
from tests.test_day_close_absent import _employee, _item, _plan
from tests.test_overtime_hours_not_deducted import _engine_day, _store, _worker
from tests.test_payroll_api import _cleanup_period, _create_test_user
from tests.test_shortfall_deduction import _delete_days

NOV = (date(2026, 11, 1), date(2026, 11, 30))


# --- The engine -----------------------------------------------------------------------------


def test_a_scheduled_holiday_not_worked_is_a_rest_day() -> None:
    day = _engine_day(date(2026, 11, 10), [8.0], None, holiday=True)
    assert day.business_status == "REST"  # before: ABSENT
    assert (day.required_minutes, day.shortfall_minutes) == (0, 0)  # before: 480, 480
    assert day.review_status == "AUTO"  # before: PENDING_REVIEW, "Short hours"
    assert day.review_reasons == []
    assert (day.ot1_minutes, day.ot2_minutes, day.day_type) == (0, 0, "OT2_DAY")


def test_work_on_a_weekly_off_is_ot2_in_review_with_no_shortfall() -> None:
    # Scheduled for 8 h, worked 06:00-09:30 (3 h after the break).
    day = _engine_day(date(2026, 11, 8), [8.0], time(9, 30), weekly_off=True)
    assert (day.ot2_minutes, day.ot1_minutes) == (180, 0)
    assert day.shortfall_minutes == 0  # before: 300
    assert day.business_status == "PRESENT"
    # Approved like other overtime (DEC-01), and only for that.
    assert (day.review_status, day.review_reasons) == ("PENDING_REVIEW", ["Overtime"])


def test_a_normal_day_not_worked_is_still_absent() -> None:
    day = _engine_day(date(2026, 11, 9), [8.0], None)
    assert (day.business_status, day.shortfall_minutes, day.review_status) == (
        "ABSENT",
        480,
        "PENDING_REVIEW",
    )


def test_payroll_never_deducts_a_holiday_or_weekly_off() -> None:
    for worked in (0, 180):
        assert (
            regular_shortfall_minutes(
                480 - worked,
                required_minutes=480,
                worked_minutes=worked,
                standard_minutes=480,
                is_ot2_day=True,
            )
            == 0
        )


# --- Day close ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_day_close_skips_a_public_holiday(db_session: AsyncSession) -> None:
    holiday = date(2031, 3, 11)  # a Tuesday, far from other tests' months
    item = await _item(db_session)
    emp = await _employee(db_session, "FRIDAY")
    await _plan(db_session, emp, item, holiday)
    row = PublicHoliday(holiday_date=holiday, name="Test holiday", country="AE")
    db_session.add(row)
    await db_session.commit()
    try:
        result = await DayCloseService.close_day(db_session, holiday, "AE")
        await db_session.commit()
        assert result["absent"] == 0  # before: 1
        assert result["skipped_holiday"] >= 1
        record = await db_session.scalar(
            select(AttendanceRecord).where(
                AttendanceRecord.employee_id == emp.id, AttendanceRecord.work_date == holiday
            )
        )
        assert record is None
    finally:
        await db_session.execute(delete(PublicHoliday).where(PublicHoliday.id == row.id))
        await db_session.commit()


# --- Payroll: worked examples ----------------------------------------------------------------


async def _old_holiday_absence(
    session: AsyncSession, emp_id: UUID, day: date, review_status: str
) -> None:
    """A scheduled holiday not worked, as calculated before DEC-89: ABSENT, 480 min short."""
    rec = AttendanceRecord(employee_id=emp_id, work_date=day, review_status=review_status)
    session.add(rec)
    await session.flush()
    calc = AttendanceCalculation(
        attendance_record_id=rec.id,
        version_no=1,
        input_hash=uuid4().hex,
        standard_hours_minutes=480,
        worked_minutes=0,
        required_minutes=480,
        variation_minutes=-480,
        shortfall_minutes=480,
        grace_minutes=10,
        satisfied=False,
        day_type="OT2_DAY",
        assigned_count=1,
        business_status="ABSENT",
        flags=["SHORTFALL_BEYOND_GRACE", "NO_ATTENDANCE_EVENTS"],
        review_reasons=["Short hours", "No attendance data"],
    )
    session.add(calc)
    await session.flush()
    rec.current_calculation_id = calc.id


@pytest.mark.asyncio
async def test_holidays_and_weekly_offs_are_paid_days_off_in_payroll(
    db_session: AsyncSession,
) -> None:
    session = db_session
    await _cleanup_period(session, *NOV)
    emp = await _worker(session)

    # Sun 8 Nov, weekly-off cover worked a full 8 h (06:00-14:30), approved: 8 h OT2.
    await _store(
        session,
        emp,
        date(2026, 11, 8),
        _engine_day(date(2026, 11, 8), [8.0], time(14, 30), weekly_off=True),
    )
    # Tue 10 Nov, a holiday scheduled for 8 h and not worked: a rest day, nothing to approve.
    await _store(
        session,
        emp,
        date(2026, 11, 10),
        _engine_day(date(2026, 11, 10), [8.0], None, holiday=True),
        "AUTO",
    )
    # Wed 11 Nov, the same calculated before DEC-89 and approved as absent (before: 8 h, 80.00).
    await _old_holiday_absence(session, emp, date(2026, 11, 11), "APPROVED")
    # Thu 12 Nov, the same still in review: not an issue to clear (before: PENDING_ABSENCE).
    await _old_holiday_absence(session, emp, date(2026, 11, 12), "PENDING_REVIEW")
    # Sun 15 Nov, weekly off worked 3 h, overtime not yet approved: not paid yet, not deducted.
    await _store(
        session,
        emp,
        date(2026, 11, 15),
        _engine_day(date(2026, 11, 15), [8.0], time(9, 30), weekly_off=True),
        "PENDING_REVIEW",
    )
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
    rec = next(x for x in run["records"] if x["employee_id"] == str(emp))

    assert Decimal(rec["ot2_hours"]) == Decimal("8.00")
    assert Decimal(rec["ot2_amount"]) == Decimal("120.00")  # 8 h x 15.00
    assert Decimal(rec["shortfall_hours"]) == Decimal("0.00")
    assert Decimal(rec["missed_hours_deduction"]) == Decimal("0.00")
    assert rec["snapshot"]["shortfall_minutes_deducted"] == 0
    assert rec["snapshot"]["shortfall_minutes_pending"] == 0
    # Nothing deducted: net pay is the gross, the monthly salary plus the approved OT2.
    assert Decimal(rec["net_pay"]) == Decimal(rec["gross_pay"])
    assert Decimal(rec["gross_pay"]) == Decimal(rec["salary_portion"]) + Decimal("120.00")

    mine = [i for i in issues["issues"] if i["employee_id"] == str(emp)]
    assert [i["work_date"] for i in mine if i["issue_type"] == "UNAPPROVED_OVERTIME"] == [
        "2026-11-15"
    ]
    assert not [i for i in mine if i["issue_type"] in ("PENDING_ABSENCE", "PENDING_SHORTFALL")]

    await _cleanup_period(session, *NOV)
    await _delete_days(session, emp)
