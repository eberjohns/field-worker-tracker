"""Pre-pilot audit MOB-2 + MOB-3 (owner, 15 Dec 2026).

MOB-2: a revoked phone stays revoked, whatever happens to the worker's other devices. Before,
once the worker's new phone was bound, the old phone's access and refresh tokens worked again
(the check accepted any active device of the worker).

MOB-3: a second location notice must not break onboarding, and a new phone accepts the
current notice. Before, ``GET /mobile/policy/location`` returned 500 as soon as a language had
two versions, and SETTINGS always said ``location_policy_version: 1``.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update

from fw.core.config import get_settings
from fw.core.db import async_session_factory
from fw.main import app
from fw.modules.identity import AuthService, User
from fw.modules.identity.models import UserSession
from fw.modules.identity.service import hash_password
from fw.modules.org import Employee, RegisteredDevice
from fw.modules.settings import ConsentPolicy
from fw.modules.sync import ConsentRecord, SyncChange
from tests.system_admin import get_or_create_system_admin
from tests.test_batch6_features import db_required

pytestmark = [db_required, pytest.mark.asyncio]

PASSWORD = "Worker-Pass-2026!"


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _worker() -> tuple[UUID, str]:
    """An active worker with an account on its own password (no forced change)."""
    tally = f"MB{uuid4().hex[:7]}"
    async with async_session_factory() as session:
        emp = Employee(
            tally_id=tally, name="Phone Worker", role="WORKER", country="AE", is_active=True
        )
        session.add(emp)
        await session.flush()
        session.add(
            User(
                username=tally,
                credential_hash=hash_password(PASSWORD),
                role="WORKER",
                is_active=True,
                employee_id=emp.id,
                must_change_password=False,
            )
        )
        await session.commit()
        return emp.id, tally


async def _admin_token() -> str:
    async with async_session_factory() as session:
        admin = await get_or_create_system_admin(session)
        await session.commit()
        return AuthService.create_access_token(admin)


async def _login(client: AsyncClient, tally: str, phone: str) -> dict[str, Any]:
    res = await client.post(
        "/api/v1/mobile/auth/login",
        json={
            "tally_id": tally,
            "password": PASSWORD,
            "device": {"device_identifier": phone, "platform": "ANDROID"},
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


async def _active_device_id(emp_id: UUID) -> UUID:
    async with async_session_factory() as session:
        dev = await session.scalar(
            select(RegisteredDevice.id).where(
                RegisteredDevice.employee_id == emp_id, RegisteredDevice.is_active.is_(True)
            )
        )
        assert dev is not None
        return dev


# --- MOB-2 ---------------------------------------------------------------------------


async def test_revoked_phone_stays_revoked_after_a_new_phone_binds():
    emp_id, tally = await _worker()
    admin = await _admin_token()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        old = await _login(client, tally, "old-phone")
        assert (
            await client.get("/api/v1/mobile/sync/snapshot", headers=_h(old["access_token"]))
        ).status_code == 200

        old_device = await _active_device_id(emp_id)
        reset = await client.post(f"/api/v1/devices/{old_device}/reset", headers=_h(admin))
        assert reset.status_code == 200, reset.text
        refused = await client.get("/api/v1/mobile/sync/snapshot", headers=_h(old["access_token"]))
        assert refused.status_code == 403

        new = await _login(client, tally, "new-phone")

        # The old phone stays out, though the worker now has an active device.
        again = await client.get("/api/v1/mobile/sync/snapshot", headers=_h(old["access_token"]))
        assert again.status_code == 403, again.text[:200]
        assert again.json()["code"] == "DEVICE_NOT_ACTIVE"
        upload = await client.post(
            "/api/v1/mobile/events/batch",
            headers=_h(old["access_token"]),
            json={"batch_id": str(uuid4()), "events": []},
        )
        assert upload.status_code == 403
        old_refresh = await client.post(
            "/api/v1/mobile/auth/refresh", json={"refresh_token": old["refresh_token"]}
        )
        assert old_refresh.status_code in (401, 403), old_refresh.text

        # The new phone works, and keeps working after a refresh.
        assert (
            await client.get("/api/v1/mobile/sync/snapshot", headers=_h(new["access_token"]))
        ).status_code == 200
        refreshed = await client.post(
            "/api/v1/mobile/auth/refresh", json={"refresh_token": new["refresh_token"]}
        )
        assert refreshed.status_code == 200, refreshed.text
        assert (
            await client.get(
                "/api/v1/mobile/sync/snapshot", headers=_h(refreshed.json()["access_token"])
            )
        ).status_code == 200


async def test_old_phone_sign_in_from_before_this_fix_is_refused():
    """A phone revoked before this fix kept its sign-in (sessions weren't ended) and its tokens
    named no device. Both must be refused once another phone is bound."""
    emp_id, tally = await _worker()
    an_hour_ago = datetime.now(UTC) - timedelta(hours=1)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        old = await _login(client, tally, "old-phone")
        async with async_session_factory() as session:
            user = await session.scalar(select(User).where(User.employee_id == emp_id))
            assert user is not None
            # The old phone signed in an hour ago, with a token that names no device.
            await session.execute(
                update(UserSession)
                .where(UserSession.user_id == user.id)
                .values(family_started_at=an_hour_ago)
            )
            settings = get_settings()
            legacy_token = jwt.encode(
                {
                    "sub": str(user.id),
                    "employee_id": str(emp_id),
                    "role": "WORKER",
                    "iat": int(an_hour_ago.timestamp()),
                    "exp": int((datetime.now(UTC) + timedelta(minutes=30)).timestamp()),
                },
                settings.JWT_SECRET,
                algorithm="HS256",
            )
            # Revoked the old way: device off, sign-ins left open.
            await session.execute(
                update(RegisteredDevice)
                .where(RegisteredDevice.employee_id == emp_id)
                .values(is_active=False, revoked_at=datetime.now(UTC))
            )
            await session.commit()

        await _login(client, tally, "new-phone")

        legacy = await client.get("/api/v1/mobile/sync/snapshot", headers=_h(legacy_token))
        assert legacy.status_code == 403, legacy.text[:200]
        assert legacy.json()["code"] == "DEVICE_NOT_ACTIVE"
        old_refresh = await client.post(
            "/api/v1/mobile/auth/refresh", json={"refresh_token": old["refresh_token"]}
        )
        assert old_refresh.status_code == 403, old_refresh.text
        assert old_refresh.json()["code"] == "DEVICE_NOT_ACTIVE"


# --- MOB-3 ---------------------------------------------------------------------------


async def _publish(client: AsyncClient, admin: str, version: int, language: str) -> None:
    res = await client.post(
        "/api/v1/consent-policies",
        headers=_h(admin),
        json={
            "version": version,
            "language": language,
            "title": f"Location notice v{version}",
            "body": f"Notice text, version {version} ({language}).",
        },
    )
    assert res.status_code == 201, res.text


async def _max_version() -> int:
    async with async_session_factory() as session:
        return int(await session.scalar(select(func.max(ConsentPolicy.version))) or 0)


async def test_second_notice_does_not_break_onboarding_and_phones_get_the_new_version():
    emp_id, tally = await _worker()
    admin = await _admin_token()
    base = await _max_version()
    v1, v2 = base + 1, base + 2
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        bound = await _login(client, tally, "bound-phone")
        snap = await client.get("/api/v1/mobile/sync/snapshot", headers=_h(bound["access_token"]))
        assert snap.status_code == 200

        await _publish(client, admin, v1, "en")
        await _publish(client, admin, v1, "ar")
        await _publish(client, admin, v2, "en")  # a second English version

        # The notice still loads, in the current version; Arabic falls back to English
        # until an Arabic copy of the new version is published.
        for language in ("en", "ar"):
            res = await client.get("/api/v1/mobile/policy/location", params={"language": language})
            assert res.status_code == 200, res.text
            assert res.json()["version"] == v2

        # The bound phone is told about the new version (contract §5.1): a SETTINGS change is
        # written for it. (Read from the table: whether /sync/changes can deliver it from this
        # cursor depends on the sync floor, audit finding MOB-1.)
        async with async_session_factory() as session:
            sent = (
                (
                    await session.execute(
                        select(SyncChange)
                        .where(
                            SyncChange.employee_id == emp_id, SyncChange.entity_type == "SETTINGS"
                        )
                        .order_by(SyncChange.id)
                    )
                )
                .scalars()
                .all()
            )
        assert sent, "a SETTINGS change was sent to the bound phone"
        assert (sent[-1].payload or {}).get("location_policy_version") == v2
        assert sent[-1].entity_version == v2
        assert sent[-1].priority == 1

    # A new phone: the snapshot names the current version, and accepting it works.
    new_emp, new_tally = await _worker()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        phone = await _login(client, new_tally, "brand-new-phone")
        snap = await client.get("/api/v1/mobile/sync/snapshot", headers=_h(phone["access_token"]))
        settings = next(e for e in snap.json()["entities"] if e["entity_type"] == "SETTINGS")
        assert settings["payload"]["location_policy_version"] == v2
        notice = (await client.get("/api/v1/mobile/policy/location")).json()
        unknown = await client.post(
            "/api/v1/mobile/consent",
            headers=_h(phone["access_token"]),
            json={"policy_version": v2 + 50, "consented_at_utc": datetime.now(UTC).isoformat()},
        )
        assert unknown.status_code == 422, unknown.text  # MOB-4: not a published version
        assert unknown.json()["code"] == "VALIDATION_ERROR"
        accepted = await client.post(
            "/api/v1/mobile/consent",
            headers=_h(phone["access_token"]),
            json={
                "policy_version": notice["version"],
                "consented_at_utc": datetime.now(UTC).isoformat(),
            },
        )
        assert accepted.status_code in (200, 201), accepted.text

        withdrawn = await client.post(
            "/api/v1/mobile/consent/withdraw", headers=_h(phone["access_token"]), json={}
        )
        assert withdrawn.status_code in (200, 201), withdrawn.text
    async with async_session_factory() as session:
        last = await session.scalar(
            select(ConsentRecord)
            .where(ConsentRecord.employee_id == new_emp, ConsentRecord.status == "WITHDRAWN")
            .order_by(ConsentRecord.recorded_at.desc())
            .limit(1)
        )
        assert last is not None and last.policy_version == v2
