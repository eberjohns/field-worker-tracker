"""The company default password (owner, 7 Dec 2026; replaces DEC-72's per-account passwords).

The Admin sets one default in Settings (stored as a hash only). New employees, imported accounts
and Admin resets sign in with it and must change it; it can't be kept; it expires after
``default_password_max_days``; changing it moves every account still on it.
"""

import io
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.audit.models import AuditLog
from fw.modules.identity import CompanyDefaultPassword, User
from fw.modules.imports import generate_import_template_bytes
from fw.modules.imports.service import ImportService
from fw.modules.org import Employee
from tests.default_password_helpers import TEST_DEFAULT_PASSWORD, ensure_test_default
from tests.test_batch6_features import create_user_with_token, db_required, get_admin_user_and_token

pytestmark = [db_required, pytest.mark.asyncio]


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def client():
    async with async_session_factory() as session:
        await ensure_test_default(session)
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        yield c
    async with async_session_factory() as session:
        await ensure_test_default(session)  # a test may have changed it
        await session.commit()


async def _admin() -> str:
    async with async_session_factory() as session:
        _, token = await get_admin_user_and_token(session)
        await session.commit()
        return token


async def _employee(role: str = "WORKER") -> Employee:
    async with async_session_factory() as session:
        emp = Employee(
            tally_id=f"DP{uuid4().hex[:7].upper()}",
            name=f"Default {role.title()}",
            role=role,
            country="AE",
            is_active=True,
            staff_grade_description="Gardener",
        )
        session.add(emp)
        await session.commit()
        return emp


def _phone(tally_id: str, password: str) -> dict:
    return {
        "tally_id": tally_id,
        "password": password,
        "device": {
            "device_identifier": f"dp-{uuid4().hex[:8]}",
            "platform": "ANDROID",
            "device_model": "Pixel 8",
            "app_version": "1.0.0",
            "os_version": "15",
            "push_token": None,
        },
    }


async def _account(tally_id: str) -> User | None:
    async with async_session_factory() as session:
        return (
            await session.execute(select(User).where(User.username == tally_id))
        ).scalar_one_or_none()


async def _web_login(client, tally_id: str, password: str):
    return await client.post(
        "/api/v1/auth/login", json={"username": tally_id, "password": password}
    )


async def test_admin_sets_the_default_and_it_is_never_shown(client) -> None:
    admin = await _admin()
    status = await client.get("/api/v1/settings/default-password", headers=_h(admin))
    assert status.status_code == 200, status.text
    assert status.json()["is_set"] is True
    assert TEST_DEFAULT_PASSWORD not in status.text

    weak = await client.put(
        "/api/v1/settings/default-password", headers=_h(admin), json={"password": "short"}
    )
    assert weak.status_code == 400 and weak.json()["code"] == "PASSWORD_TOO_SHORT"

    _, sup_token = await _supervisor_token()
    denied = await client.get("/api/v1/settings/default-password", headers=_h(sup_token))
    assert denied.status_code == 403

    ok = await client.put(
        "/api/v1/settings/default-password",
        headers=_h(admin),
        json={"password": TEST_DEFAULT_PASSWORD},
    )
    assert ok.status_code == 200, ok.text
    assert TEST_DEFAULT_PASSWORD not in ok.text
    async with async_session_factory() as session:
        row = await session.get(CompanyDefaultPassword, 1)
        assert row is not None and TEST_DEFAULT_PASSWORD not in row.credential_hash
        log = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.action == "SET_DEFAULT_PASSWORD")
                    .order_by(AuditLog.id.desc())
                )
            )
            .scalars()
            .first()
        )
        assert log is not None and TEST_DEFAULT_PASSWORD not in str(log.diff)
    # Not in the settings list either.
    settings = await client.get("/api/v1/settings", headers=_h(admin))
    assert TEST_DEFAULT_PASSWORD not in settings.text


async def _supervisor_token() -> tuple[User, str]:
    async with async_session_factory() as session:
        user, token = await create_user_with_token(session, "SUPERVISOR")
        await session.commit()
        return user, token


async def test_new_employee_signs_in_with_the_default_and_must_change_it(client) -> None:
    admin = await _admin()
    tally = f"DN{uuid4().hex[:6].upper()}"
    res = await client.post(
        "/api/v1/employees",
        headers=_h(admin),
        json={
            "tally_id": tally,
            "name": "New Supervisor",
            "role": "SUPERVISOR",
            "country": "AE",
            "join_date": "2024-01-01",
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["username"] == tally and body["default_password_set"] is True
    assert "temporary_password" not in body

    login = await _web_login(client, tally, TEST_DEFAULT_PASSWORD)
    assert login.status_code == 200, login.text
    assert login.json()["must_change_password"] is True
    token = login.json()["access_token"]
    blocked = await client.get("/api/v1/employees", headers=_h(token))
    assert blocked.status_code == 403 and blocked.json()["code"] == "PASSWORD_CHANGE_REQUIRED"

    keep = await client.post(
        "/api/v1/auth/change-password",
        headers=_h(token),
        json={"current_password": TEST_DEFAULT_PASSWORD, "new_password": TEST_DEFAULT_PASSWORD},
    )
    assert keep.status_code == 400 and keep.json()["code"] == "CANNOT_REUSE_DEFAULT_PASSWORD"
    changed = await client.post(
        "/api/v1/auth/change-password",
        headers=_h(token),
        json={"current_password": TEST_DEFAULT_PASSWORD, "new_password": "My-Own-Password-1"},
    )
    assert changed.status_code == 200, changed.text
    user = await _account(tally)
    assert user is not None and not user.awaiting_first_password and not user.must_change_password
    assert (await _web_login(client, tally, TEST_DEFAULT_PASSWORD)).status_code == 401
    assert (await _web_login(client, tally, "My-Own-Password-1")).status_code == 200


async def test_reset_puts_the_account_back_on_the_default_web_and_phone(client) -> None:
    admin = await _admin()
    worker = await _employee("WORKER")
    res = await client.post(f"/api/v1/employees/{worker.id}/reset-password", headers=_h(admin))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["default_password_set"] is True and body["must_change_password"] is True
    assert "temporary_password" not in body
    expires = datetime.fromisoformat(body["expires_at"])
    assert timedelta(days=6, hours=23) < expires - datetime.now(UTC) <= timedelta(days=7)

    phone = await client.post(
        "/api/v1/mobile/auth/login", json=_phone(worker.tally_id, TEST_DEFAULT_PASSWORD)
    )
    assert phone.status_code == 200, phone.text
    assert phone.json()["must_change_password"] is True
    ptoken = phone.json()["access_token"]
    reuse = await client.post(
        "/api/v1/mobile/auth/change-password",
        headers=_h(ptoken),
        json={"old_password": TEST_DEFAULT_PASSWORD, "new_password": TEST_DEFAULT_PASSWORD},
    )
    assert reuse.status_code == 400 and reuse.json()["code"] == "CANNOT_REUSE_DEFAULT_PASSWORD"
    ok = await client.post(
        "/api/v1/mobile/auth/change-password",
        headers=_h(ptoken),
        json={"old_password": TEST_DEFAULT_PASSWORD, "new_password": "Worker-Own-Pass-1"},
    )
    assert ok.status_code == 200, ok.text

    # A reset from the Users page does the same and signs out open sessions.
    user = await _account(worker.tally_id)
    assert user is not None
    again = await client.post(f"/api/v1/users/{user.id}/reset-password", headers=_h(admin))
    assert again.status_code == 200, again.text
    assert again.json()["sessions_signed_out"] >= 1
    refreshed = await _account(worker.tally_id)
    assert refreshed is not None and refreshed.awaiting_first_password
    assert (
        await client.post(
            "/api/v1/mobile/auth/login", json=_phone(worker.tally_id, "Worker-Own-Pass-1")
        )
    ).status_code == 401


async def test_changing_the_default_moves_only_accounts_still_on_it(client) -> None:
    admin = await _admin()
    on_default = await _employee("SUPERVISOR")
    own = await _employee("SUPERVISOR")
    for emp in (on_default, own):
        await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
    login = await _web_login(client, own.tally_id, TEST_DEFAULT_PASSWORD)
    await client.post(
        "/api/v1/auth/change-password",
        headers=_h(login.json()["access_token"]),
        json={"current_password": TEST_DEFAULT_PASSWORD, "new_password": "Own-Choice-Pass-1"},
    )

    res = await client.put(
        "/api/v1/settings/default-password",
        headers=_h(admin),
        json={"password": "Brand-New-Default-2"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["accounts_on_default"] >= 1

    assert (await _web_login(client, on_default.tally_id, TEST_DEFAULT_PASSWORD)).status_code == 401
    assert (await _web_login(client, on_default.tally_id, "Brand-New-Default-2")).status_code == 200
    assert (await _web_login(client, own.tally_id, "Own-Choice-Pass-1")).status_code == 200
    assert (await _web_login(client, own.tally_id, "Brand-New-Default-2")).status_code == 401


async def test_the_default_expires_after_seven_days(client) -> None:
    admin = await _admin()
    for role, path in (
        ("SUPERVISOR", "/api/v1/auth/login"),
        ("WORKER", "/api/v1/mobile/auth/login"),
    ):
        emp = await _employee(role)
        await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
        async with async_session_factory() as session:
            user = (
                await session.execute(select(User).where(User.username == emp.tally_id))
            ).scalar_one()
            user.password_changed_at = datetime.now(UTC) - timedelta(days=7, minutes=5)
            await session.commit()
        payload = (
            {"username": emp.tally_id, "password": TEST_DEFAULT_PASSWORD}
            if role == "SUPERVISOR"
            else _phone(emp.tally_id, TEST_DEFAULT_PASSWORD)
        )
        late = await client.post(path, json=payload)
        assert late.status_code == 403, (role, late.text)
        assert late.json()["code"] == "ACCOUNT_LOCKED"
        assert late.json()["reason"] == "DEFAULT_PASSWORD_EXPIRED"

        # A reset gives a fresh 7 days.
        await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
        assert (await client.post(path, json=payload)).status_code == 200


async def test_without_a_default_nobody_signs_in_until_it_is_set(client) -> None:
    admin = await _admin()
    async with async_session_factory() as session:
        await session.execute(delete(CompanyDefaultPassword))
        await session.commit()
    emp = await _employee("SUPERVISOR")
    res = await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
    assert res.status_code == 200 and res.json()["default_password_set"] is False
    assert "Settings" in res.json()["message"]
    assert (await _web_login(client, emp.tally_id, TEST_DEFAULT_PASSWORD)).status_code == 401

    status = await client.get("/api/v1/settings/default-password", headers=_h(admin))
    assert status.json()["is_set"] is False
    await client.put(
        "/api/v1/settings/default-password",
        headers=_h(admin),
        json={"password": TEST_DEFAULT_PASSWORD},
    )
    assert (await _web_login(client, emp.tally_id, TEST_DEFAULT_PASSWORD)).status_code == 200


async def test_phone_sign_in_never_creates_an_account(client) -> None:
    emp = await _employee("WORKER")
    for pw in (TEST_DEFAULT_PASSWORD, "ChangeMe123!", "anything-else"):
        res = await client.post("/api/v1/mobile/auth/login", json=_phone(emp.tally_id, pw))
        assert res.status_code == 401 and res.json()["code"] == "INVALID_CREDENTIALS"
    assert await _account(emp.tally_id) is None


def _workbook(sheets: dict[str, list[dict[str, str]]]) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
    for name, rows in sheets.items():
        ws = wb[name]
        headers = {ws.cell(4, c).value: c for c in range(2, ws.max_column + 1)}
        for r in range(5, ws.max_row + 1):
            ws.cell(r, 1, value="#")  # drop example rows
        for i, values in enumerate(rows):
            for col in range(1, ws.max_column + 1):
                ws.cell(5 + i, col).value = None
            for key, val in values.items():
                ws.cell(5 + i, headers[key], value=val)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


async def test_imported_accounts_sign_in_with_the_default(client) -> None:
    admin = await _admin()
    async with async_session_factory() as session:
        admin_user, _ = await get_admin_user_and_token(session)
    base = {
        "role": "WORKER",
        "country": "AE",
        "staff_grade_description": "Gardener Helper",
        "join_date": "2024-01-01",
        "accommodation_code": "SELF",
    }
    tallies = [f"DI{uuid4().hex[:6].upper()}" for _ in range(2)]
    content = _workbook(
        {
            "Employees": [
                {**base, "tally_id": t, "name": f"Imported {i}"} for i, t in enumerate(tallies)
            ]
        }
    )
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session, content, "people.xlsx", admin_user.id, selected_sheets=["Employees"]
        )
        await session.commit()
    commit = await client.post(f"/api/v1/imports/{prev.batch_id}/commit", headers=_h(admin))
    assert commit.status_code == 200, commit.text
    assert commit.json()["accounts_on_default_password"] == 2
    assert commit.json()["default_password_set"] is True

    for t in tallies:
        res = await client.post("/api/v1/mobile/auth/login", json=_phone(t, TEST_DEFAULT_PASSWORD))
        assert res.status_code == 200, res.text
        assert res.json()["must_change_password"] is True

    # The one-time hand-out downloads are gone.
    gone = await client.post(f"/api/v1/imports/{prev.batch_id}/first-passwords", headers=_h(admin))
    assert gone.status_code in (404, 405)
