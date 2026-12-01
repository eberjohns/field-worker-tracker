"""Owner, 1 Dec 2026: managed-list filters and guards; document expiry alerts at once.

- Filters list the values present in the data, retired ones flagged; create/edit dropdowns keep
  the active list.
- The last active staff type can't be deactivated; the confirm shows what uses a value.
- Document expiry alerts are raised after an import commit and after a document is added or
  edited, include documents already expired, and the dashboard and the Documents page agree.
"""

from datetime import timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from fw.core.clock import site_today
from fw.core.db import async_session_factory
from fw.core.errors import AppError
from fw.main import create_app
from fw.modules.lookups import LookupService, LookupValue
from fw.modules.notifications import NotificationService
from fw.modules.notifications.models import Alert
from fw.modules.org.models import Employee, EmployeeDocument
from fw.rules.lookups import STAFF_GRADE_DESCRIPTION
from tests.test_batch6_features import db_required, get_admin_user_and_token
from tests.test_batch51c_lookups import _unique
from tests.test_dec57_scope import _person

URL = "/api/v1/lookups/staff_grade_description"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t")


@db_required
@pytest.mark.asyncio
async def test_filter_options_are_values_in_the_data_with_retired_flagged() -> None:
    in_use, retired, unused = _unique("Pond"), _unique("Hedge"), _unique("Moss")
    async with async_session_factory() as session:
        _, admin_token = await get_admin_user_and_token(session)
        await session.commit()
    admin = {"Authorization": f"Bearer {admin_token}"}

    async with _client() as c:
        ids = {}
        for v in (in_use, retired, unused):
            r = await c.post(URL, headers=admin, json={"value": v})
            assert r.status_code == 201, r.text
            ids[v] = r.json()
        async with async_session_factory() as session:
            for v in (in_use, retired):
                session.add(
                    Employee(
                        tally_id=f"T{uuid4().hex[:7]}",
                        name=f"Lists {uuid4().hex[:4]}",
                        role="WORKER",
                        is_active=True,
                        country="AE",
                        staff_grade_description=v,
                    )
                )
            await session.commit()
        r = await c.patch(
            f"{URL}/{ids[retired]['id']}",
            headers=admin,
            json={"is_active": False, "version": ids[retired]["version"]},
        )
        assert r.status_code == 200, r.text

        r = await c.get(f"{URL}/filter-options?source=employees", headers=admin)
        assert r.status_code == 200, r.text
        options = {o["value"]: o["retired"] for o in r.json()}
        assert options[in_use] is False
        assert options[retired] is True
        assert unused not in options  # in the list, but no employee has it

        # Create and edit dropdowns still get the active list only.
        active = [v["value"] for v in (await c.get(URL, headers=admin)).json()]
        assert unused in active and retired not in active


@db_required
@pytest.mark.asyncio
async def test_usage_before_deactivating_and_last_active_guard() -> None:
    value = _unique("Lawn")
    async with async_session_factory() as session:
        _, admin_token = await get_admin_user_and_token(session)
        _, sup_token = await _person(session, "SUPERVISOR", "SupLists")
        await session.commit()
    admin = {"Authorization": f"Bearer {admin_token}"}
    async with _client() as c:
        added = (await c.post(URL, headers=admin, json={"value": value})).json()
        async with async_session_factory() as session:
            for active in (True, True, False):
                session.add(
                    Employee(
                        tally_id=f"T{uuid4().hex[:7]}",
                        name=f"Usage {uuid4().hex[:4]}",
                        role="WORKER",
                        is_active=active,
                        country="AE",
                        staff_grade_description=value.upper(),  # matched ignoring case
                    )
                )
            await session.commit()
        r = await c.get(f"{URL}/{added['id']}/usage", headers=admin)
        assert r.status_code == 200, r.text
        usage = r.json()
        assert usage["value"] == value
        assert usage["employees"] == 2  # active employees only
        assert usage["job_items"] == 0
        assert usage["budget_only_countries"] == []
        assert usage["is_last_active"] is False
        sup = {"Authorization": f"Bearer {sup_token}"}
        assert (await c.get(f"{URL}/{added['id']}/usage", headers=sup)).status_code == 403

    # The last active staff type can't be deactivated (rolled back afterwards).
    async with async_session_factory() as session:
        row = (
            await session.execute(select(LookupValue).where(LookupValue.id == added["id"]))
        ).scalar_one()
        await session.execute(
            update(LookupValue)
            .where(
                LookupValue.list_key == STAFF_GRADE_DESCRIPTION,
                LookupValue.id != row.id,
            )
            .values(is_active=False)
        )
        with pytest.raises(AppError) as exc:
            await LookupService.set_active(
                session, STAFF_GRADE_DESCRIPTION, row.id, False, row.version, None, None
            )
        assert exc.value.code == "LAST_ACTIVE_VALUE"
        await session.rollback()


@db_required
@pytest.mark.asyncio
async def test_document_add_raises_alerts_at_once_expired_first_and_lists_agree() -> None:
    today = site_today()
    async with async_session_factory() as session:
        _, admin_token = await get_admin_user_and_token(session)
        emp, _ = await _person(session, "WORKER", "DocNow")
        await session.commit()
    admin = {"Authorization": f"Bearer {admin_token}"}
    async with _client() as c:
        # Added on screen: the alerts appear at once, without the daily job.
        for doc_type, days in (("PASSPORT", -5), ("VISA", 10), ("LABOUR_CARD", 400)):
            r = await c.post(
                f"/api/v1/employees/{emp.id}/documents",
                headers=admin,
                json={"document_type": doc_type, "expiry_date": str(today + timedelta(days))},
            )
            assert r.status_code == 200, r.text

        async with async_session_factory() as session:
            alerts = {
                a.details["document_type"]: a
                for a in (
                    await session.execute(
                        select(Alert).where(
                            Alert.alert_type == "DOC_EXPIRY",
                            Alert.employee_id == emp.id,
                            Alert.status == "OPEN",
                        )
                    )
                )
                .scalars()
                .all()
            }
        assert set(alerts) == {"PASSPORT", "VISA"}  # expired one included, far one not
        assert alerts["PASSPORT"].title.startswith("Expired Document")
        assert "5 days ago" in alerts["PASSPORT"].message
        assert alerts["VISA"].details["days_left"] == 10

        # The Documents page's due list and the dashboard count are the same list.
        r = await c.get("/api/v1/documents/expiring?due_only=true", headers=admin)
        assert r.status_code == 200, r.text
        body = r.json()
        mine = [i for i in body["items"] if i["employee_id"] == str(emp.id)]
        assert [i["document_type"] for i in mine] == ["PASSPORT", "VISA"]  # expired first
        assert mine[0]["status"] == "EXPIRED"
        assert all(i["status"] != "OK" for i in body["items"])
        assert body["within_days"] == 30
        summary = (await c.get("/api/v1/dashboard/summary", headers=admin)).json()
        assert summary["expiring_documents_count"] == len(body["items"])

        # Renewed: the open alert is resolved at once.
        r = await c.post(
            f"/api/v1/employees/{emp.id}/documents",
            headers=admin,
            json={"document_type": "PASSPORT", "expiry_date": str(today + timedelta(700))},
        )
        assert r.status_code == 200
        async with async_session_factory() as session:
            status = (
                await session.execute(select(Alert.status).where(Alert.id == alerts["PASSPORT"].id))
            ).scalar_one()
        assert status == "RESOLVED"


@db_required
@pytest.mark.asyncio
async def test_expired_alert_refreshes_when_its_document_has_expired() -> None:
    today = site_today()
    async with async_session_factory() as session:
        emp, _ = await _person(session, "WORKER", "DocTurn")
        doc = EmployeeDocument(
            employee_id=emp.id,
            document_type="EMIRATES_ID",
            expiry_date=today + timedelta(days=3),
            is_active=True,
        )
        session.add(doc)
        await session.flush()
        await NotificationService.check_document_expiry_alerts(session)
        doc.expiry_date = today - timedelta(days=1)
        await session.flush()
        assert await NotificationService.check_document_expiry_alerts(session) == 0
        alert = (
            await session.execute(
                select(Alert).where(Alert.ref_id == doc.id, Alert.status == "OPEN")
            )
        ).scalar_one()
        assert alert.title.startswith("Expired Document")
        assert alert.details["expired"] is True
        await session.rollback()
