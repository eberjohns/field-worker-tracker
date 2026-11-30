"""Future-dated profile changes: grade code, staff type and driver, applied by the daily job.

PATCH /employees/{id}/profile-details with a future effective_from stores PENDING rows and
leaves the employee unchanged. OrgService.apply_due_profile_changes (the daily job) applies them
on the date through the same path as an immediate change, writes the attribute history with
that date and audits it; a value no longer valid then is marked FAILED. Admin can list and
cancel pending changes; other roles get 403.
"""

from datetime import timedelta
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from fw.core.clock import site_today
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.audit.models import AuditLog
from fw.modules.org import OrgService
from fw.modules.org.models import Employee, EmployeeAttributeHistory, PendingProfileChange
from tests.test_batch6_features import (
    create_user_with_token,
    db_required,
    get_admin_user_and_token,
)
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
