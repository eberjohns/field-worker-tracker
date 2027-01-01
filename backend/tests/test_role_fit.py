"""Role fit: drivers and designations by role (owner, 2 Jan 2027; client feedback 22 Dec 2026).

The client: "Restrict incompatible role and designation combinations by automatically disabling
irrelevant options. For example, when creating an Engineer or Admin profile, the 'Designated
Driver' option should be disabled." Drivers: Workers, Supervisors, Superintendents. Each
designation lists the roles it fits (none listed: every role).
"""

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.imports.service import ImportService
from fw.rules.lookups import SEED_STAFF_TYPES
from fw.rules.role_fit import (
    SEED_DESIGNATION_ROLES,
    can_be_driver,
    clean_roles,
    designation_fits,
    resulting_value,
)
from tests.test_batch6_features import create_user_with_token, db_required, get_admin_user_and_token
from tests.test_default_password import _workbook


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _tally(row: dict) -> str:
    v = row["normalized"]["tally_id"]
    return str(v.get("value") if isinstance(v, dict) else v)


def test_who_can_drive() -> None:
    for role in ("WORKER", "SUPERVISOR", "superintendent"):
        assert can_be_driver(role)
    assert not can_be_driver("ENGINEER")
    assert not can_be_driver(None)


def test_a_designation_fits_its_roles_or_every_role() -> None:
    assert designation_fits("WORKER", ["WORKER", "SUPERVISOR"])
    assert not designation_fits("ENGINEER", ["WORKER"])
    assert designation_fits("ENGINEER", [])
    assert designation_fits("ENGINEER", None)
    assert clean_roles(["engineer", "WORKER", "worker"]) == ["WORKER", "ENGINEER"]
    with pytest.raises(ValueError):
        clean_roles(["ADMIN"])


def test_an_import_cell_changes_only_when_set() -> None:
    assert resulting_value({"action": "KEEP", "value": None}, "A", False) == ("A", False)
    assert resulting_value({"action": "KEEP", "value": None}, None, True) == (None, True)
    assert resulting_value({"action": "SET", "value": "A"}, "A", False) == ("A", False)
    assert resulting_value({"action": "SET", "value": "B"}, "A", False) == ("B", True)


def test_the_seed_roles_cover_seed_designations_and_match_the_migration() -> None:
    assert set(SEED_DESIGNATION_ROLES) == set(SEED_STAFF_TYPES)
    path = Path(__file__).parents[1] / "migrations" / "versions" / "0043_designation_roles.py"
    spec = importlib.util.spec_from_file_location("m0043", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert {k: list(v) for k, v in SEED_DESIGNATION_ROLES.items()} == mod._ROLES


async def _designation(c: AsyncClient, admin: str, roles: list[str]) -> str:
    """A new designation with these roles, through the API."""
    name = f"RF Tech {uuid4().hex[:6].upper()}"
    r = await c.post(
        "/api/v1/lookups/staff_grade_description",
        headers=_h(admin),
        json={"value": name, "confirm_near_match": True},
    )
    assert r.status_code == 201, r.text
    row = r.json()
    r = await c.put(
        f"/api/v1/lookups/staff_grade_description/{row['id']}/roles",
        headers=_h(admin),
        json={"roles": roles, "version": row["version"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["roles"] == roles
    return name


def _body(role: str, **extra: object) -> dict:
    return {
        "tally_id": f"RF{uuid4().hex[:6].upper()}",
        "name": f"Fit {role.title()}",
        "role": role,
        "country": "AE",
        "join_date": "2026-01-01",
        "self_accommodation": True,
        **extra,
    }


@db_required
@pytest.mark.asyncio
async def test_designation_roles_are_set_by_the_admin() -> None:
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
        _, sup = await create_user_with_token(session, "SUPERVISOR")
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        name = await _designation(c, admin, ["WORKER", "SUPERVISOR"])
        rows = (await c.get("/api/v1/lookups/staff_grade_description", headers=_h(admin))).json()
        row = next(r for r in rows if r["value"] == name)
        assert row["roles"] == ["WORKER", "SUPERVISOR"]
        url = f"/api/v1/lookups/staff_grade_description/{row['id']}/roles"
        bad = await c.put(
            url, headers=_h(admin), json={"roles": ["ADMIN"], "version": row["version"]}
        )
        assert bad.status_code == 422 and bad.json()["code"] == "INVALID_ROLE"
        denied = await c.put(url, headers=_h(sup), json={"roles": [], "version": row["version"]})
        assert denied.status_code == 403
        cleared = await c.put(url, headers=_h(admin), json={"roles": [], "version": row["version"]})
        assert cleared.status_code == 200 and cleared.json()["roles"] == []


@db_required
@pytest.mark.asyncio
async def test_the_api_refuses_unfit_drivers_and_designations() -> None:
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        worker_only = await _designation(c, admin, ["WORKER"])
        every_role = await _designation(c, admin, [])

        r = await c.post(
            "/api/v1/employees", headers=_h(admin), json=_body("ENGINEER", is_driver=True)
        )
        assert r.status_code == 422 and r.json()["code"] == "DRIVER_NOT_FOR_ROLE", r.text
        for role in ("SUPERVISOR", "SUPERINTENDENT", "WORKER"):
            r = await c.post(
                "/api/v1/employees", headers=_h(admin), json=_body(role, is_driver=True)
            )
            assert r.status_code == 201, (role, r.text)

        r = await c.post(
            "/api/v1/employees",
            headers=_h(admin),
            json=_body("ENGINEER", staff_grade_description=worker_only),
        )
        assert r.status_code == 422 and r.json()["code"] == "DESIGNATION_NOT_FOR_ROLE", r.text
        r = await c.post(
            "/api/v1/employees",
            headers=_h(admin),
            json=_body("ENGINEER", staff_grade_description=every_role),
        )
        assert r.status_code == 201, r.text
        worker = await c.post(
            "/api/v1/employees",
            headers=_h(admin),
            json=_body("WORKER", staff_grade_description=worker_only),
        )
        assert worker.status_code == 201, worker.text
        w = worker.json()

        # Edit: an engineer's driver flag, or a role the designation doesn't fit, is refused.
        eng = (await c.post("/api/v1/employees", headers=_h(admin), json=_body("ENGINEER"))).json()
        r = await c.patch(
            f"/api/v1/employees/{eng['id']}",
            headers=_h(admin),
            json={"is_driver": True, "version": eng["version"]},
        )
        assert r.status_code == 422 and r.json()["code"] == "DRIVER_NOT_FOR_ROLE", r.text
        r = await c.patch(
            f"/api/v1/employees/{w['id']}",
            headers=_h(admin),
            json={"role": "ENGINEER", "version": w["version"]},
        )
        assert r.status_code == 422 and r.json()["code"] == "DESIGNATION_NOT_FOR_ROLE", r.text
        # Other fields still save.
        r = await c.patch(
            f"/api/v1/employees/{w['id']}",
            headers=_h(admin),
            json={"name": "Fit Worker Renamed", "version": w["version"]},
        )
        assert r.status_code == 200, r.text

        # Profile details: the engineer can't be made a driver, now or from a future date.
        for extra in ({}, {"effective_from": "2099-01-01"}):
            r = await c.patch(
                f"/api/v1/employees/{eng['id']}/profile-details",
                headers=_h(admin),
                json={"is_driver": True, "reason": "test", **extra},
            )
            assert r.status_code == 422 and r.json()["code"] == "DRIVER_NOT_FOR_ROLE", r.text


@db_required
@pytest.mark.asyncio
async def test_the_import_refuses_unfit_drivers_and_designations() -> None:
    async with async_session_factory() as session:
        admin_user, admin = await get_admin_user_and_token(session)
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        worker_only = await _designation(c, admin, ["WORKER"])
    base = {"country": "AE", "join_date": "2026-01-01", "accommodation_code": "SELF"}
    eng_drv, eng_des, wrk_ok, sup_drv = (f"RI{k}{uuid4().hex[:5].upper()}" for k in "ABCD")
    content = _workbook(
        {
            "Employees": [
                {
                    **base,
                    "tally_id": eng_drv,
                    "name": "Eng Driver",
                    "role": "ENGINEER",
                    "is_driver": "Y",
                },
                {
                    **base,
                    "tally_id": eng_des,
                    "name": "Eng Worker Designation",
                    "role": "ENGINEER",
                    "staff_grade_description": worker_only,
                },
                {
                    **base,
                    "tally_id": wrk_ok,
                    "name": "Worker Fits",
                    "role": "WORKER",
                    "staff_grade_description": worker_only,
                    "is_driver": "Y",
                },
                {
                    **base,
                    "tally_id": sup_drv,
                    "name": "Sup Driver",
                    "role": "SUPERVISOR",
                    "is_driver": "Y",
                },
            ]
        }
    )
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session, content, "fit.xlsx", admin_user.id, selected_sheets=["Employees"]
        )
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        res = await c.get(f"/api/v1/imports/{prev.batch_id}/preview", headers=_h(admin))
        rows = {_tally(r): r for r in res.json()["rows"] if r["sheet"] == "Employees"}
    assert "DRIVER_NOT_FOR_ROLE" in rows[eng_drv]["codes"]
    assert rows[eng_drv]["status"] == "ERROR"
    assert "DESIGNATION_NOT_FOR_ROLE" in rows[eng_des]["codes"]
    for t in (wrk_ok, sup_drv):
        assert not {"DRIVER_NOT_FOR_ROLE", "DESIGNATION_NOT_FOR_ROLE"} & set(rows[t]["codes"]), t
