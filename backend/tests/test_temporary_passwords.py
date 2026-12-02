"""Per-account one-time temporary passwords (owner, 2 Dec 2026).

Reset and new accounts show the password once; nothing returns it again; the first sign-in
forces a change; it expires after ``default_password_max_days``; imports and crews hand out
first passwords once, as a ZIP (PDF slips + CSV); phones no longer create accounts.
"""

import csv
import io
import zipfile
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.audit.models import AuditLog
from fw.modules.identity import User, verify_password
from fw.modules.imports import generate_import_template_bytes
from fw.modules.imports.service import ImportService
from fw.modules.org import Employee, EmployeeReportingLine
from tests.test_batch6_features import db_required, get_admin_user_and_token

pytestmark = [db_required, pytest.mark.asyncio]

OLD_DEFAULTS = ("ChangeMe123!", "Welcome123!", "Welcome@123")


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        yield c


async def _admin() -> str:
    async with async_session_factory() as session:
        _, token = await get_admin_user_and_token(session)
        return token


async def _employee(role: str = "WORKER", name: str | None = None) -> Employee:
    async with async_session_factory() as session:
        emp = Employee(
            tally_id=f"TP{uuid4().hex[:7].upper()}",
            name=name or f"Temp {role.title()} {uuid4().hex[:4]}",
            role=role,
            country="AE",
            is_active=True,
            staff_grade_description="Gardener",
        )
        session.add(emp)
        await session.commit()
        return emp


async def _link(employee: Employee, manager: Employee) -> None:
    async with async_session_factory() as session:
        session.add(
            EmployeeReportingLine(
                employee_id=employee.id, manager_id=manager.id, relationship="SUPERVISOR"
            )
        )
        await session.commit()


def _phone(tally_id: str, password: str) -> dict:
    return {
        "tally_id": tally_id,
        "password": password,
        "device": {
            "device_identifier": f"tp-{uuid4().hex[:8]}",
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


def _unzip(content: bytes) -> tuple[bytes, list[dict[str, str]]]:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = zf.namelist()
        pdf = zf.read(next(n for n in names if n.endswith(".pdf")))
        text = zf.read(next(n for n in names if n.endswith(".csv"))).decode("utf-8-sig")
    return pdf, list(csv.DictReader(io.StringIO(text)))


# --- Reset: shown once, never again ----------------------------------------------------------


async def test_reset_shows_the_password_once_and_nothing_returns_it_again(client) -> None:
    admin = await _admin()
    emp = await _employee("SUPERVISOR")

    res = await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
    assert res.status_code == 200, res.text
    assert res.headers["cache-control"] == "no-store"
    body = res.json()
    password = body["temporary_password"]
    assert body["username"] == emp.tally_id and body["must_change_password"] is True
    assert len(password) == 14 and password not in OLD_DEFAULTS
    expires = datetime.fromisoformat(body["expires_at"])
    assert timedelta(days=6, hours=23) < expires - datetime.now(UTC) <= timedelta(days=7)

    # Stored only as a hash.
    user = await _account(emp.tally_id)
    assert user is not None and password not in user.credential_hash
    assert verify_password(password, user.credential_hash)

    # No read returns it: the employee, the user list, the audit log.
    for path in (
        f"/api/v1/employees/{emp.id}",
        "/api/v1/users?limit=1000",
        "/api/v1/audit-logs?limit=200",
    ):
        r = await client.get(path, headers=_h(admin))
        assert r.status_code == 200, (path, r.text)
        assert password not in r.text, path
    async with async_session_factory() as session:
        log = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.action == "RESET_PASSWORD", AuditLog.entity_id == str(emp.id))
                    .order_by(AuditLog.id.desc())
                )
            )
            .scalars()
            .first()
        )
        assert log is not None and log.diff["temporary_password_issued"] is True
        assert password not in str(log.diff)

    # A second request can't fetch it: it issues a new one, and the first stops working.
    again = await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
    second = again.json()["temporary_password"]
    assert second != password
    old_login = await client.post(
        "/api/v1/auth/login", json={"username": emp.tally_id, "password": password}
    )
    assert old_login.status_code == 401


async def test_user_reset_and_new_employee_return_a_password_once(client) -> None:
    admin = await _admin()
    emp = await _employee("SUPERVISOR")
    first = await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
    user_id = (await _account(emp.tally_id)).id  # type: ignore[union-attr]
    res = await client.post(f"/api/v1/users/{user_id}/reset-password", headers=_h(admin))
    assert res.status_code == 200, res.text
    assert res.headers["cache-control"] == "no-store"
    assert res.json()["temporary_password"] not in ("", first.json()["temporary_password"])

    tally = f"TN{uuid4().hex[:6].upper()}"
    created = await client.post(
        "/api/v1/employees",
        headers=_h(admin),
        json={
            "tally_id": tally,
            "name": "New Hire",
            "role": "WORKER",
            "country": "AE",
            "staff_grade_description": "Gardener Helper",
        },
    )
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "no-store"
    pw = created.json()["temporary_password"]
    assert created.json()["username"] == tally
    phone = await client.post("/api/v1/mobile/auth/login", json=_phone(tally, pw))
    assert phone.status_code == 200, phone.text
    assert phone.json()["must_change_password"] is True
    again = await client.get(f"/api/v1/employees/{created.json()['id']}", headers=_h(admin))
    assert pw not in again.text

    # The Admin account isn't reset here (runbook 11 has the server tool).
    async with async_session_factory() as session:
        admin_user, _ = await get_admin_user_and_token(session)
    refused = await client.post(f"/api/v1/users/{admin_user.id}/reset-password", headers=_h(admin))
    assert refused.status_code == 422


# --- First sign-in and expiry ----------------------------------------------------------------


async def test_first_sign_in_forces_a_change_on_web_and_phone(client) -> None:
    admin = await _admin()
    sup = await _employee("SUPERVISOR")
    res = await client.post(f"/api/v1/employees/{sup.id}/reset-password", headers=_h(admin))
    temp = res.json()["temporary_password"]

    login = await client.post(
        "/api/v1/auth/login", json={"username": sup.tally_id, "password": temp}
    )
    assert login.status_code == 200, login.text
    assert login.json()["must_change_password"] is True
    token = login.json()["access_token"]
    blocked = await client.get("/api/v1/employees", headers=_h(token))
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "PASSWORD_CHANGE_REQUIRED"
    same = await client.post(
        "/api/v1/auth/change-password",
        headers=_h(token),
        json={"current_password": temp, "new_password": temp},
    )
    assert same.status_code == 400, same.text
    assert same.json()["code"] == "CANNOT_REUSE_DEFAULT_PASSWORD"
    short = await client.post(
        "/api/v1/auth/change-password",
        headers=_h(token),
        json={"current_password": temp, "new_password": "short"},
    )
    assert short.status_code == 400 and short.json()["code"] == "PASSWORD_TOO_SHORT"
    changed = await client.post(
        "/api/v1/auth/change-password",
        headers=_h(token),
        json={"current_password": temp, "new_password": "My-Own-Password-1"},
    )
    assert changed.status_code == 200, changed.text
    assert (await client.get("/api/v1/employees", headers=_h(token))).status_code == 200

    # Phone: the same rules (the app shows its first-login dialog on must_change_password).
    worker = await _employee("WORKER")
    res = await client.post(f"/api/v1/employees/{worker.id}/reset-password", headers=_h(admin))
    temp = res.json()["temporary_password"]
    phone = await client.post("/api/v1/mobile/auth/login", json=_phone(worker.tally_id, temp))
    assert phone.status_code == 200 and phone.json()["must_change_password"] is True
    ptoken = phone.json()["access_token"]
    reuse = await client.post(
        "/api/v1/mobile/auth/change-password",
        headers=_h(ptoken),
        json={"old_password": temp, "new_password": temp},
    )
    assert reuse.status_code == 400 and reuse.json()["code"] == "CANNOT_REUSE_DEFAULT_PASSWORD"
    ok = await client.post(
        "/api/v1/mobile/auth/change-password",
        headers=_h(ptoken),
        json={"old_password": temp, "new_password": "Worker-Own-Pass-1"},
    )
    assert ok.status_code == 200, ok.text


async def test_temporary_password_expires_after_seven_days(client) -> None:
    admin = await _admin()
    for role, path in (
        ("SUPERVISOR", "/api/v1/auth/login"),
        ("WORKER", "/api/v1/mobile/auth/login"),
    ):
        emp = await _employee(role)
        res = await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
        temp = res.json()["temporary_password"]
        async with async_session_factory() as session:
            user = (
                await session.execute(select(User).where(User.username == emp.tally_id))
            ).scalar_one()
            user.password_changed_at = datetime.now(UTC) - timedelta(days=7, minutes=5)
            await session.commit()
        payload = (
            {"username": emp.tally_id, "password": temp}
            if role == "SUPERVISOR"
            else _phone(emp.tally_id, temp)
        )
        late = await client.post(path, json=payload)
        assert late.status_code == 403, (role, late.text)
        assert late.json()["code"] == "ACCOUNT_LOCKED"
        assert late.json()["reason"] == "DEFAULT_PASSWORD_EXPIRED"

        # Admin issues a new one: it works again, with a fresh 7 days.
        res = await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
        fresh = res.json()["temporary_password"]
        payload = (
            {"username": emp.tally_id, "password": fresh}
            if role == "SUPERVISOR"
            else _phone(emp.tally_id, fresh)
        )
        assert (await client.post(path, json=payload)).status_code == 200


# --- Phones no longer create accounts --------------------------------------------------------


async def test_phone_sign_in_never_creates_an_account(client) -> None:
    emp = await _employee("WORKER")
    for pw in (*OLD_DEFAULTS, "anything-else"):
        res = await client.post("/api/v1/mobile/auth/login", json=_phone(emp.tally_id, pw))
        assert res.status_code == 401 and res.json()["code"] == "INVALID_CREDENTIALS"
    assert await _account(emp.tally_id) is None


# --- Crew hand-out ---------------------------------------------------------------------------


async def test_crew_first_passwords_download_once(client) -> None:
    admin = await _admin()
    sup = await _employee("SUPERVISOR", name="Crew Boss")
    newcomer = await _employee("WORKER", name="Crew Newcomer")
    settled = await _employee("WORKER", name="Crew Settled")
    for e in (newcomer, settled):
        await _link(e, sup)
    # ``settled`` already chose a password: left alone.
    res = await client.post(f"/api/v1/employees/{settled.id}/reset-password", headers=_h(admin))
    assert res.status_code == 200, res.text
    async with async_session_factory() as session:
        u = (
            await session.execute(select(User).where(User.username == settled.tally_id))
        ).scalar_one()
        u.must_change_password = False
        await session.commit()
    settled_hash = u.credential_hash

    dl = await client.post(
        "/api/v1/employees/first-passwords", headers=_h(admin), json={"manager_id": str(sup.id)}
    )
    assert dl.status_code == 200, dl.text
    assert dl.headers["content-type"] == "application/zip"
    assert dl.headers["cache-control"] == "no-store"
    pdf, rows = _unzip(dl.content)
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert b"Crew Newcomer" in pdf and b"Hand out: Crew Boss" in pdf and b"cut here" in pdf
    assert [r["tally_id"] for r in rows] == [newcomer.tally_id]
    row = rows[0]
    assert row["hand_out_by_tally_id"] == sup.tally_id and row["name"] == "Crew Newcomer"
    assert date.fromisoformat(row["valid_until"]) >= date.today() + timedelta(days=6)
    phone = await client.post(
        "/api/v1/mobile/auth/login", json=_phone(newcomer.tally_id, row["temporary_password"])
    )
    assert phone.status_code == 200 and phone.json()["must_change_password"] is True
    assert (await _account(settled.tally_id)).credential_hash == settled_hash  # type: ignore[union-attr]

    # Gone after download.
    again = await client.post(
        "/api/v1/employees/first-passwords", headers=_h(admin), json={"manager_id": str(sup.id)}
    )
    assert again.status_code == 409 and again.json()["code"] == "NO_ACCOUNTS_AWAITING"
    async with async_session_factory() as session:
        log = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(
                        AuditLog.action == "FIRST_PASSWORDS_ISSUED",
                        AuditLog.entity_id == str(sup.id),
                    )
                    .order_by(AuditLog.id.desc())
                )
            )
            .scalars()
            .first()
        )
        assert log is not None and log.diff["tally_ids"] == [newcomer.tally_id]
        assert row["temporary_password"] not in str(log.diff)


# --- Import hand-out -------------------------------------------------------------------------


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


async def test_import_accounts_wait_for_a_one_time_download(client) -> None:
    admin = await _admin()
    async with async_session_factory() as session:
        admin_user, _ = await get_admin_user_and_token(session)
    sup = await _employee("SUPERVISOR", name="Import Boss")
    base = {"role": "WORKER", "country": "AE", "staff_grade_description": "Gardener Helper"}
    tallies = [f"TI{uuid4().hex[:6].upper()}" for _ in range(2)]
    content = _workbook(
        {
            "Employees": [
                {**base, "tally_id": t, "name": f"Imported {i}"} for i, t in enumerate(tallies)
            ],
            "Employee_Reporting": [
                {
                    "employee_tally_id": t,
                    "manager_tally_id": sup.tally_id,
                    "relationship": "SUPERVISOR",
                }
                for t in tallies
            ],
            "Company_Settings": [
                {
                    "setting_key": "default_password",
                    "value": "Dummy-Old-Default-1",
                    "effective_from": "2026-01-01",
                }
            ],
        }
    )
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session,
            content,
            "people.xlsx",
            admin_user.id,
            selected_sheets=["Employees", "Employee_Reporting", "Company_Settings"],
        )
        await session.commit()
    preview = await client.get(f"/api/v1/imports/{prev.batch_id}/preview", headers=_h(admin))
    assert preview.status_code == 200, preview.text
    assert "Dummy-Old-Default-1" not in preview.text  # the retired value is never stored

    commit = await client.post(f"/api/v1/imports/{prev.batch_id}/commit", headers=_h(admin))
    assert commit.status_code == 200, commit.text
    assert commit.json()["accounts_awaiting_first_password"] == 2

    # Accounts exist but nobody can sign in before the download.
    for t in tallies:
        user = await _account(t)
        assert user is not None and user.awaiting_first_password and user.role == "WORKER"
        res = await client.post("/api/v1/mobile/auth/login", json=_phone(t, "ChangeMe123!"))
        assert res.status_code == 401

    dl = await client.post(f"/api/v1/imports/{prev.batch_id}/first-passwords", headers=_h(admin))
    assert dl.status_code == 200, dl.text
    pdf, rows = _unzip(dl.content)
    assert sorted(r["tally_id"] for r in rows) == sorted(tallies)
    assert {r["hand_out_by_tally_id"] for r in rows} == {sup.tally_id}
    assert len({r["temporary_password"] for r in rows}) == 2  # one per account
    assert b"Hand out: Import Boss" in pdf
    for r in rows:
        res = await client.post(
            "/api/v1/mobile/auth/login", json=_phone(r["tally_id"], r["temporary_password"])
        )
        assert res.status_code == 200, res.text
        assert res.json()["must_change_password"] is True

    again = await client.post(f"/api/v1/imports/{prev.batch_id}/first-passwords", headers=_h(admin))
    assert again.status_code == 409 and again.json()["code"] == "NO_ACCOUNTS_AWAITING"
    commit_again = await client.post(f"/api/v1/imports/{prev.batch_id}/commit", headers=_h(admin))
    assert commit_again.json()["accounts_awaiting_first_password"] == 0

    settings = await client.get("/api/v1/settings", headers=_h(admin))
    assert 'default_password"' not in settings.text and "Dummy-Old-Default-1" not in settings.text
