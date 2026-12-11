"""How much of a day's shortfall payroll deducts, and when (DEC-75, DEC-85; both pending client
confirmation)."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.attendance import AttendanceCalculation, AttendanceRecord
from fw.modules.payroll.models import EmployeeSalary
from fw.modules.settings.models import CompanySettingValue
from fw.rules.payroll import deductible_shortfall_minutes
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user

NOV = (date(2026, 11, 1), date(2026, 11, 30))


@pytest.mark.parametrize(
    ("shortfall", "grace_applies", "rounding", "expected"),
    [
        (0, True, 15, 0),
        (9, True, 15, 0),  # inside the 10-minute grace
        (10, True, 15, 0),  # the grace edge is still grace
        (11, True, 15, 0),  # beyond the grace, but less than one 15-minute block
        (14, True, 15, 0),
        (15, True, 15, 15),
        (37, True, 15, 30),  # whole blocks, rounded down
        (480, True, 15, 480),  # an approved absent day
        (9, False, 15, 0),  # grace off: still under one block
        (9, False, 0, 9),  # grace off, no rounding: every minute (the old rule)
        (37, True, 0, 37),
        (37, True, 1, 37),
    ],
)
def test_deductible_shortfall_minutes(shortfall, grace_applies, rounding, expected) -> None:
    assert (
        deductible_shortfall_minutes(
            shortfall, 10, grace_applies=grace_applies, rounding_minutes=rounding
        )
        == expected
    )


async def _day(
    session: AsyncSession,
    emp_id,
    day: date,
    shortfall: int,
    review_status: str = "APPROVED",
    review_reasons: list[str] | None = None,
) -> None:
    rec = AttendanceRecord(employee_id=emp_id, work_date=day, review_status=review_status)
    session.add(rec)
    await session.flush()
    calc = AttendanceCalculation(
        attendance_record_id=rec.id,
        version_no=1,
        input_hash=uuid4().hex,
        review_reasons=review_reasons or [],
        flags=["SHORTFALL_BEYOND_GRACE"] if review_reasons else [],
        required_minutes=480,
        worked_minutes=480 - shortfall,
        shortfall_minutes=shortfall,
        grace_minutes=10,
        business_status="PRESENT",
    )
    session.add(calc)
    await session.flush()
    rec.current_calculation_id = calc.id


async def _setting(session: AsyncSession, key: str, value) -> CompanySettingValue:
    row = CompanySettingValue(setting_key=key, country="AE", value=value, effective_from=NOV[0])
    session.add(row)
    return row


@pytest.mark.asyncio
async def test_draft_deducts_only_shortfall_beyond_grace_in_whole_blocks(
    db_session: AsyncSession,
) -> None:
    session = db_session
    await _cleanup_period(session, *NOV)
    emp = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "Short Worker")
    session.add(
        EmployeeSalary(
            employee_id=emp.id,
            effective_from=date(2026, 1, 1),
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("2080.00"),
        )
    )
    # 9 + 9 + 8 inside the grace, 37 and 22 beyond it: 85 measured.
    for d, short in [(1, 9), (2, 9), (5, 8), (6, 37), (7, 22)]:
        await _day(session, emp.id, date(2026, 11, d), short)
    await session.commit()

    _, token = await _create_test_user(session, None, "ADMIN")
    headers = {"Authorization": f"Bearer {token}"}

    async def draft() -> dict:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post(
                "/api/v1/payroll/runs",
                headers=headers,
                json={"period_start": str(NOV[0]), "period_end": str(NOV[1]), "country": "AE"},
            )
            assert r.status_code == 201, r.text
        rec = next(x for x in r.json()["records"] if x["employee_id"] == str(emp.id))
        return rec

    # Defaults (grace applies, 15-minute blocks): 37 -> 30, 22 -> 15; 45 min = 0.75 h.
    rec = await draft()
    assert Decimal(rec["shortfall_hours"]) == Decimal("0.75")
    assert rec["snapshot"]["shortfall_minutes_measured"] == 85
    assert rec["snapshot"]["shortfall_minutes_deducted"] == 45
    assert rec["snapshot"]["settings"]["shortfall_grace_applies"] is True
    assert rec["snapshot"]["settings"]["shortfall_rounding_minutes"] == 15
    # 0.75 h at 2080 / 208 = 10 an hour.
    assert Decimal(rec["missed_hours_deduction"]) == Decimal("7.50")

    # The old rule (no grace, every minute), set for AE from 1 November: all 85 minutes.
    rows = [
        await _setting(session, "shortfall_grace_applies", False),
        await _setting(session, "shortfall_rounding_minutes", 0),
    ]
    await session.commit()
    rec = await draft()
    assert rec["snapshot"]["shortfall_minutes_deducted"] == 85
    assert Decimal(rec["shortfall_hours"]) == Decimal("1.42")

    for row in rows:
        await session.delete(row)
    await session.commit()
    await _cleanup_period(session, *NOV)
    recs = (
        (
            await session.execute(
                select(AttendanceRecord).where(AttendanceRecord.employee_id == emp.id)
            )
        )
        .scalars()
        .all()
    )
    for r in recs:
        r.current_calculation_id = None
    await session.flush()
    for r in recs:
        for c in (
            await session.execute(
                select(AttendanceCalculation).where(
                    AttendanceCalculation.attendance_record_id == r.id
                )
            )
        ).scalars():
            await session.delete(c)
        await session.flush()
        await session.delete(r)
    await session.commit()


async def _delete_days(session: AsyncSession, emp_id) -> None:
    recs = (
        (
            await session.execute(
                select(AttendanceRecord).where(AttendanceRecord.employee_id == emp_id)
            )
        )
        .scalars()
        .all()
    )
    for r in recs:
        r.current_calculation_id = None
    await session.flush()
    for r in recs:
        for c in (
            await session.execute(
                select(AttendanceCalculation).where(
                    AttendanceCalculation.attendance_record_id == r.id
                )
            )
        ).scalars():
            await session.delete(c)
        await session.flush()
        await session.delete(r)
    await session.commit()


@pytest.mark.asyncio
async def test_short_day_is_deducted_only_once_approved(db_session: AsyncSession) -> None:
    """DEC-85 (owner, 11 Dec 2026): a short day's shortfall beyond the grace waits for approval."""
    session = db_session
    await _cleanup_period(session, *NOV)
    emp = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "Short Day Worker")
    session.add(
        EmployeeSalary(
            employee_id=emp.id,
            effective_from=date(2026, 1, 1),
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("2080.00"),
        )
    )
    short = ["Short hours"]
    # 37 minutes short, in review: 30 would be deducted (DEC-75), but not before approval.
    await _day(session, emp.id, date(2026, 11, 3), 37, "PENDING_REVIEW", short)
    # 22 minutes short, approved: 15 deducted now.
    await _day(session, emp.id, date(2026, 11, 4), 22, "APPROVED", short)
    # 50 minutes short, rejected: never deducted, not pending.
    await _day(session, emp.id, date(2026, 11, 5), 50, "REJECTED", short)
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
    rec = next(x for x in run["records"] if x["employee_id"] == str(emp.id))

    assert rec["snapshot"]["shortfall_minutes_deducted"] == 15
    assert rec["snapshot"]["shortfall_minutes_pending"] == 30
    assert Decimal(rec["shortfall_hours"]) == Decimal("0.25")
    assert Decimal(rec["missed_hours_deduction"]) == Decimal("2.50")  # 0.25 h at 10 an hour
    mine = [i for i in issues["issues"] if i["employee_id"] == str(emp.id)]
    pending = [i for i in mine if i["issue_type"] == "PENDING_SHORTFALL"]
    assert [i["work_date"] for i in pending] == ["2026-11-03"]
    assert "Deducted only once approved" in pending[0]["details"]
    assert issues["pending_shortfall_count"] >= 1

    await _cleanup_period(session, *NOV)
    await _delete_days(session, emp.id)
