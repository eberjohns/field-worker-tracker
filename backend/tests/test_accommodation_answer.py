"""A new Worker needs an accommodation answer; other roles don't (owner, 2 Jan 2027).

Client feedback, 22 Dec 2026: "Make accommodation selection optional for Engineers and other roles
that do not require location tracking, unless administratively necessary." A new WORKER gets a
company accommodation or Self accommodation, never a silent blank; Supervisors, Superintendents
and Engineers may be left without one. An import row says Self with SELF.
"""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.imports.service import ImportService
from fw.modules.org.models import Accommodation, Employee
from fw.rules.accommodation import accommodation_answer_required
from tests.test_batch6_features import db_required, get_admin_user_and_token
from tests.test_default_password import _workbook


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _tally(row: dict) -> str:
    v = row["normalized"]["tally_id"]
    return str(v.get("value") if isinstance(v, dict) else v)


def test_only_workers_need_the_answer() -> None:
    assert accommodation_answer_required("WORKER")
    assert accommodation_answer_required(" worker ")
    for role in ("SUPERVISOR", "SUPERINTENDENT", "ENGINEER", None):
        assert not accommodation_answer_required(role)


@db_required
@pytest.mark.asyncio
async def test_the_api_asks_a_new_worker_for_a_camp_or_self() -> None:
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
        camp = Accommodation(accommodation_code=f"AA-{uuid4().hex[:6].upper()}", name="Answer Camp")
        session.add(camp)
        await session.commit()
        camp_id = str(camp.id)

    def body(role: str, **extra: object) -> dict:
        return {
            "tally_id": f"AQ{uuid4().hex[:6].upper()}",
            "name": f"Answer {role.title()}",
            "role": role,
            "country": "AE",
            "join_date": "2026-01-01",
            **extra,
        }

    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        blank = await c.post("/api/v1/employees", headers=_h(admin), json=body("WORKER"))
        assert blank.status_code == 422, blank.text
        assert blank.json()["code"] == "ACCOMMODATION_CHOICE_REQUIRED"

        both = await c.post(
            "/api/v1/employees",
            headers=_h(admin),
            json=body("WORKER", accommodation_id=camp_id, self_accommodation=True),
        )
        assert both.status_code == 422, both.text

        self_ = await c.post(
            "/api/v1/employees", headers=_h(admin), json=body("WORKER", self_accommodation=True)
        )
        assert self_.status_code == 201, self_.text
        assert self_.json()["accommodation_id"] is None

        housed = await c.post(
            "/api/v1/employees", headers=_h(admin), json=body("WORKER", accommodation_id=camp_id)
        )
        assert housed.status_code == 201, housed.text
        assert housed.json()["accommodation_id"] == camp_id

        for role in ("ENGINEER", "SUPERINTENDENT", "SUPERVISOR"):
            r = await c.post("/api/v1/employees", headers=_h(admin), json=body(role))
            assert r.status_code == 201, (role, r.text)
            assert r.json()["accommodation_id"] is None


@db_required
@pytest.mark.asyncio
async def test_the_import_asks_a_new_worker_and_applies_self_and_camp_moves() -> None:
    async with async_session_factory() as session:
        admin_user, admin = await get_admin_user_and_token(session)
        camp = Accommodation(accommodation_code=f"AI-{uuid4().hex[:6].upper()}", name="Import Camp")
        session.add(camp)
        await session.flush()
        housed = Employee(
            tally_id=f"AH{uuid4().hex[:6].upper()}",
            name="Housed Worker",
            role="WORKER",
            country="AE",
            is_active=True,
            accommodation_id=camp.id,
            staff_grade_description="Gardener Helper",
        )
        unhoused = Employee(
            tally_id=f"AU{uuid4().hex[:6].upper()}",
            name="Unhoused Worker",
            role="WORKER",
            country="AE",
            is_active=True,
            staff_grade_description="Gardener Helper",
        )
        session.add_all([housed, unhoused])
        await session.commit()
        camp_code, camp_id = camp.accommodation_code, camp.id
        housed_tally, unhoused_tally = housed.tally_id, unhoused.tally_id

    base = {
        "country": "AE",
        "staff_grade_description": "Gardener Helper",
        "join_date": "2026-01-01",
    }
    new_blank, new_self, new_eng = (f"A{k}{uuid4().hex[:6].upper()}" for k in "BSE")
    content = _workbook(
        {
            "Employees": [
                {**base, "tally_id": new_blank, "name": "New Blank", "role": "WORKER"},
                {
                    **base,
                    "tally_id": new_self,
                    "name": "New Self",
                    "role": "WORKER",
                    "accommodation_code": "self",
                },
                {**base, "tally_id": new_eng, "name": "New Engineer", "role": "ENGINEER"},
                {
                    **base,
                    "tally_id": housed_tally,
                    "name": "Housed Worker",
                    "role": "WORKER",
                    "accommodation_code": "SELF",
                },
                {
                    **base,
                    "tally_id": unhoused_tally,
                    "name": "Unhoused Worker",
                    "role": "WORKER",
                    "accommodation_code": camp_code,
                },
            ]
        }
    )
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session, content, "camps.xlsx", admin_user.id, selected_sheets=["Employees"]
        )
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        res = await c.get(f"/api/v1/imports/{prev.batch_id}/preview", headers=_h(admin))
        rows = {_tally(r): r for r in res.json()["rows"] if r["sheet"] == "Employees"}
    assert "ACCOMMODATION_CHOICE_REQUIRED" in rows[new_blank]["codes"]
    assert rows[new_blank]["status"] == "ERROR"
    for t in (new_self, new_eng, housed_tally, unhoused_tally):
        assert "ACCOMMODATION_CHOICE_REQUIRED" not in rows[t]["codes"], t
    assert rows[housed_tally]["action"] == "UPDATED"
    assert rows[housed_tally]["diff"]["accommodation_code"] == {"old": camp_code, "new": "SELF"}
    assert rows[unhoused_tally]["action"] == "UPDATED"

    # Without the blank row, the rest commits: SELF moves out, a code moves in.
    content = _workbook(
        {
            "Employees": [
                {
                    **base,
                    "tally_id": new_self,
                    "name": "New Self",
                    "role": "WORKER",
                    "accommodation_code": "SELF",
                },
                {
                    **base,
                    "tally_id": housed_tally,
                    "name": "Housed Worker",
                    "role": "WORKER",
                    "accommodation_code": "SELF",
                },
                {
                    **base,
                    "tally_id": unhoused_tally,
                    "name": "Unhoused Worker",
                    "role": "WORKER",
                    "accommodation_code": camp_code,
                },
            ]
        }
    )
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session, content, "camps2.xlsx", admin_user.id, selected_sheets=["Employees"]
        )
        await session.commit()
    assert prev.can_commit, prev.summary
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        done = await c.post(f"/api/v1/imports/{prev.batch_id}/commit", headers=_h(admin))
        assert done.status_code in (200, 201), done.text
    async with async_session_factory() as session:
        people = {
            e.tally_id: e
            for e in (
                await session.execute(
                    select(Employee).where(
                        Employee.tally_id.in_([new_self, housed_tally, unhoused_tally])
                    )
                )
            ).scalars()
        }
    assert people[new_self].accommodation_id is None
    assert people[housed_tally].accommodation_id is None
    assert people[unhoused_tally].accommodation_id == camp_id
