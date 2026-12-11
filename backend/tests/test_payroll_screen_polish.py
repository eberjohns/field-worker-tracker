"""Payroll screen polish (owner, 7 Dec 2026).

1. A non-worker with no scheduled work and no attendance in the month is "Not tracked": no
   shortfall is ever counted for them; approved unpaid leave is still deducted (DEC-49 kept).
2. Without a salary structure a record has no real cost: zero costs, no job cost allocation, and
   it stays out of the run's totals; the issue says so.
3. A new draft issue lists the workers with no scheduled work in the month.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.payroll.breakdown import record_not_tracked
from fw.modules.payroll.models import EmployeeSalary, JobCostAllocation, PayrollRecord
from fw.modules.scheduling.models import LeaveRequest
from tests.system_admin import get_or_create_system_admin
from tests.test_batch54_budget import _item, _work, _worksite
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user

JUNE = (date(2026, 6, 1), date(2026, 6, 30))


def _salary(emp_id) -> EmployeeSalary:
    return EmployeeSalary(
        employee_id=emp_id,
        effective_from=date(2026, 1, 1),
        standard_hours=Decimal("8.0"),
        basic_salary=Decimal("2080.00"),
    )


def test_record_not_tracked_reads_snapshot_then_falls_back() -> None:
    assert record_not_tracked({"not_tracked": True}, "WORKER", Decimal("10")) is True
    assert record_not_tracked({"not_tracked": False}, "SUPERVISOR", Decimal("0")) is False
    # Drafts made before the flag existed.
    assert record_not_tracked({}, "SUPERVISOR", Decimal("0")) is True
    assert record_not_tracked({}, "WORKER", Decimal("0")) is False
    assert record_not_tracked({}, "ENGINEER", Decimal("8")) is False
    assert record_not_tracked({"attendance_calculation_ids": ["x"]}, "ENGINEER", 0) is False


@pytest.mark.asyncio
async def test_draft_not_tracked_missing_salary_and_no_schedule(db_session: AsyncSession) -> None:
    session = db_session
    await _cleanup_period(session, *JUNE)
    site, _ = await _worksite(session, start=date(2026, 1, 1), country="AE")
    item = _item(site, "A", "8")
    session.add(item)
    await session.flush()

    def tid() -> str:
        return f"T_{uuid4().hex[:6]}"

    planned = await _create_test_employee(session, tid(), "Planned Worker")
    unplanned = await _create_test_employee(session, tid(), "Unplanned Worker")
    sup = await _create_test_employee(session, tid(), "Office Supervisor", role="SUPERVISOR")
    eng = await _create_test_employee(session, tid(), "Planned Engineer", role="ENGINEER")
    no_salary = await _create_test_employee(session, tid(), "No Salary Worker")
    session.add_all([_salary(e.id) for e in (planned, unplanned, sup, eng)])
    session.add_all(
        [
            _work(planned.id, item, date(2026, 6, 3), "8"),
            _work(eng.id, item, date(2026, 6, 4), "8"),
            _work(no_salary.id, item, date(2026, 6, 5), "8"),
        ]
    )
    admin = await get_or_create_system_admin(session)
    # Two days of approved unpaid leave for the not-tracked supervisor: still deducted.
    leave = LeaveRequest(
        employee_id=sup.id,
        leave_type="UNPAID",
        from_date=date(2026, 6, 10),
        to_date=date(2026, 6, 11),
        status="APPROVED",
        reason="test",
        recorded_by_user_id=admin.id,
    )
    session.add(leave)
    await session.commit()

    _, token = await _create_test_user(session, None, "ADMIN")
    headers = {"Authorization": f"Bearer {token}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(
            "/api/v1/payroll/runs",
            headers=headers,
            json={"period_start": str(JUNE[0]), "period_end": str(JUNE[1]), "country": "AE"},
        )
        assert r.status_code == 201, r.text
        run = r.json()
        issues = (await c.get(f"/api/v1/payroll/runs/{run['id']}/issues", headers=headers)).json()

    by_emp = {rec["employee_id"]: rec for rec in run["records"]}

    # 1. Not tracked: the supervisor with no plan and no attendance, not the planned engineer.
    s = by_emp[str(sup.id)]
    assert s["not_tracked"] is True
    assert Decimal(s["shortfall_hours"]) == 0
    assert Decimal(s["unpaid_leave_hours"]) == Decimal("16.0")
    assert Decimal(s["missed_hours_deduction"]) > 0
    assert by_emp[str(eng.id)]["not_tracked"] is False
    assert by_emp[str(unplanned.id)]["not_tracked"] is False

    # 2. Missing salary: no cost, no allocation, out of the totals.
    ns = by_emp[str(no_salary.id)]
    assert ns["missing_salary_structure"] is True
    for key in ("gross_pay", "provisions", "per_month_provision", "final_total_staff_cost"):
        assert Decimal(ns[key]) == 0, key
    assert by_emp[str(planned.id)]["missing_salary_structure"] is False
    allocations = (
        (
            await session.execute(
                select(JobCostAllocation)
                .join(PayrollRecord, JobCostAllocation.payroll_record_id == PayrollRecord.id)
                .where(PayrollRecord.id == ns["id"])
            )
        )
        .scalars()
        .all()
    )
    assert allocations == []
    totals = run["totals_snapshot"]
    assert Decimal(totals["final_total_staff_cost_total"]) == sum(
        (Decimal(rec["final_total_staff_cost"]) for rec in run["records"]), Decimal("0")
    )
    assert totals["missing_salary_structure_count"] >= 1
    assert totals["not_tracked_count"] >= 1
    missing = [i for i in issues["issues"] if i["issue_type"] == "MISSING_SALARY_STRUCTURE"]
    assert str(no_salary.id) in {i["employee_id"] for i in missing}
    assert all("left out of the employer cost total" in i["details"] for i in missing)
    assert not any(
        i["issue_type"] == "COST_NOT_ALLOCATED" and i["employee_id"] == str(no_salary.id)
        for i in issues["issues"]
    )

    # 3. Workers with no scheduled work: listed; non-workers and planned workers are not.
    no_sched = {
        i["employee_id"] for i in issues["issues"] if i["issue_type"] == "NO_SCHEDULED_WORK"
    }
    assert str(unplanned.id) in no_sched
    assert {str(planned.id), str(sup.id), str(eng.id), str(no_salary.id)}.isdisjoint(no_sched)
    assert issues["no_scheduled_work_count"] == len(no_sched)
    # The rule is visible (client feedback, 10 Dec 2026): with no plan nothing counts as missed,
    # so the gross is the monthly salary, and the issue says so.
    u = by_emp[str(unplanned.id)]
    assert Decimal(u["shortfall_hours"]) == 0
    assert Decimal(u["missed_hours_deduction"]) == 0
    assert Decimal(u["gross_pay"]) == Decimal(u["salary_portion"])
    assert all(
        "paid the monthly salary" in i["details"]
        for i in issues["issues"]
        if i["issue_type"] == "NO_SCHEDULED_WORK"
    )

    await session.delete(leave)
    await session.commit()
    await _cleanup_period(session, *JUNE)
