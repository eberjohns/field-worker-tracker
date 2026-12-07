"""Supervision cost to worksites (DEC-77, owner 7 Dec 2026).

A supervisor's, superintendent's or engineer's cost, when they have no minutes of their own,
goes to the worksites they answer for, weighted by their crew's approved attended minutes; with
no worksites, the overhead pool spreads it by each site's share of worker cost. Budget vs actual
shows it on its own line: real supervision cost replaces actual = planned on the matching
budget-only lines (it counts once), and with no matching line it is "Supervision, unbudgeted".
"""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.db import async_session_factory
from fw.main import app
from fw.modules.budget import BudgetService
from fw.modules.jobs.models import WorksiteSupervisor
from fw.modules.org.models import EmployeeReportingLine
from fw.modules.payroll.models import (
    EmployeeSalary,
    JobCostAllocation,
    PayrollRecord,
    PayrollRun,
)
from fw.modules.reports.handlers.job_costing import fetch_job_costing
from fw.modules.reports.schemas import ReportFilterParams
from fw.modules.settings.models import CompanySettingValue
from fw.rules.payroll import (
    NONE,
    SUPERVISION,
    SUPERVISION_POOL,
    responsibility_weights,
    supervision_weights,
)
from tests.test_batch6_features import db_required
from tests.test_batch54_budget import _attended, _item, _worksite
from tests.test_cost_by_attended_hours import _device
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user

JAN = (date(2026, 1, 1), date(2026, 1, 31))
MAY = (date(2026, 5, 1), date(2026, 5, 31))


def test_responsibility_weights() -> None:
    # Crew minutes on the person's own sites only; other sites don't count.
    assert responsibility_weights({"A", "B"}, {"A": 300, "B": 100, "X": 999}) == {
        "A": 300,
        "B": 100,
    }
    # The crew attended none of them: an equal share each.
    assert responsibility_weights({"A", "B"}, {"X": 50}) == {"A": 1, "B": 1}


def test_supervision_weights_basis() -> None:
    pool = {"A": Decimal("700"), "C": Decimal("300"), "Z": Decimal("0")}
    assert supervision_weights({"A"}, {"A": 60}, pool) == ({"A": Decimal(60)}, SUPERVISION)
    assert supervision_weights(set(), {}, pool) == (
        {"A": Decimal("700"), "C": Decimal("300")},
        SUPERVISION_POOL,
    )
    assert supervision_weights(set(), {}, {}) == ({}, NONE)


def _salary(emp_id: UUID, basic: str = "3000.00") -> EmployeeSalary:
    return EmployeeSalary(
        employee_id=emp_id,
        effective_from=date(2025, 1, 1),
        standard_hours=Decimal("8.0"),
        basic_salary=Decimal(basic),
    )


async def _allocations(session: AsyncSession, run_id: str, emp_id: UUID) -> list[JobCostAllocation]:
    return list(
        (
            await session.execute(
                select(JobCostAllocation)
                .join(PayrollRecord, JobCostAllocation.payroll_record_id == PayrollRecord.id)
                .where(PayrollRecord.payroll_run_id == run_id, PayrollRecord.employee_id == emp_id)
            )
        )
        .scalars()
        .all()
    )


@pytest.mark.asyncio
async def test_draft_allocates_supervision_by_responsibility_then_pool(
    db_session: AsyncSession,
) -> None:
    session = db_session
    await _cleanup_period(session, *JAN)
    site_a, _ = await _worksite(session, start=date(2025, 1, 1), country="AE")
    site_b, _ = await _worksite(session, start=date(2025, 1, 1), country="AE")
    site_c, _ = await _worksite(session, start=date(2025, 1, 1), country="AE")

    def tid() -> str:
        return f"T_{uuid4().hex[:6]}"

    sup = await _create_test_employee(session, tid(), "Sup", role="SUPERVISOR")
    eng = await _create_test_employee(session, tid(), "Eng", role="ENGINEER")
    boss = await _create_test_employee(session, tid(), "Unlinked", role="SUPERINTENDENT")
    w1 = await _create_test_employee(session, tid(), "Crew One")
    w2 = await _create_test_employee(session, tid(), "Crew Two")
    w3 = await _create_test_employee(session, tid(), "Other Crew")
    sup.staff_grade_description = "Supervisor"
    eng.staff_grade_description = "Landscaping Engineer"
    boss.staff_grade_description = "Superintendent"
    session.add_all([_salary(e.id) for e in (sup, eng, boss, w1, w2, w3)])
    # The supervisor answers for A and B; the engineer is attached to the supervisor; the
    # superintendent has no supervisors and no sites.
    session.add_all(
        [
            WorksiteSupervisor(worksite_id=site_a.id, supervisor_id=sup.id),
            WorksiteSupervisor(worksite_id=site_b.id, supervisor_id=sup.id),
            EmployeeReportingLine(employee_id=w1.id, manager_id=sup.id, relationship="SUPERVISOR"),
            EmployeeReportingLine(employee_id=w2.id, manager_id=sup.id, relationship="SUPERVISOR"),
            EmployeeReportingLine(employee_id=sup.id, manager_id=eng.id, relationship="ENGINEER"),
        ]
    )
    await session.flush()
    # Crew minutes: 300 at A, 100 at B (3:1); another worker's 200 at C (not this crew).
    for emp, ws, minutes in ((w1, site_a, 300), (w2, site_b, 100), (w3, site_c, 200)):
        dev = await _device(session, emp.id)
        await _attended(session, emp.id, dev.id, ws.id, date(2026, 1, 12), minutes, approved=True)
    await session.commit()

    _, token = await _create_test_user(session, None, "ADMIN")
    headers = {"Authorization": f"Bearer {token}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(
            "/api/v1/payroll/runs",
            headers=headers,
            json={"period_start": str(JAN[0]), "period_end": str(JAN[1]), "country": "AE"},
        )
        assert r.status_code == 201, r.text
        run = r.json()
        issues = (await c.get(f"/api/v1/payroll/runs/{run['id']}/issues", headers=headers)).json()
    by_emp = {rec["employee_id"]: rec for rec in run["records"]}

    # Supervisor: A and B, 3:1 by crew minutes, adding up to the final cost exactly.
    for person, staff_type in ((sup, "Supervisor"), (eng, "Landscaping Engineer")):
        rec = by_emp[str(person.id)]
        assert rec["snapshot"]["cost_allocation_basis"] == SUPERVISION
        allocs = {a.worksite_id: a for a in await _allocations(session, run["id"], person.id)}
        assert set(allocs) == {site_a.id, site_b.id}
        assert all(a.kind == "SUPERVISION" and a.staff_type == staff_type for a in allocs.values())
        assert (allocs[site_a.id].worked_minutes, allocs[site_b.id].worked_minutes) == (300, 100)
        final = Decimal(rec["final_total_staff_cost"])
        assert allocs[site_a.id].allocated_amount + allocs[site_b.id].allocated_amount == final
        assert abs(allocs[site_a.id].allocated_amount - final * 3 / 4) <= Decimal("0.01")

    # Workers keep DIRECT allocations, with their staff type.
    [w1_alloc] = await _allocations(session, run["id"], w1.id)
    assert (w1_alloc.kind, w1_alloc.worksite_id) == ("DIRECT", site_a.id)

    # Superintendent with no sites: the pool, each site's share of the run's direct cost.
    rec = by_emp[str(boss.id)]
    assert rec["snapshot"]["cost_allocation_basis"] == SUPERVISION_POOL
    pool = {
        a.worksite_id: a.allocated_amount for a in await _allocations(session, run["id"], boss.id)
    }
    final = Decimal(rec["final_total_staff_cost"])
    assert sum(pool.values(), Decimal("0")) == final
    direct = dict(
        (
            await session.execute(
                select(JobCostAllocation.worksite_id, func.sum(JobCostAllocation.allocated_amount))
                .join(PayrollRecord, JobCostAllocation.payroll_record_id == PayrollRecord.id)
                .where(
                    PayrollRecord.payroll_run_id == run["id"],
                    JobCostAllocation.kind == "DIRECT",
                )
                .group_by(JobCostAllocation.worksite_id)
            )
        ).all()
    )
    total_direct = sum(direct.values(), Decimal("0"))
    for ws in (site_a, site_b, site_c):
        assert abs(pool[ws.id] - final * direct[ws.id] / total_direct) <= Decimal("0.01")

    kinds = {(i["issue_type"], i["employee_id"]) for i in issues["issues"]}
    assert ("COST_BY_POOL", str(boss.id)) in kinds
    assert issues["cost_by_pool_count"] >= 1
    for person in (sup, eng, boss):
        assert ("COST_NOT_ALLOCATED", str(person.id)) not in kinds

    await _cleanup_period(session, *JAN)


@db_required
@pytest.mark.asyncio
async def test_supervision_replaces_matching_budget_only_line_and_counts_once() -> None:
    """One site with a Supervisor budget-only line and an allocated supervisor: the line's actual
    is the real supervision cost, not its plan, and the worksite actual counts it once. A site
    without such a line shows the cost as Supervision, unbudgeted."""
    async with async_session_factory() as session:
        setting = CompanySettingValue(
            setting_key="budget_only_staff_types",
            country="SA",
            value=["Supervisor", "Project Manager"],
            effective_from=date(2026, 4, 1),
        )
        session.add(setting)
        ws, _ = await _worksite(session, start=date(2026, 1, 1))
        ws2, _ = await _worksite(session, start=date(2026, 1, 1))
        field = _item(ws, "A", "8")
        sup_line = _item(ws, "S", "8", sgd="Supervisor")
        pm_line = _item(ws, "P", "8", sgd="Project Manager")
        session.add_all([field, sup_line, pm_line, _item(ws2, "A", "8")])
        worker = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "W", country="SA")
        sup = await _create_test_employee(
            session, f"T_{uuid4().hex[:6]}", "S", role="SUPERVISOR", country="SA"
        )
        run = PayrollRun(
            period_start=MAY[0],
            period_end=MAY[1],
            country="SA",
            status="APPROVED",
            run_no=1,
            calculation_version="v1.0",
        )
        session.add(run)
        await session.flush()
        w_rec = PayrollRecord(payroll_run_id=run.id, employee_id=worker.id)
        s_rec = PayrollRecord(payroll_run_id=run.id, employee_id=sup.id)
        session.add_all([w_rec, s_rec])
        await session.flush()
        session.add_all(
            [
                JobCostAllocation(
                    payroll_record_id=w_rec.id,
                    worksite_id=ws.id,
                    worked_minutes=600,
                    allocated_amount=Decimal("1000.00"),
                ),
                JobCostAllocation(
                    payroll_record_id=s_rec.id,
                    worksite_id=ws.id,
                    worked_minutes=600,
                    allocated_amount=Decimal("600.00"),
                    kind="SUPERVISION",
                    staff_type="supervisor ",  # matched ignoring case and spaces
                ),
                JobCostAllocation(
                    payroll_record_id=s_rec.id,
                    worksite_id=ws2.id,
                    worked_minutes=200,
                    allocated_amount=Decimal("400.00"),
                    kind="SUPERVISION",
                    staff_type="Supervisor",
                ),
            ]
        )
        await session.commit()
        ids = (ws.id, ws2.id, field.id, sup_line.id, pm_line.id, setting.id, run.id)
    ws_id, ws2_id, field_id, sup_id, pm_id, setting_id, run_id = ids

    try:
        async with async_session_factory() as session:
            rows = await BudgetService.planned_vs_actual(
                session,
                is_admin=True,
                worksite_ids=[ws_id, ws2_id],
                date_from=MAY[0],
                date_to=MAY[1],
            )
            report = await fetch_job_costing(
                session,
                ReportFilterParams(
                    date_from=MAY[0], date_to=MAY[1], worksite_id=ws_id, country="SA"
                ),
            )
        row = next(r for r in rows if r.worksite_id == ws_id)
        row2 = next(r for r in rows if r.worksite_id == ws2_id)
        items = {i.job_item_id: i for i in row.items}

        # The Supervisor line: actual = the real 600, not its plan.
        s_line = items[sup_id]
        assert s_line.is_budget_only and s_line.actual_source == "SUPERVISION"
        assert s_line.actual_cost == Decimal("600.00")
        assert s_line.planned_cost is not None and s_line.planned_cost != Decimal("600.00")
        # The PM line has no real cost: actual = planned.
        pm = items[pm_id]
        assert pm.actual_source == "PLANNED" and pm.actual_cost == pm.planned_cost
        assert pm.planned_cost is not None
        # Field line: no source. With no hours in May to split it by, the direct 1000 isn't on the
        # line but stays in the worksite actual (unallocated, as before).
        assert items[field_id].actual_source is None
        assert row.unallocated_actual_cost == Decimal("1000.00")
        # Counted once: direct + real supervision + the PM plan. Not + the Supervisor line's plan.
        assert row.actual_cost == Decimal("1000.00") + Decimal("600.00") + pm.planned_cost
        assert row.supervision_cost == Decimal("600.00")
        assert row.unbudgeted_supervision_cost == Decimal("0.00")
        assert row.months[0].supervision_cost == Decimal("600.00")

        # No Supervisor line at the second site: the 400 is unbudgeted and still in the actual.
        assert row2.supervision_cost == Decimal("400.00")
        assert row2.unbudgeted_supervision_cost == Decimal("400.00")
        assert row2.actual_cost == Decimal("400.00")

        # Job Costing shows the same split.
        [rep] = report
        assert rep["actual_labour_cost"] == row.actual_cost
        assert rep["supervision_cost"] == Decimal("600.00")
        assert rep["unbudgeted_supervision_cost"] == Decimal("0.00")
    finally:
        async with async_session_factory() as session:
            await session.delete(await session.get(CompanySettingValue, setting_id))
            run_obj = await session.get(PayrollRun, run_id)
            if run_obj is not None:
                run_obj.status = "DRAFT"
            await session.commit()
