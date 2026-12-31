"""The approver's details with each attendance decision (client feedback, 22 Dec 2026).

"Display the name, designation, approval date and time of the user who approved the
attendance." The day's decisions and comments used to say "Reviewer" and "User". Now they carry
the person's name, role and designation (the employee's Trade/Designation, else the role's
name; the standalone Admin is "Administrator"), with the decision's comment and time.
"""

from datetime import datetime
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text, update

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.attendance.models import AttendanceCalculation
from fw.modules.org.models import Employee
from tests.test_batch6_features import db_required
from tests.test_dec57_scope import _build

pytestmark = [db_required, pytest.mark.asyncio]


async def test_decisions_and_comments_name_the_person(monkeypatch: pytest.MonkeyPatch) -> None:
    s = await _build()
    async with async_session_factory() as session:
        await session.execute(
            update(Employee)
            .where(Employee.id == s.eng.id)
            .values(staff_grade_description="Site Engineer")
        )
        calc = AttendanceCalculation(
            attendance_record_id=s.rec_wa.id, version_no=1, input_hash=uuid4().hex
        )
        session.add(calc)
        await session.flush()
        await session.execute(
            text("UPDATE attendance_records SET current_calculation_id = :c WHERE id = :r"),
            {"c": calc.id, "r": s.rec_wa.id},
        )
        await session.commit()
    # The day is today: let it be decided (the end-of-day rule has its own tests).
    monkeypatch.setattr("fw.modules.attendance.service.decision_is_open", lambda _at: True)

    url = f"/api/v1/attendance/{s.rec_wa.id}"
    eng = {"Authorization": f"Bearer {s.eng_token}"}
    admin = {"Authorization": f"Bearer {s.admin_token}"}
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        said = await c.post(
            f"{url}/comments",
            headers=eng,
            json={"comment_type": "GENERAL", "comment_text": "Late bus from camp."},
        )
        assert said.status_code in (200, 201), said.text
        assert said.json()["author_name"] == s.eng.name
        assert said.json()["author_designation"] == "Site Engineer"

        decided = await c.post(
            f"{url}/decisions", headers=eng, json={"decision": "APPROVED", "comment": "Checked."}
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["reviewer_name"] == s.eng.name
        assert decided.json()["reviewer_designation"] == "Site Engineer"

        again = await c.post(
            f"{url}/decisions",
            headers=admin,
            json={"decision": "REJECTED", "comment": "Times look wrong."},
        )
        assert again.status_code == 200, again.text

        day = (await c.get(url, headers=admin)).json()
    by_decision = {a["decision"]: a for a in day["approvals"]}
    approved = by_decision["APPROVED"]
    assert (approved["reviewer_name"], approved["reviewer_role"]) == (s.eng.name, "ENGINEER")
    assert approved["reviewer_designation"] == "Site Engineer"
    assert approved["comment"] == "Checked."
    assert datetime.fromisoformat(approved["created_at"])
    rejected = by_decision["REJECTED"]
    assert rejected["reviewer_role"] == "ADMIN"
    assert rejected["reviewer_designation"] == "Administrator"
    assert rejected["reviewer_name"] and rejected["reviewer_name"] != "Reviewer"
    [comment] = day["comments"]
    assert (comment["author_name"], comment["author_designation"]) == (s.eng.name, "Site Engineer")
