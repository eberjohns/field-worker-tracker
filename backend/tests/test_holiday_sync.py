"""O6 (owner, 30 Nov 2026): holiday add, edit and remove reach phones on the next incremental sync.

Each change re-sends the DAY_PLAN of the changed dates, resolved like the snapshot. Removing a
holiday gives the day back as a normal day; it never marks anyone off.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from fw.core.db import async_session_factory
from fw.core.events import ScheduledWorkChanged, event_bus
from fw.main import create_app
from fw.modules.org.models import Employee
from fw.modules.scheduling import LeaveRequest, ScheduledWork
from fw.modules.settings.models import PublicHoliday
from fw.modules.sync import SyncChange, SyncService
from tests.test_batch6_features import db_required, get_admin_user_and_token
from tests.test_dec57_scope import _site

pytestmark = [pytest.mark.asyncio, db_required]

COUNTRY = "SA"  # fewer workers in the test database than AE, so fewer fan-out rows


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t")


async def _latest_plan(emp_id: UUID, day: date) -> dict[str, Any] | None:
    async with async_session_factory() as session:
        row = (
            await session.execute(
                select(SyncChange.payload)
                .where(
                    SyncChange.employee_id == emp_id,
                    SyncChange.entity_type == "DAY_PLAN",
                    SyncChange.entity_id == day.isoformat(),
                )
                .order_by(SyncChange.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    return row


async def _plan_count(emp_id: UUID) -> int:
    async with async_session_factory() as session:
        return int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(SyncChange)
                    .where(SyncChange.employee_id == emp_id, SyncChange.entity_type == "DAY_PLAN")
                )
            ).scalar_one()
        )


async def _snapshot_plan(emp_id: UUID, day: date) -> dict[str, Any]:
    async with async_session_factory() as session:
        snap = await SyncService.build_snapshot(session, emp_id)
    (plan,) = [
        e.payload
        for e in snap.entities
        if e.entity_type == "DAY_PLAN" and e.entity_id == day.isoformat()
    ]
    assert plan is not None
    return plan


async def _setup():
    today = datetime.now(UTC).date()
    d1 = today + timedelta(days=10 + int(uuid4().hex[:4], 16) % 15)
    d2 = d1 + timedelta(days=1)
    off_day = (d1 + timedelta(days=3)).strftime("%A").upper()  # neither d1 nor d2
    async with async_session_factory() as session:
        admin, token = await get_admin_user_and_token(session)
        # Scratch test database: make sure the two dates start without a holiday.
        await session.execute(
            delete(PublicHoliday).where(
                PublicHoliday.country == COUNTRY, PublicHoliday.holiday_date.in_([d1, d2])
            )
        )

        def worker(label: str) -> Employee:
            return Employee(
                tally_id=f"H{uuid4().hex[:7]}",
                name=f"{label} {uuid4().hex[:4]}",
                role="WORKER",
                is_active=True,
                country=COUNTRY,
                weekly_off_day=off_day,
            )

        scheduled, on_leave, free = worker("Planned"), worker("On leave"), worker("Free")
        session.add_all([scheduled, on_leave, free])
        ws, item = await _site(session, f"Holiday sync {uuid4().hex[:6]}")
        await session.flush()
        rows = {
            d: ScheduledWork(
                employee_id=scheduled.id,
                job_item_id=item.id,
                worksite_id=ws.id,
                work_date=d,
                assigned_hours=8,
                sequence=1,
                status="ACTIVE",
                source="DIRECT",
            )
            for d in (d1, d2)
        }
        session.add_all(rows.values())
        session.add(
            LeaveRequest(
                employee_id=on_leave.id,
                leave_type="ANNUAL",
                from_date=d1,
                to_date=d2,
                status="APPROVED",
                reason="test",
                recorded_by_user_id=admin.id,
            )
        )
        await session.commit()
        return (
            {"Authorization": f"Bearer {token}"},
            d1,
            d2,
            scheduled.id,
            on_leave.id,
            free.id,
            rows[d1].id,
        )


async def test_add_move_by_a_day_and_remove_reach_the_change_log() -> None:
    headers, d1, d2, scheduled, on_leave, free, _ = await _setup()

    async with _client() as c:
        # Add (contract 1.3.0): the scheduled worker keeps a working day with the holiday flag
        # and name; a worker with no work gets SKIPPED / PUBLIC_HOLIDAY; leave still wins.
        r = await c.post(
            "/api/v1/public-holidays",
            headers=headers,
            json={"holiday_date": str(d1), "name": "Eid", "country": COUNTRY, "is_tentative": True},
        )
        assert r.status_code == 201, r.text
        ids = [h["id"] for h in r.json()]
        plan = await _latest_plan(scheduled, d1)
        assert plan is not None
        assert plan["status"] == "WORKING" and plan["alarm_time"] and plan["planned"]
        assert (plan["is_public_holiday"], plan["holiday_name"]) == (True, "Eid")
        plan = await _latest_plan(free, d1)
        assert plan is not None
        assert (plan["status"], plan["marker"]) == ("SKIPPED", "PUBLIC_HOLIDAY")
        assert (plan["is_public_holiday"], plan["holiday_name"]) == (True, "Eid")
        leave_plan = await _latest_plan(on_leave, d1)
        assert leave_plan is not None and leave_plan["status"] == "LEAVE"
        assert leave_plan["is_public_holiday"] is True
        for emp in (scheduled, free, on_leave):
            assert await _latest_plan(emp, d1) == await _snapshot_plan(emp, d1)

        # Rename: the name is in the day plan, so it is re-sent.
        before = await _plan_count(scheduled)
        r = await c.put(
            "/api/v1/public-holidays/group",
            headers=headers,
            json={
                "ids": ids,
                "from_date": str(d1),
                "to_date": str(d1),
                "name": "Eid Al Fitr",
                "is_tentative": True,
            },
        )
        assert r.status_code == 200, r.text
        assert await _plan_count(scheduled) == before + 1
        assert (await _latest_plan(scheduled, d1) or {}).get("holiday_name") == "Eid Al Fitr"

        # The moon-sighting flag alone is not in the day plan: nothing is sent.
        before = await _plan_count(scheduled)
        r = await c.put(
            "/api/v1/public-holidays/group",
            headers=headers,
            json={
                "ids": ids,
                "from_date": str(d1),
                "to_date": str(d1),
                "name": "Eid Al Fitr",
                "is_tentative": False,
            },
        )
        assert r.status_code == 200, r.text
        assert await _plan_count(scheduled) == before

        # Moon sighting moves it by one day: d1 is a normal day again, d2 is the holiday.
        r = await c.put(
            "/api/v1/public-holidays/group",
            headers=headers,
            json={
                "ids": ids,
                "from_date": str(d2),
                "to_date": str(d2),
                "name": "Eid Al Fitr",
                "is_tentative": False,
            },
        )
        assert r.status_code == 200, r.text
        ids = [h["id"] for h in r.json()]
        p1, p2 = await _latest_plan(scheduled, d1), await _latest_plan(scheduled, d2)
        assert p1 is not None and p2 is not None
        assert p1["status"] == "WORKING" and p1["is_public_holiday"] is False
        assert p2["status"] == "WORKING" and p2["is_public_holiday"] is True
        assert (await _latest_plan(free, d1) or {}).get("status") == "FREE"
        assert (await _latest_plan(free, d2) or {}).get("status") == "SKIPPED"
        for emp in (scheduled, free, on_leave):
            for d in (d1, d2):
                assert await _latest_plan(emp, d) == await _snapshot_plan(emp, d)

        # Remove: the day comes back as a working day; nobody is marked off.
        r = await c.delete(
            "/api/v1/public-holidays", headers=headers, params=[("ids", i) for i in ids]
        )
        assert r.status_code == 204, r.text
        p2 = await _latest_plan(scheduled, d2)
        assert p2 is not None and p2["status"] == "WORKING" and p2["is_public_holiday"] is False
        p2_free = await _latest_plan(free, d2)
        assert p2_free is not None and p2_free["status"] == "FREE"
        assert (await _latest_plan(on_leave, d2) or {}).get("status") == "LEAVE"
        for emp in (scheduled, free, on_leave):
            assert await _latest_plan(emp, d2) == await _snapshot_plan(emp, d2)


async def test_a_schedule_change_on_a_holiday_keeps_the_holiday() -> None:
    """The roster job's change on a holiday keeps the holiday flag on the working day."""
    headers, d1, _d2, scheduled, _leave, _free, sw_id = await _setup()
    async with _client() as c:
        r = await c.post(
            "/api/v1/public-holidays",
            headers=headers,
            json={"holiday_date": str(d1), "name": "National Day", "country": COUNTRY},
        )
        assert r.status_code == 201, r.text
    async with async_session_factory() as session:
        await event_bus.publish(
            ScheduledWorkChanged(employee_ids=[scheduled], scheduled_work_ids=[sw_id]),
            session=session,
        )
        await session.commit()
    plan = await _latest_plan(scheduled, d1)
    assert plan is not None and plan["status"] == "WORKING"
    assert (plan["is_public_holiday"], plan["holiday_name"]) == (True, "National Day")
    assert plan == await _snapshot_plan(scheduled, d1)


async def test_single_day_delete_restores_the_day() -> None:
    headers, d1, _d2, scheduled, _leave, _free, _ = await _setup()
    async with _client() as c:
        r = await c.post(
            "/api/v1/public-holidays",
            headers=headers,
            json={"holiday_date": str(d1), "name": "One day", "country": COUNTRY},
        )
        (hid,) = [h["id"] for h in r.json()]
        assert (
            await c.delete(f"/api/v1/public-holidays/{hid}", headers=headers)
        ).status_code == 204
    plan = await _latest_plan(scheduled, d1)
    assert plan is not None and plan["status"] == "WORKING"


async def test_time_rules_and_crew_break_reach_the_phone() -> None:
    """The day plan uses attendance's resolution: a summer midday-break rule for the team, and a
    crew break in the salary row that wins over it (DEC-03, DEC-41), on a full sync and through
    the change log."""
    from datetime import time

    from fw.core.events import HolidayChanged
    from fw.modules.org.models import EmployeeReportingLine
    from fw.modules.payroll.models import EmployeeSalary
    from fw.modules.settings.models import TimeRule

    _headers, d1, _d2, scheduled, _leave, _free, _sw = await _setup()
    async with async_session_factory() as session:
        sup = Employee(
            tally_id=f"S{uuid4().hex[:7]}",
            name=f"Sup {uuid4().hex[:4]}",
            role="SUPERVISOR",
            is_active=True,
            country=COUNTRY,
        )
        crew = await session.get(Employee, scheduled)
        assert crew is not None
        crewed = Employee(
            tally_id=f"H{uuid4().hex[:7]}",
            name=f"Crew {uuid4().hex[:4]}",
            role="WORKER",
            is_active=True,
            country=COUNTRY,
            weekly_off_day=crew.weekly_off_day,
        )
        session.add_all([sup, crewed])
        await session.flush()
        item_row = (
            await session.execute(select(ScheduledWork).where(ScheduledWork.id == _sw))
        ).scalar_one()
        session.add(
            ScheduledWork(
                employee_id=crewed.id,
                job_item_id=item_row.job_item_id,
                worksite_id=item_row.worksite_id,
                work_date=d1,
                assigned_hours=8,
                sequence=1,
                status="ACTIVE",
                source="DIRECT",
            )
        )
        for emp_id in (scheduled, crewed.id):
            session.add(
                EmployeeReportingLine(
                    employee_id=emp_id, manager_id=sup.id, relationship="SUPERVISOR"
                )
            )
        # Summer midday break for the supervisor's team: 06:00-18:00 with a 3-hour break.
        session.add(
            TimeRule(
                name=f"Summer {uuid4().hex[:4]}",
                country=COUNTRY,
                scope_type="TEAM",
                scope_employee_id=sup.id,
                applies_to="ALL",
                start_date=d1 - timedelta(days=3),
                end_date=d1 + timedelta(days=3),
                first_site_start=time(6, 0),
                break_minutes=180,
                last_site_end=time(18, 0),
                is_active=True,
            )
        )
        # The crew break in the second worker's salary row wins over the rule's break.
        session.add(
            EmployeeSalary(
                employee_id=crewed.id,
                effective_from=d1 - timedelta(days=30),
                standard_hours=8,
                basic_salary=1000,
                break_minutes=45,
            )
        )
        await session.commit()
        crewed_id = crewed.id

    expected = {scheduled: 180, crewed_id: 45}
    for emp_id, brk in expected.items():
        snap = await _snapshot_plan(emp_id, d1)
        assert snap["status"] == "WORKING"
        assert snap["planned"]["break_minutes"] == brk
        assert (snap["planned"]["first_site_start"], snap["planned"]["last_site_end"]) == (
            "06:00",
            "18:00",
        )

    # Through the change log: any change to the date re-sends the same day plan.
    async with async_session_factory() as session:
        await event_bus.publish(HolidayChanged(country=COUNTRY, dates=[d1]), session=session)
        await session.commit()
    for emp_id, brk in expected.items():
        plan = await _latest_plan(emp_id, d1)
        assert plan is not None and plan["planned"]["break_minutes"] == brk
        assert plan == await _snapshot_plan(emp_id, d1)
