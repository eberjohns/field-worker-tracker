"""Leave counts working days only, and never deducts more than the month's basic (DEC-80, owner
9 Dec 2026, pending client confirmation C7; audit 2026-12-09 M2)."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.payroll.models import EmployeeSalary
from fw.modules.scheduling.models import LeaveRequest
from fw.modules.settings.models import PublicHoliday
from fw.rules.payroll import capped_unpaid_leave_hours, leave_working_days
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user

MARCH = (date(2031, 3, 1), date(2031, 3, 31))  # Sundays: 2, 9, 16, 23, 30
WEEK = (date(2031, 3, 3), date(2031, 3, 9))  # Monday to Sunday
HOLIDAY = date(2031, 3, 5)  # a Wednesday


def test_leave_working_days() -> None:
    week = dict(period_start=MARCH[0], period_end=MARCH[1])
    assert leave_working_days(*WEEK, **week, weekly_off_day="SUNDAY", holidays=set()) == 6
    assert leave_working_days(*WEEK, **week, weekly_off_day="SUNDAY", holidays={HOLIDAY}) == 5
    assert leave_working_days(*WEEK, **week, weekly_off_day=None, holidays=set()) == 7
    # Only the days inside the period count.
    assert (
        leave_working_days(
            date(2031, 2, 24),
            date(2031, 3, 4),
            MARCH[0],
            MARCH[1],
            weekly_off_day="SUNDAY",
            holidays=set(),
        )
        == 3  # 1, 3 and 4 March (2 March is a Sunday)
    )
    assert leave_working_days(*MARCH, *MARCH, weekly_off_day="SUNDAY", holidays={HOLIDAY}) == 25


def test_unpaid_leave_hours_are_capped_at_the_divisor() -> None:
    assert capped_unpaid_leave_hours(Decimal("48"), Decimal("208")) == Decimal("48")
    assert capped_unpaid_leave_hours(Decimal("250"), Decimal("208")) == Decimal("208")


@pytest.mark.asyncio
async def test_draft_counts_working_days_and_caps_the_month(db_session: AsyncSession) -> None:
    session = db_session
    await _cleanup_period(session, *MARCH, country="AE")
    week_worker = await _create_test_employee(session, f"LW{uuid4().hex[:6]}", "Week", country="AE")
    month_worker = await _create_test_employee(
        session, f"LW{uuid4().hex[:6]}", "Month", country="AE"
    )
    week_worker.weekly_off_day = "SUNDAY"  # month_worker has none: the country's (Sunday)
    for emp, std in ((week_worker, "8.0"), (month_worker, "10.0")):
        session.add(
            EmployeeSalary(
                employee_id=emp.id,
                effective_from=date(2030, 1, 1),
                standard_hours=Decimal(std),
                basic_salary=Decimal("2080.00"),
            )
        )
    holiday = PublicHoliday(holiday_date=HOLIDAY, name="Test holiday", country="AE")
    session.add(holiday)
    admin, token = await _create_test_user(session, None, "ADMIN")
    for emp, (start, end) in ((week_worker, WEEK), (month_worker, MARCH)):
        session.add(
            LeaveRequest(
                employee_id=emp.id,
                leave_type="UNPAID",
                from_date=start,
                to_date=end,
                status="APPROVED",
                reason="test",
                recorded_by_user_id=admin.id,
            )
        )
    await session.commit()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post(
                "/api/v1/payroll/runs",
                headers={"Authorization": f"Bearer {token}"},
                json={"period_start": str(MARCH[0]), "period_end": str(MARCH[1]), "country": "AE"},
            )
        assert r.status_code == 201, r.text
        recs = {rec["employee_id"]: rec for rec in r.json()["records"]}

        # A week, Sunday off, a holiday on Wednesday: 5 days x 8 h = 40 h, not 7 x 8 = 56 h.
        week = recs[str(week_worker.id)]
        assert Decimal(week["unpaid_leave_hours"]) == Decimal("40")
        assert Decimal(week["missed_hours_deduction"]) == Decimal("400.00")
        assert week["snapshot"]["leave_days_basis"] == "WORKING_DAYS"
        assert week["snapshot"]["unpaid_leave_capped"] is False

        # The whole month: 25 working days x 10 h = 250 h counted, 208 h deducted = the basic.
        month = recs[str(month_worker.id)]
        assert Decimal(month["unpaid_leave_hours"]) == Decimal("208")
        assert Decimal(month["missed_hours_deduction"]) == Decimal("2080.00")
        assert Decimal(month["snapshot"]["unpaid_leave_hours_counted"]) == Decimal("250")
        assert month["snapshot"]["unpaid_leave_capped"] is True
        assert month["snapshot"]["weekly_off_day"] == "SUNDAY"
    finally:
        await session.execute(
            delete(LeaveRequest).where(
                LeaveRequest.employee_id.in_([week_worker.id, month_worker.id])
            )
        )
        await session.delete(holiday)
        await session.commit()
        await _cleanup_period(session, *MARCH, country="AE")
