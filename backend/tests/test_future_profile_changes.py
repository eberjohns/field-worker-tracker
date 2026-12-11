"""Future-dated profile changes: grade code, staff type and driver, applied by the daily job.

PATCH /employees/{id}/profile-details with a future effective_from stores PENDING rows and
leaves the employee unchanged. OrgService.apply_due_profile_changes (the daily job) applies them
on the date through the same path as an immediate change, writes the attribute history with
that date and audits it; a value no longer valid then is marked FAILED. Admin can list and
cancel pending changes; other roles get 403.
"""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from fw.core.clock import FrozenClock, SystemClock, set_system_clock, site_today
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.attendance import AttendanceService
from fw.modules.audit.models import AuditLog
from fw.modules.org import OrgService
from fw.modules.org.models import Employee, EmployeeAttributeHistory, PendingProfileChange
from fw.modules.scheduling.materialise import RosterMaterialiser
from fw.worker import WorkerScheduler
from tests.test_batch6_features import (
    create_user_with_token,
    db_required,
    get_admin_user_and_token,
)
from tests.test_day_close_absent import _calcs as _dc_calcs
from tests.test_day_close_absent import _employee as _dc_employee
from tests.test_day_close_absent import _item as _dc_item
from tests.test_day_close_absent import _not_on
from tests.test_day_close_absent import _plan as _dc_plan
from tests.test_dec57_scope import _person

pytestmark = [pytest.mark.asyncio, db_required]


async def _admin_headers() -> dict[str, str]:
    async with async_session_factory() as session:
        _, token = await get_admin_user_and_token(session)
    return {"Authorization": f"Bearer {token}"}


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t")


async def _worker() -> UUID:
    async with async_session_factory() as session:
        emp, _ = await _person(session, "WORKER", "Future")
        emp.grade_code = "G2A"
        emp.is_driver = False
        await session.commit()
        return emp.id


async def _pending(emp_id: UUID, status: str | None = None) -> list[PendingProfileChange]:
    async with async_session_factory() as session:
        stmt = select(PendingProfileChange).where(PendingProfileChange.employee_id == emp_id)
        if status:
            stmt = stmt.where(PendingProfileChange.status == status)
        return list((await session.execute(stmt)).scalars().all())


async def _audit_actions(emp_id: UUID) -> list[str]:
    async with async_session_factory() as session:
        rows = await session.execute(
            select(AuditLog.action).where(
                AuditLog.entity_type == "employee", AuditLog.entity_id == str(emp_id)
            )
        )
        return [a for (a,) in rows.all()]


async def test_future_change_is_pending_then_applied_on_the_date() -> None:
    headers = await _admin_headers()
    emp_id = await _worker()
    eff = site_today("AE") + timedelta(days=5)

    async with _client() as c:
        r = await c.patch(
            f"/api/v1/employees/{emp_id}/profile-details",
            headers=headers,
            json={
                "grade_code": "G3B",
                "is_driver": True,
                "effective_from": str(eff),
                "reason": "Promotion next week",
            },
        )
        assert r.status_code == 200, r.text
        # Unchanged until the date.
        assert r.json()["grade_code"] == "G2A" and r.json()["is_driver"] is False

        listed = await c.get(f"/api/v1/employees/{emp_id}/pending-profile-changes", headers=headers)
        assert listed.status_code == 200
        assert {(x["attribute_name"], x["new_value"]) for x in listed.json()} == {
            ("GRADE_CODE", "G3B"),
            ("IS_DRIVER", "true"),
        }
        assert all(x["effective_from"] == str(eff) for x in listed.json())
    assert "SCHEDULE_PROFILE_CHANGE" in await _audit_actions(emp_id)

    # The day before: nothing happens.
    async with async_session_factory() as session:
        await OrgService.apply_due_profile_changes(session, today=eff - timedelta(days=1))
        await session.commit()
    assert len(await _pending(emp_id, "PENDING")) == 2

    # On the date: applied, with history dated on the effective date.
    async with async_session_factory() as session:
        result = await OrgService.apply_due_profile_changes(session, today=eff)
        await session.commit()
    assert result["applied"] >= 2
    async with async_session_factory() as session:
        emp = await session.get(Employee, emp_id)
        assert emp is not None and emp.grade_code == "G3B" and emp.is_driver is True
        hist = (
            (
                await session.execute(
                    select(EmployeeAttributeHistory).where(
                        EmployeeAttributeHistory.employee_id == emp_id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert {(h.attribute_name, h.old_value, h.new_value, h.effective_from) for h in hist} == {
            ("GRADE_CODE", "G2A", "G3B", eff),
            ("IS_DRIVER", "False", "True", eff),
        }
        assert all(h.actor_role == "ADMIN" for h in hist)
    assert {p.status for p in await _pending(emp_id)} == {"APPLIED"}
    assert "APPLY_PROFILE_CHANGE" in await _audit_actions(emp_id)

    # Running again does nothing more.
    async with async_session_factory() as session:
        await OrgService.apply_due_profile_changes(session, today=eff)
        await session.commit()
    assert len(await _pending(emp_id, "APPLIED")) == 2


async def test_same_date_replaces_and_admin_can_cancel() -> None:
    headers = await _admin_headers()
    emp_id = await _worker()
    eff = site_today("AE") + timedelta(days=10)

    async with _client() as c:

        async def patch(body: dict) -> int:
            r = await c.patch(
                f"/api/v1/employees/{emp_id}/profile-details",
                headers=headers,
                json={"reason": "test", "effective_from": str(eff), **body},
            )
            assert r.status_code == 200, r.text
            return r.status_code

        await patch({"grade_code": "G3B"})
        await patch({"grade_code": "G4A"})
        pending = await _pending(emp_id, "PENDING")
        assert [(p.attribute_name, p.new_value) for p in pending] == [("GRADE_CODE", "G4A")]
        assert len(await _pending(emp_id, "CANCELLED")) == 1

        change_id = pending[0].id
        r = await c.delete(
            f"/api/v1/employees/{emp_id}/pending-profile-changes/{change_id}", headers=headers
        )
        assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
        r = await c.delete(
            f"/api/v1/employees/{emp_id}/pending-profile-changes/{change_id}", headers=headers
        )
        assert r.status_code == 409

        all_rows = await c.get(
            f"/api/v1/employees/{emp_id}/pending-profile-changes?include_resolved=true",
            headers=headers,
        )
        assert len(all_rows.json()) == 2
    assert "CANCEL_PROFILE_CHANGE" in await _audit_actions(emp_id)

    # A cancelled change is never applied.
    async with async_session_factory() as session:
        await OrgService.apply_due_profile_changes(session, today=eff)
        await session.commit()
    async with async_session_factory() as session:
        emp = await session.get(Employee, emp_id)
        assert emp is not None and emp.grade_code == "G2A"


async def test_future_change_is_validated_now() -> None:
    headers = await _admin_headers()
    emp_id = await _worker()
    async with async_session_factory() as session:
        sup, _ = await _person(session, "SUPERVISOR", "FutureSup")
        await session.commit()
        sup_id = sup.id
    eff = str(site_today("AE") + timedelta(days=3))

    async with _client() as c:
        r = await c.patch(
            f"/api/v1/employees/{emp_id}/profile-details",
            headers=headers,
            json={"grade_code": "G2B26", "effective_from": eff, "reason": "t"},
        )
        assert r.status_code == 422 and r.json()["code"] == "INVALID_GRADE_CODE"
        r = await c.patch(
            f"/api/v1/employees/{sup_id}/profile-details",
            headers=headers,
            json={
                "staff_grade_description": "Gardener Expert",
                "effective_from": eff,
                "reason": "t",
            },
        )
        assert r.status_code == 422 and r.json()["code"] == "STAFF_GRADE_DESCRIPTION_LOCKED"
    assert await _pending(emp_id) == [] and await _pending(sup_id) == []


async def test_change_no_longer_valid_on_the_date_fails() -> None:
    headers = await _admin_headers()
    emp_id = await _worker()
    eff = site_today("AE") + timedelta(days=4)
    async with _client() as c:
        r = await c.patch(
            f"/api/v1/employees/{emp_id}/profile-details",
            headers=headers,
            json={
                "staff_grade_description": "Gardener Expert",
                "effective_from": str(eff),
                "reason": "t",
            },
        )
        assert r.status_code == 200, r.text
    # Before the date the worker becomes a Supervisor, whose staff type is locked.
    async with async_session_factory() as session:
        emp = await session.get(Employee, emp_id)
        assert emp is not None
        before = emp.staff_grade_description
        emp.role = "SUPERVISOR"
        await session.commit()

    async with async_session_factory() as session:
        result = await OrgService.apply_due_profile_changes(session, today=eff)
        await session.commit()
    assert result["failed"] >= 1
    (row,) = await _pending(emp_id)
    assert row.status == "FAILED" and row.failure_reason
    assert "cannot be changed" in row.failure_reason
    async with async_session_factory() as session:
        emp = await session.get(Employee, emp_id)
        assert emp is not None and emp.staff_grade_description == before
    assert "FAIL_PROFILE_CHANGE" in await _audit_actions(emp_id)


@pytest.mark.parametrize("role", ["ENGINEER", "SUPERVISOR"])
async def test_pending_changes_are_admin_only(role: str) -> None:
    emp_id = await _worker()
    async with async_session_factory() as session:
        _, token = await create_user_with_token(session, role)
    headers = {"Authorization": f"Bearer {token}"}
    async with _client() as c:
        r = await c.get(f"/api/v1/employees/{emp_id}/pending-profile-changes", headers=headers)
        assert r.status_code == 403
        r = await c.delete(
            f"/api/v1/employees/{emp_id}/pending-profile-changes/{emp_id}", headers=headers
        )
        assert r.status_code == 403


# --- Order on the day a change takes effect (owner follow-up on #51) --------------------------


async def _due_today(emp_id: UUID, values: dict[str, str]) -> date:
    """PENDING rows effective today (as if asked for earlier with a future date)."""
    today = site_today("AE")
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        for attribute, value in values.items():
            session.add(
                PendingProfileChange(
                    employee_id=emp_id,
                    attribute_name=attribute,
                    new_value=value,
                    effective_from=today,
                    status="PENDING",
                    reason="Effective today",
                    requested_by_user_id=admin.id,
                    actor_role="ADMIN",
                )
            )
        await session.commit()
    return today


async def test_change_due_today_is_in_force_for_todays_calculation(db_session) -> None:
    """The worker hasn't ticked yet: today's calculation still sees the new grade and driver."""
    today = site_today("AE")
    item = await _dc_item(db_session)
    emp = await _dc_employee(db_session, _not_on(today))
    emp.grade_code = "G2A"
    emp.is_driver = False
    await db_session.commit()
    await _dc_plan(db_session, emp, item, today)
    await _due_today(emp.id, {"GRADE_CODE": "G3B", "IS_DRIVER": "true"})

    record = await AttendanceService.recalculate_day(db_session, emp.id, today)
    await db_session.commit()

    refreshed = (
        await db_session.execute(
            select(Employee).where(Employee.id == emp.id).execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert refreshed.grade_code == "G3B" and refreshed.is_driver is True
    assert record is not None
    (calc,) = await _dc_calcs(db_session, record)
    assert calc.inputs_snapshot["is_driver"] is True
    assert {p.status for p in await _pending(emp.id)} == {"APPLIED"}


async def test_roster_materialisation_applies_due_changes_first() -> None:
    emp_id = await _worker()
    await _due_today(emp_id, {"GRADE_CODE": "G3B"})
    async with async_session_factory() as session:
        await RosterMaterialiser.run(session, employee_ids=[emp_id])
        await session.commit()
    async with async_session_factory() as session:
        emp = await session.get(Employee, emp_id)
        assert emp is not None and emp.grade_code == "G3B"
    assert {p.status for p in await _pending(emp_id)} == {"APPLIED"}


async def test_worker_applies_changes_first_at_each_site_midnight(monkeypatch) -> None:
    calls: list[str] = []
    worker = WorkerScheduler()
    for name in (
        "run_profile_changes",
        "run_watchdogs",
        "run_day_close",
        "run_pending_visits",
        "run_roster_materialise",
        "run_document_expiry",
        "run_retention_purge",
        "run_yearly_archive",
    ):

        async def record(*_args, _name=name, **_kwargs):
            calls.append(_name)
            return {}

        monkeypatch.setattr(worker, name, record)

    # The scheduler's state is shared (scheduled_job_runs): start empty, and leave it empty.
    from sqlalchemy import delete

    from fw.modules.tasks import ScheduledJobRun

    async def clear_runs() -> None:
        async with async_session_factory() as session:
            await session.execute(delete(ScheduledJobRun))
            await session.commit()

    await clear_runs()
    clock = FrozenClock(datetime(2026, 12, 1, 20, 30, tzinfo=UTC))  # 00:30 Dubai, 23:30 Riyadh
    set_system_clock(clock)
    try:
        await worker.tick("AE")
        assert calls[0] == "run_profile_changes"
        assert calls.index("run_profile_changes") < min(
            calls.index("run_day_close"), calls.index("run_roster_materialise")
        )

        calls.clear()
        clock.set(datetime(2026, 12, 1, 20, 50, tzinfo=UTC))  # same day in both countries
        await worker.tick("AE")
        assert "run_profile_changes" not in calls

        calls.clear()
        clock.set(datetime(2026, 12, 1, 21, 1, tzinfo=UTC))  # 00:01 Riyadh: SA's new day
        await worker.tick("AE")
        # One server for every country (DEC-74): SA's own jobs run at SA's midnight (they used
        # to run only for the deployment country, audit L3). Pending visits run now; day close
        # waits day_close_delay_minutes (120) after that midnight (owner, 11 Dec 2026).
        assert "run_profile_changes" in calls and "run_pending_visits" in calls
        assert "run_day_close" not in calls

        calls.clear()
        clock.set(datetime(2026, 12, 1, 23, 1, tzinfo=UTC))  # 02:01 Riyadh: the wait is over
        await worker.tick("AE")
        assert "run_day_close" in calls and "run_profile_changes" not in calls

        calls.clear()
        await worker.run_all_once()
        assert calls[0] == "run_profile_changes"
    finally:
        set_system_clock(SystemClock())
        await clear_runs()
