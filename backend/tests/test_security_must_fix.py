"""Audit 2026-12-01 security must-fix (owner, 2 Dec 2026): C1, H1, H2, H3 and H5.

- C1: the company default password is never returned by any API (Admin sees it masked, other
  roles not at all; also in setting history, the PUT response, audit logs and import previews),
  and an account still on a default password can only change it until it does.
- H1: worker tokens are refused on every non-mobile route; the phone routes keep working.
- H2: pay and cost settings are Admin-only to read.
- H3: the weekly roster and its Excel export are scoped like the Employees list (DEC-57).
- H5: staging and production refuse to start with development or short secrets.
"""

import io
from datetime import date, timedelta
from uuid import uuid4

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import delete, select

from fw.core.clock import site_today
from fw.core.config import Settings
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.archive.crypto import decrypt_with_any, encrypt_payload
from fw.modules.audit.models import AuditLog
from fw.modules.audit.schemas import AuditLogRead
from fw.modules.identity import User
from fw.modules.identity.service import AuthService, hash_password
from fw.modules.imports.schemas import ImportRowRead
from fw.modules.org.models import Employee
from fw.modules.settings.models import CompanySettingValue
from fw.rules.settings_visibility import MASK, PAY_SETTING_KEYS
from tests.test_batch6_features import db_required, get_admin_user_and_token
from tests.test_dec57_scope import Scenario, _build, _person

pytestmark = [db_required, pytest.mark.asyncio]

SECRET = "Dummy-Default-9x"  # a test value on the scratch database, not a real password


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def client():
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _seed_settings() -> None:
    """A dummy default password and one pay key, effective from a past date."""
    async with async_session_factory() as session:
        await session.execute(
            delete(CompanySettingValue).where(
                CompanySettingValue.setting_key.in_(["default_password", "ot1_multiplier"]),
                CompanySettingValue.effective_from == date(2001, 1, 1),
            )
        )
        session.add_all(
            [
                CompanySettingValue(
                    setting_key="default_password",
                    country=None,
                    value=SECRET,
                    effective_from=date(2001, 1, 1),
                ),
                CompanySettingValue(
                    setting_key="ot1_multiplier",
                    country=None,
                    value=1.25,
                    effective_from=date(2001, 1, 1),
                ),
            ]
        )
        await session.commit()


async def _web_user(role: str, *, must_change: bool = False) -> tuple[User, str]:
    async with async_session_factory() as session:
        emp = Employee(
            tally_id=f"T{uuid4().hex[:7]}",
            name=f"Sec {role} {uuid4().hex[:4]}",
            role=role,
            is_active=True,
            country="AE",
        )
        session.add(emp)
        await session.flush()
        user = User(
            username=f"sec_{uuid4().hex[:10]}",
            credential_hash=hash_password("Password123!"),
            role=role,
            is_active=True,
            employee_id=emp.id,
            must_change_password=must_change,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user, AuthService.create_access_token(user)


async def _admin_token() -> str:
    async with async_session_factory() as session:
        _, token = await get_admin_user_and_token(session)
        return token


# --- C1 and H2: settings visibility ------------------------------------------------------


async def test_settings_list_hides_secret_and_pay_keys_from_non_admins(client) -> None:
    await _seed_settings()
    _, sup = await _web_user("SUPERVISOR")
    resp = await client.get("/api/v1/settings", headers=_h(sup))
    assert resp.status_code == 200, resp.text
    keys = {r["setting_key"] for r in resp.json()}
    assert "default_password" not in keys
    assert not keys & PAY_SETTING_KEYS
    assert SECRET not in resp.text

    for key in ("default_password", "ot1_multiplier"):
        hist = await client.get(f"/api/v1/settings/{key}/history", headers=_h(sup))
        assert hist.status_code == 403, hist.text


async def test_admin_sees_default_password_masked_everywhere(client) -> None:
    await _seed_settings()
    admin = await _admin_token()
    resp = await client.get("/api/v1/settings", headers=_h(admin))
    assert resp.status_code == 200, resp.text
    rows = {r["setting_key"]: r for r in resp.json()}
    assert rows["default_password"]["value"] == MASK
    assert "ot1_multiplier" in rows
    assert SECRET not in resp.text

    hist = await client.get("/api/v1/settings/default_password/history", headers=_h(admin))
    assert hist.status_code == 200, hist.text
    assert hist.json() and all(r["value"] == MASK for r in hist.json())
    assert SECRET not in hist.text


async def test_changing_default_password_masks_response_and_audit(client) -> None:
    admin = await _admin_token()
    new_value = f"Dummy-{uuid4().hex[:8]}"
    effective = (site_today("AE") + timedelta(days=3650)).isoformat()
    try:
        resp = await client.put(
            "/api/v1/settings/default_password",
            json={"value": new_value, "country": None, "effective_from": effective},
            headers=_h(admin),
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["value"] == MASK
        assert new_value not in resp.text

        logs = await client.get(
            "/api/v1/audit-logs",
            params={"action": "UPDATE_SETTING", "limit": 50},
            headers=_h(admin),
        )
        assert logs.status_code == 200, logs.text
        assert new_value not in logs.text

        async with async_session_factory() as session:
            stored = (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.action == "UPDATE_SETTING")
                    .order_by(AuditLog.id.desc())
                    .limit(1)
                )
            ).scalar_one()
            assert stored.diff["key"] == "default_password"
            assert stored.diff["value"] == MASK  # new rows are written masked

        # The mask itself, a blank or a short value is refused.
        for bad in (MASK, "", "short"):
            r = await client.put(
                "/api/v1/settings/default_password",
                json={"value": bad, "country": None, "effective_from": effective},
                headers=_h(admin),
            )
            assert r.status_code == 422, (bad, r.text)
    finally:
        async with async_session_factory() as session:
            await session.execute(
                delete(CompanySettingValue).where(
                    CompanySettingValue.setting_key == "default_password",
                    CompanySettingValue.effective_from == date.fromisoformat(effective),
                )
            )
            await session.commit()


async def test_audit_rows_written_before_the_fix_are_shown_masked() -> None:
    old = AuditLogRead(
        id=1,
        action="UPDATE_SETTING",
        entity_type="company_setting",
        entity_id="default_password:GLOBAL",
        diff={"key": "default_password", "country": None, "value": SECRET},
        created_at=site_today("AE"),  # type: ignore[arg-type]
    )
    assert old.diff["value"] == MASK
    other = AuditLogRead(
        id=2,
        action="UPDATE_SETTING",
        entity_type="company_setting",
        entity_id="ot1_multiplier:GLOBAL",
        diff={"key": "ot1_multiplier", "value": 1.5},
        created_at=site_today("AE"),  # type: ignore[arg-type]
    )
    assert other.diff["value"] == 1.5


async def test_import_preview_row_masks_default_password() -> None:
    row = ImportRowRead(
        id=uuid4(),
        batch_id=uuid4(),
        sheet="Company_Settings",
        row_number=2,
        natural_key="default_password|None|2026-01-01",
        action="UPDATED",
        status="OK",
        diff={"value": {"old": "Old-Dummy-1", "new": SECRET}},
        normalized={
            "setting_key": {"value": "default_password", "action": "SET"},
            "value": {"value": SECRET, "action": "SET"},
        },
    )
    assert SECRET not in row.model_dump_json()
    assert row.normalized["value"]["value"] == MASK
    assert row.diff["value"] == {"old": MASK, "new": MASK}


# --- C1: forced password change enforced on the server -----------------------------------


async def test_pending_password_change_blocks_every_web_route_but_auth(client) -> None:
    _, token = await _web_user("SUPERVISOR", must_change=True)
    for url in ("/api/v1/employees", "/api/v1/settings", "/api/v1/time-rules"):
        resp = await client.get(url, headers=_h(token))
        assert resp.status_code == 403, (url, resp.text)
        assert resp.json()["code"] == "PASSWORD_CHANGE_REQUIRED"
    me = await client.get("/api/v1/auth/me", headers=_h(token))
    assert me.status_code == 200, me.text

    changed = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "Password123!", "new_password": "Brand-New-Pass-77"},
        headers=_h(token),
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["must_change_password"] is False
    # The server reads the flag from the account, not the token: the old token now works.
    after = await client.get("/api/v1/employees", headers=_h(token))
    assert after.status_code == 200, after.text


async def _set_admin_pending(pending: bool) -> str:
    async with async_session_factory() as session:
        admin, token = await get_admin_user_and_token(session)
        admin.must_change_password = pending
        await session.commit()
        return token


async def test_admin_still_on_default_is_blocked_too(client) -> None:
    token = await _set_admin_pending(True)  # one Admin account exists (uq_users_single_admin)
    try:
        resp = await client.get("/api/v1/users", headers=_h(token))
        assert resp.status_code == 403
        assert resp.json()["code"] == "PASSWORD_CHANGE_REQUIRED"
    finally:
        await _set_admin_pending(False)


# --- H1: worker tokens refused on the web API --------------------------------------------


async def test_worker_token_refused_on_web_routes_but_not_on_phone_routes(client) -> None:
    _, token = await _web_user("WORKER")
    for url in (
        "/api/v1/settings",
        "/api/v1/employees",
        f"/api/v1/roster?week_start={site_today('AE').isoformat()}",
        "/api/v1/standing-assignments",
        "/api/v1/auth/me",
        "/api/v1/payroll/my-records",
    ):
        resp = await client.get(url, headers=_h(token))
        assert resp.status_code == 403, (url, resp.text)
        assert resp.json()["code"] == "WEB_ACCESS_NOT_ALLOWED", url
    # The phone payslip route keeps accepting the worker's token (mobile contract unchanged).
    slips = await client.get("/api/v1/mobile/me/payroll", headers=_h(token))
    assert slips.status_code == 200, slips.text


async def test_worker_web_login_is_refused(client) -> None:
    user, _ = await _web_user("WORKER")
    resp = await client.post(
        "/api/v1/auth/login", json={"username": user.username, "password": "Password123!"}
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "WEB_ACCESS_NOT_ALLOWED"


# --- H3: roster and export scoped by DEC-57 ----------------------------------------------


async def _roster_ids(client: AsyncClient, token: str, week: date) -> set[str]:
    resp = await client.get(f"/api/v1/roster?week_start={week.isoformat()}", headers=_h(token))
    assert resp.status_code == 200, resp.text
    return {w["employee_id"] for w in resp.json()["workers"]}


async def test_roster_and_export_follow_directory_scope(client) -> None:
    sc: Scenario = await _build()
    week = site_today("AE") - timedelta(days=site_today("AE").weekday())
    # Supervisor A: own crew (WA) plus the worker on A's site today (WB).
    a_ids = await _roster_ids(client, sc.sup_a_token, week)
    assert {str(sc.wa.id), str(sc.wb.id)} <= a_ids
    async with async_session_factory() as session:
        outsider, _ = await _person(session, "WORKER", "Outsider")
        await session.commit()
    assert str(outsider.id) not in a_ids
    admin_ids = await _roster_ids(client, sc.admin_token, week)
    assert str(outsider.id) in admin_ids

    xlsx = await client.get(
        f"/api/v1/roster?week_start={week.isoformat()}&format=xlsx", headers=_h(sc.sup_a_token)
    )
    assert xlsx.status_code == 200, xlsx.text
    wb = openpyxl.load_workbook(io.BytesIO(xlsx.content))
    cells = {str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row}
    assert outsider.tally_id not in cells
    assert sc.wa.tally_id in cells


# --- H5: secrets refused outside local -----------------------------------------------------


def test_production_refuses_development_and_short_secrets() -> None:
    good = "k" * 16 + uuid4().hex  # 48 characters
    for env in ("production", "staging"):
        with pytest.raises(ValidationError, match="JWT_SECRET is a development value"):
            Settings(APP_ENV=env, ARCHIVE_ENCRYPTION_KEY=good, _env_file=None)  # type: ignore[call-arg]
        with pytest.raises(ValidationError, match="ARCHIVE_ENCRYPTION_KEY is shorter than 32"):
            Settings(APP_ENV=env, JWT_SECRET=good, ARCHIVE_ENCRYPTION_KEY="short", _env_file=None)  # type: ignore[call-arg]
        ok = Settings(
            APP_ENV=env,
            JWT_SECRET=good,
            ARCHIVE_ENCRYPTION_KEY=good[::-1],
            _env_file=None,  # type: ignore[call-arg]
        )
        assert ok.APP_ENV == env
    # Local development keeps the defaults.
    assert Settings(APP_ENV="local", _env_file=None).APP_ENV == "local"  # type: ignore[call-arg]


def test_archive_restore_tries_previous_keys_after_rotation() -> None:
    old_key, new_key = "o" * 40, "n" * 40
    package, _ = encrypt_payload(b"archived", old_key)
    assert decrypt_with_any(package, [new_key, old_key]) == b"archived"
    with pytest.raises(ValueError):
        decrypt_with_any(package, [new_key])
