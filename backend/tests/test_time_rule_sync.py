"""Time-rule changes reach phones on the next incremental sync (owner, 30 Nov 2026).

Create, edit (date range moved) and deactivate each put the affected working DAY_PLANs in the
sync change log, resolved like the snapshot (``fw.modules.sync.day_plans``), the same way
holiday changes do.
"""

from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from fw.core.db import async_session_factory
from fw.modules.org.models import Employee, EmployeeReportingLine
from fw.modules.sync import SyncChange
from tests.test_batch6_features import db_required
from tests.test_holiday_sync import COUNTRY, _client, _latest_plan, _setup, _snapshot_plan

pytestmark = [pytest.mark.asyncio, db_required]


async def _rows(emp_id: UUID, day: date) -> int:
    async with async_session_factory() as session:
        return int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(SyncChange)
                    .where(
                        SyncChange.employee_id == emp_id,
                        SyncChange.entity_type == "DAY_PLAN",
                        SyncChange.entity_id == day.isoformat(),
                    )
                )
            ).scalar_one()
        )


def _start(plan: dict[str, Any] | None) -> str | None:
    assert plan is not None and plan["status"] == "WORKING"
    return plan["planned"]["first_site_start"]


async def test_create_edit_and_deactivate_send_the_affected_day_plans() -> None:
    headers, d1, d2, scheduled, on_leave, free, _ = await _setup()
    d_free, d_off = d1 + timedelta(days=2), d1 + timedelta(days=3)  # no work; weekly off
    before = {d: await _rows(scheduled, d) for d in (d1, d2, d_free, d_off)}
    others = {e: await _rows(e, d1) for e in (on_leave, free)}

    async with _client() as c:
        # Create: the employee's working days in the range get the new start time.
        r = await c.post(
            "/api/v1/time-rules",
            headers=headers,
            json={
                "name": f"Early start {uuid4().hex[:4]}",
                "country": COUNTRY,
                "scope_type": "EMPLOYEE",
                "scope_employee_id": str(scheduled),
                "start_date": str(d1),
                "end_date": str(d_off),
                "first_site_start": "06:45:00",
            },
        )
        assert r.status_code == 201, r.text
        rule = r.json()
        for d in (d1, d2):
            assert await _rows(scheduled, d) == before[d] + 1
            assert _start(await _latest_plan(scheduled, d)) == "06:45"
            assert await _latest_plan(scheduled, d) == await _snapshot_plan(scheduled, d)
        # Days without work carry no times: nothing is sent for them.
        assert await _rows(scheduled, d_free) == before[d_free]
        assert await _rows(scheduled, d_off) == before[d_off]
        # Workers outside the rule's scope get nothing.
        assert {e: await _rows(e, d1) for e in (on_leave, free)} == others

        # Edit: the range moves to d2 only. d1 is re-sent without the rule, d2 with it.
        r = await c.patch(
            f"/api/v1/time-rules/{rule['id']}",
            headers=headers,
            json={"version": rule["version"], "start_date": str(d2), "end_date": str(d2)},
        )
        assert r.status_code == 200, r.text
        assert await _rows(scheduled, d1) == before[d1] + 2
        assert _start(await _latest_plan(scheduled, d1)) != "06:45"
        assert await _latest_plan(scheduled, d1) == await _snapshot_plan(scheduled, d1)
        assert _start(await _latest_plan(scheduled, d2)) == "06:45"

        # Deactivate: d2 is re-sent without the rule.
        r = await c.delete(f"/api/v1/time-rules/{rule['id']}", headers=headers)
        assert r.status_code == 200, r.text
        assert _start(await _latest_plan(scheduled, d2)) != "06:45"
        assert await _latest_plan(scheduled, d2) == await _snapshot_plan(scheduled, d2)


async def test_a_team_rule_reaches_the_team_only() -> None:
    headers, d1, _d2, scheduled, _leave, free, _ = await _setup()
    async with async_session_factory() as session:
        sup = Employee(
            tally_id=f"S{uuid4().hex[:7]}",
            name=f"Sup {uuid4().hex[:4]}",
            role="SUPERVISOR",
            is_active=True,
            country=COUNTRY,
        )
        session.add(sup)
        await session.flush()
        session.add(
            EmployeeReportingLine(
                employee_id=scheduled, manager_id=sup.id, relationship="SUPERVISOR"
            )
        )
        await session.commit()
        sup_id = sup.id
    before_free = await _rows(free, d1)
    async with _client() as c:
        r = await c.post(
            "/api/v1/time-rules",
            headers=headers,
            json={
                "name": f"Team start {uuid4().hex[:4]}",
                "country": COUNTRY,
                "scope_type": "TEAM",
                "scope_employee_id": str(sup_id),
                "start_date": str(d1),
                "end_date": str(d1),
                "first_site_start": "07:10:00",
            },
        )
        assert r.status_code == 201, r.text
    assert _start(await _latest_plan(scheduled, d1)) == "07:10"
    assert await _rows(free, d1) == before_free
