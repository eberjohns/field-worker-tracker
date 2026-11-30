"""Payroll job cost allocation by approved attended hours (owner, 25 Nov 2026).

The draft splits each worker's final staff cost over the worksites they attended on approved
days, the same hours planned vs actual uses. Scheduled hours are only the fallback for a
worker with no approved attended minutes; a worker with neither is listed as not allocated.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.attendance import (
    AttendanceCalculation,
    AttendanceRecord,
    approved_attended_minutes,
)
from fw.modules.budget.repository import BudgetRepository
from fw.modules.org.models import RegisteredDevice
from fw.modules.payroll.models import EmployeeSalary, JobCostAllocation, PayrollRecord
from fw.rules.attendance import MANUAL_TIMES_FLAG
from fw.rules.payroll import ATTENDED, NONE, SCHEDULED, allocation_minutes
from tests.test_batch54_budget import _attended, _item, _work, _worksite
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user

APRIL = (date(2026, 4, 1), date(2026, 4, 30))


def test_allocation_minutes_prefers_attended_then_scheduled() -> None:
    assert allocation_minutes({"A": 120, "B": 0}, {"A": 480}) == ({"A": 120}, ATTENDED)
    assert allocation_minutes({}, {"A": 480, "B": 0}) == ({"A": 480}, SCHEDULED)
    assert allocation_minutes({"A": 0}, {}) == ({}, NONE)


async def _salary(session: AsyncSession, emp_id) -> None:
    session.add(
        EmployeeSalary(
            employee_id=emp_id,
            effective_from=date(2026, 1, 1),
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("1000.00"),
        )
    )


async def _device(session: AsyncSession, emp_id) -> RegisteredDevice:
    dev = RegisteredDevice(
        employee_id=emp_id,
        device_identifier=f"d{uuid4().hex[:8]}",
        platform="ANDROID",
        is_active=True,
    )
    session.add(dev)
    await session.flush()
    return dev


async def _manual_day(session: AsyncSession, emp_id, ws_id, day: date, minutes: int) -> None:
    """An approved day calculated from manual times: no site_visits rows, visits in the snapshot."""
    rec = AttendanceRecord(employee_id=emp_id, work_date=day, review_status="APPROVED")
    session.add(rec)
    await session.flush()
    calc = AttendanceCalculation(
        attendance_record_id=rec.id,
        version_no=1,
        input_hash=uuid4().hex,
        review_reasons=[],
        flags=[MANUAL_TIMES_FLAG],
        visits_snapshot=[
            {"place_type": "ACCOMMODATION", "worksite_id": None, "duration_minutes": 30},
            {"place_type": "SITE", "worksite_id": str(ws_id), "duration_minutes": minutes},
        ],
    )
    session.add(calc)
    await session.flush()
    rec.current_calculation_id = calc.id


async def _draft(session: AsyncSession) -> tuple[str, dict]:
    _, token = await _create_test_user(session, None, "ADMIN")
    headers = {"Authorization": f"Bearer {token}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(
            "/api/v1/payroll/runs",
            headers=headers,
            json={"period_start": str(APRIL[0]), "period_end": str(APRIL[1]), "country": "AE"},
        )
        assert r.status_code == 201, r.text
        run_id = r.json()["id"]
        issues = await c.get(f"/api/v1/payroll/runs/{run_id}/issues", headers=headers)
        assert issues.status_code == 200, issues.text
    return run_id, issues.json()


@pytest.mark.asyncio
async def test_draft_allocates_cost_by_approved_attended_minutes(db_session: AsyncSession) -> None:
    session = db_session
    await _cleanup_period(session, *APRIL)
    site_a, _ = await _worksite(session, start=date(2026, 1, 1), country="AE")
    site_b, _ = await _worksite(session, start=date(2026, 1, 1), country="AE")
    item_a = _item(site_a, "A", "8")
    session.add(item_a)
    await session.flush()

    emp = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "Attended Worker")
    idle = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "Nowhere Worker")
    await _salary(session, emp.id)
    await _salary(session, idle.id)
    dev = await _device(session, emp.id)

    # Planned: 8 h at site A on three days. Attended: mostly site B.
    days = [date(2026, 4, 6), date(2026, 4, 7), date(2026, 4, 8), date(2026, 4, 9)]
    session.add_all([_work(emp.id, item_a, d, "8") for d in days[:3]])
    await _attended(session, emp.id, dev.id, site_a.id, days[0], 120, approved=True)
    await _attended(session, emp.id, dev.id, site_b.id, days[1], 480, approved=True)
    # A day still in review doesn't count.
    await _attended(session, emp.id, dev.id, site_a.id, days[2], 480, approved=False)
    # A manual-times day counts through its calculation's visits.
    await _manual_day(session, emp.id, site_b.id, days[3], 300)
    await session.commit()

    run_id, issues = await _draft(session)

    record = (
        await session.execute(
            select(PayrollRecord).where(
                PayrollRecord.payroll_run_id == run_id, PayrollRecord.employee_id == emp.id
            )
        )
    ).scalar_one()
    assert record.snapshot["cost_allocation_basis"] == ATTENDED
    allocations = (
        (
            await session.execute(
                select(JobCostAllocation).where(JobCostAllocation.payroll_record_id == record.id)
            )
        )
        .scalars()
        .all()
    )
    by_site = {a.worksite_id: a for a in allocations}
    assert set(by_site) == {site_a.id, site_b.id}
    assert by_site[site_a.id].worked_minutes == 120
    assert by_site[site_b.id].worked_minutes == 480 + 300
    # The parts add up to the final staff cost exactly, split 120 : 780.
    assert sum((a.allocated_amount for a in allocations), Decimal("0")) == (
        record.final_total_staff_cost
    )
    assert by_site[site_b.id].allocated_amount > by_site[site_a.id].allocated_amount * 6

    # The worker with no attendance and no plan is listed as not allocated.
    types = {(i["issue_type"], i["employee_id"]) for i in issues["issues"]}
    assert ("COST_NOT_ALLOCATED", str(idle.id)) in types
    assert issues["cost_not_allocated_count"] >= 1
    assert ("COST_BY_SCHEDULE", str(emp.id)) not in types

    # Planned vs actual reads the same minutes (manual day included, review day excluded).
    pva = await BudgetRepository.approved_visit_minutes(
        session, [site_a.id, site_b.id], APRIL[0], APRIL[1]
    )
    mine = sorted((ws, d, m) for e, ws, d, m in pva if e == emp.id)
    assert mine == sorted(
        [(site_a.id, days[0], 120), (site_b.id, days[1], 480), (site_b.id, days[3], 300)]
    )
    shared = await approved_attended_minutes(session, APRIL[0], APRIL[1], employee_ids=[emp.id])
    assert sorted((ws, d, m) for _e, ws, d, m in shared) == mine

    await _cleanup_period(session, *APRIL)


@pytest.mark.asyncio
async def test_approved_attended_minutes_filters() -> None:
    # Empty filters return nothing without touching the database.
    assert await approved_attended_minutes(None, APRIL[0], APRIL[1], employee_ids=[]) == []  # type: ignore[arg-type]
    assert await approved_attended_minutes(None, APRIL[0], APRIL[1], worksite_ids=[]) == []  # type: ignore[arg-type]
