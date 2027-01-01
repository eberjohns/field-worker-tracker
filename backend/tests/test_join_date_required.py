"""The join date is required and never guessed (owner, 22 Dec 2026).

New employees need one (form, API and import); an existing one's can be changed but not cleared.
Employees without one are listed in payroll drafts (test_payroll_joiners_leavers.py).
"""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.imports.service import ImportService
from fw.modules.org.models import Employee
from tests.test_batch6_features import db_required, get_admin_user_and_token
from tests.test_default_password import _workbook

pytestmark = [db_required, pytest.mark.asyncio]


def _tally(row: dict) -> str:
    v = row["normalized"]["tally_id"]
    return str(v.get("value") if isinstance(v, dict) else v)


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_the_api_needs_a_join_date_and_wont_clear_it() -> None:
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
    body = {
        "tally_id": f"JD{uuid4().hex[:6].upper()}",
        "name": "Join Date Worker",
        "role": "WORKER",
        "country": "AE",
        "self_accommodation": True,
    }
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        missing = await c.post("/api/v1/employees", headers=_h(admin), json=body)
        assert missing.status_code == 422, missing.text
        assert "join_date" in missing.text

        made = await c.post(
            "/api/v1/employees", headers=_h(admin), json={**body, "join_date": "2026-03-01"}
        )
        assert made.status_code == 201, made.text
        emp = made.json()
        emp = emp.get("employee", emp)
        assert emp["join_date"] == "2026-03-01"

        cleared = await c.patch(
            f"/api/v1/employees/{emp['id']}",
            headers=_h(admin),
            json={"join_date": None, "version": emp["version"]},
        )
        assert cleared.status_code == 422, cleared.text
        assert cleared.json()["code"] == "JOIN_DATE_REQUIRED"

        moved = await c.patch(
            f"/api/v1/employees/{emp['id']}",
            headers=_h(admin),
            json={"join_date": "2026-02-15", "version": emp["version"]},
        )
        assert moved.status_code == 200, moved.text
        assert moved.json()["join_date"] == "2026-02-15"


async def test_the_import_needs_a_join_date_for_a_new_employee_only() -> None:
    async with async_session_factory() as session:
        admin_user, _ = await get_admin_user_and_token(session)
        known = Employee(
            tally_id=f"JK{uuid4().hex[:6].upper()}",
            name="Known Worker",
            role="WORKER",
            country="AE",
            is_active=True,
            staff_grade_description="Gardener Helper",
        )
        session.add(known)
        await session.commit()
        known_tally = known.tally_id
    base = {
        "role": "WORKER",
        "country": "AE",
        "staff_grade_description": "Gardener Helper",
        "accommodation_code": "SELF",
    }
    new_tally = f"JN{uuid4().hex[:6].upper()}"
    dated_tally = f"JY{uuid4().hex[:6].upper()}"
    content = _workbook(
        {
            "Employees": [
                {**base, "tally_id": new_tally, "name": "New No Date"},
                {
                    **base,
                    "tally_id": dated_tally,
                    "name": "New With Date",
                    "join_date": "2026-04-01",
                },
                {**base, "tally_id": known_tally, "name": "Known Worker"},  # blank keeps theirs
            ]
        }
    )
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session, content, "people.xlsx", admin_user.id, selected_sheets=["Employees"]
        )
        await session.commit()
    assert prev.can_commit is False
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        async with async_session_factory() as session:
            _, admin = await get_admin_user_and_token(session)
        res = await c.get(f"/api/v1/imports/{prev.batch_id}/preview", headers=_h(admin))
        assert res.status_code == 200, res.text
        by_tally = {_tally(r): r for r in res.json()["rows"] if r["sheet"] == "Employees"}
    assert by_tally[new_tally]["status"] == "ERROR"
    assert "JOIN_DATE_REQUIRED" in by_tally[new_tally]["codes"]
    assert "JOIN_DATE_REQUIRED" not in by_tally[dated_tally]["codes"]
    assert "JOIN_DATE_REQUIRED" not in by_tally[known_tally]["codes"]
