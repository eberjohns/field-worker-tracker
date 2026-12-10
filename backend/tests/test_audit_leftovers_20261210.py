"""The 1 Dec audit's leftovers (owner, 9 Dec 2026): H4 (the sync floor at the purge), M5 (upload
limits), M6 (the trail in SQL) and M7 (sessions, statement timeout, audit_logs guard, headers)."""

import io
import zipfile
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError

from fw.core.config import get_settings
from fw.core.db import allow_long_statements, async_session_factory
from fw.core.errors import AppError
from fw.core.uploads import MAX_ROWS_PER_SHEET, MAX_SHEETS, check_workbook
from fw.main import create_app
from fw.modules.archive.service import ArchiveService
from fw.modules.audit import AuditLog
from fw.modules.events.models import MobileEventLog
from fw.modules.identity import AuthService, User, UserSession, hash_password
from fw.modules.identity.service import SESSION_REUSE_GRACE, _hash_token
from fw.modules.org.models import RegisteredDevice
from fw.modules.sync import SyncChange, SyncService
from tests.default_password_helpers import ensure_test_default
from tests.test_batch6_features import db_required
from tests.test_default_password import _admin, _employee, _h

pytestmark = [db_required, pytest.mark.asyncio]


@pytest.fixture
async def client():
    async with async_session_factory() as session:
        await ensure_test_default(session)
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        yield c


async def _user(role: str = "SUPERVISOR") -> User:
    emp = await _employee(role)
    async with async_session_factory() as session:
        user = User(
            employee_id=emp.id,
            username=emp.tally_id,
            credential_hash=hash_password(f"Leftovers-{uuid4().hex[:8]}"),
            role=role,
            must_change_password=False,
        )
        session.add(user)
        await session.commit()
        return user


async def _session_row(raw: str) -> UserSession:
    async with async_session_factory() as session:
        return (
            await session.execute(
                select(UserSession).where(UserSession.token_hash == _hash_token(raw))
            )
        ).scalar_one()


# --- H4: the purge raises the sync floor ---------------------------------------------------------


async def test_purge_raises_the_floor_and_old_cursors_must_resync() -> None:
    """H4: the retention purge sets the floor to the last purged change id, in the same
    transaction; a phone whose cursor is below it gets resync_required (sync contract §8)."""
    emp = await _employee("WORKER")
    old = datetime.now(UTC) - timedelta(days=90)
    async with async_session_factory() as session:
        before = await SyncService.get_sync_cursor_floor(session)
        rows = [
            SyncChange(
                employee_id=emp.id,
                entity_type="DAY_PLAN",
                entity_id=str(uuid4()),
                op="UPSERT",
                payload={},
                created_at=old if n < 2 else datetime.now(UTC),
            )
            for n in range(3)
        ]
        session.add_all(rows)
        await session.commit()
        ids = [r.id for r in rows]
    try:
        async with async_session_factory() as session:
            result = await ArchiveService.run_retention_purge(session)
        assert result.sync_changes_purged >= 2
        async with async_session_factory() as session:
            floor = await SyncService.get_sync_cursor_floor(session)
            assert floor >= ids[1] and floor > before
            assert floor < ids[2]  # the recent change is kept, and it's above the floor
            stale = await SyncService.get_changes(session, emp.id, cursor=ids[0])
            assert stale.resync_required is True
            fresh = await SyncService.get_changes(session, emp.id, cursor=floor)
            assert fresh.resync_required is False
            assert [c.cursor for c in fresh.changes] == [ids[2]]
            # The floor never goes down.
            assert await SyncService.raise_sync_cursor_floor(session, 1) == floor
    finally:
        async with async_session_factory() as session:
            await session.execute(delete(SyncChange).where(SyncChange.employee_id == emp.id))
            await session.commit()


async def test_the_floor_is_not_a_visible_setting(client) -> None:
    """H4: the floor is kept as a setting row by the server; Settings neither lists nor sets it."""
    admin = await _admin()
    async with async_session_factory() as session:
        await SyncService.raise_sync_cursor_floor(session, 1)
        await session.commit()
    listed = await client.get("/api/v1/settings", headers=_h(admin))
    assert listed.status_code == 200
    assert "sync_cursor_floor" not in {s["setting_key"] for s in listed.json()}
    put = await client.put(
        "/api/v1/settings/sync_cursor_floor", json={"value": {"value": 0}}, headers=_h(admin)
    )
    assert put.status_code == 422
    assert put.json()["code"] == "SETTING_INTERNAL"


# --- M5: upload limits -----------------------------------------------------------------------------


def _xlsx(extra: dict[str, bytes] | None = None, sheets: int = 1, rows: int = 10) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        for n in range(1, sheets + 1):
            z.writestr(
                f"xl/worksheets/sheet{n}.xml",
                f'<worksheet><dimension ref="A1:C{rows}"/><sheetData/></worksheet>',
            )
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buffer.getvalue()


def _code(exc: pytest.ExceptionInfo[AppError]) -> tuple[str, int]:
    return exc.value.code, exc.value.status_code


async def test_workbook_checks() -> None:
    """M5: only plain workbooks within the limits reach openpyxl."""
    check_workbook(_xlsx())
    check_workbook(b"grade,basic\nG1,1000\n", allow_csv=True)
    cases = [
        (b"grade,basic\n", {}, ("FILE_NOT_A_WORKBOOK", 422)),
        (b"PK\x03\x04 not really a zip", {}, ("FILE_NOT_A_WORKBOOK", 422)),
        (_xlsx({"xl/vbaProject.bin": b"macro"}), {}, ("FILE_HAS_MACROS", 422)),
        (
            _xlsx({"xl/externalLinks/externalLink1.xml": b"<x/>"}),
            {},
            ("FILE_HAS_EXTERNAL_LINKS", 422),
        ),
        (_xlsx(sheets=MAX_SHEETS + 1), {}, ("FILE_TOO_MANY_SHEETS", 422)),
        (_xlsx(rows=MAX_ROWS_PER_SHEET + 1), {}, ("FILE_TOO_MANY_ROWS", 422)),
        # A zip bomb: 120 MB of zeros packs into about 120 KB.
        (_xlsx({"xl/sharedStrings.xml": b"0" * (120 * 1024 * 1024)}), {}, ("FILE_TOO_LARGE", 413)),
    ]
    for data, kwargs, expected in cases:
        with pytest.raises(AppError) as exc:
            check_workbook(data, **kwargs)
        assert _code(exc) == expected


async def test_upload_endpoints_refuse_large_and_wrong_files(client, monkeypatch) -> None:
    """M5: the master import, the leave and assignment imports and the salary-revision preview
    refuse a body over UPLOAD_MAX_MB (413) and a file that isn't a workbook (422)."""
    admin = await _admin()
    monkeypatch.setattr(get_settings(), "UPLOAD_MAX_MB", 1)
    big = b"x" * (1024 * 1024 + 70 * 1024)
    for url in (
        "/api/v1/imports",
        "/api/v1/leave-requests/import",
        "/api/v1/salary-revisions/preview-file",
    ):
        too_big = await client.post(url, content=big, headers=_h(admin))
        assert too_big.status_code == 413, (url, too_big.text)
        assert too_big.json()["code"] == "FILE_TOO_LARGE"
    for url in ("/api/v1/imports", "/api/v1/leave-requests/import"):
        wrong = await client.post(url, content=b"name,date\nA,2026-01-01\n", headers=_h(admin))
        assert wrong.status_code == 422, (url, wrong.text)
        assert wrong.json()["code"] == "FILE_NOT_A_WORKBOOK"


# --- M6: the trail in SQL ----------------------------------------------------------------------


async def test_trail_keeps_exactly_the_local_day(client) -> None:
    """M6: the trail is selected on the local day's UTC bounds. In Dubai (UTC+4) 11 March runs
    from 10 March 20:00 UTC to 11 March 19:59:59 UTC; events either side are left out."""
    admin = await _admin()
    emp = await _employee("WORKER")
    stamps = [
        datetime(2031, 3, 10, 19, 59, 59, tzinfo=UTC),  # 10 March, 23:59:59 in Dubai
        datetime(2031, 3, 10, 20, 0, tzinfo=UTC),  # 11 March, 00:00
        datetime(2031, 3, 11, 19, 59, 59, tzinfo=UTC),  # 11 March, 23:59:59
        datetime(2031, 3, 11, 20, 0, tzinfo=UTC),  # 12 March, 00:00
        datetime(2029, 1, 1, 8, 0, tzinfo=UTC),  # long ago
    ]
    async with async_session_factory() as session:
        device = RegisteredDevice(
            employee_id=emp.id, device_identifier=f"m6-{emp.tally_id}", platform="ANDROID"
        )
        session.add(device)
        await session.flush()
        for at in stamps:
            session.add(
                MobileEventLog(
                    event_id=uuid4(),
                    employee_id=emp.id,
                    device_id=device.id,
                    event_type="LOCATION",
                    event_timestamp_utc=at,
                    server_received_at=at,
                    latitude=25.2,
                    longitude=55.27,
                    processing_status="ENRICHED",
                )
            )
        await session.commit()
    day = await client.get(f"/api/v1/live/trail/{emp.id}?date=2031-03-11", headers=_h(admin))
    assert day.status_code == 200, day.text
    got = [p["event_timestamp_utc"] for p in day.json()]
    assert got == [stamps[1].isoformat(), stamps[2].isoformat()]


# --- M7: sessions ---------------------------------------------------------------------------------


async def test_a_refresh_stays_in_its_family_and_reuse_ends_it(monkeypatch) -> None:
    """M7: a refresh keeps the sign-in's family; a rotated token used again after the grace
    window revokes every token of the family and is audited; within the window it is only
    refused."""
    user = await _user()
    async with async_session_factory() as session:
        first = await AuthService.start_session(session, user.id, "web")
        await session.commit()
    async with async_session_factory() as session:
        _, _, second = await AuthService.refresh_tokens(session, first)
        await session.commit()
    a, b = await _session_row(first), await _session_row(second)
    assert a.family_id == b.family_id and a.family_started_at == b.family_started_at
    assert a.revoked_at is not None and b.revoked_at is None and b.client == "web"

    # Within the grace window (two tabs at once): refused, nothing revoked.
    async with async_session_factory() as session:
        with pytest.raises(AppError) as exc:
            await AuthService.refresh_tokens(session, first)
        await session.rollback()
    assert exc.value.status_code == 401
    assert (await _session_row(second)).revoked_at is None

    # Later: the copy ends the whole sign-in, and the entry stays after the 401.
    async with async_session_factory() as session:
        row = await session.get(UserSession, a.id)
        assert row is not None
        row.revoked_at = datetime.now(UTC) - SESSION_REUSE_GRACE - timedelta(seconds=5)
        await session.commit()
    async with async_session_factory() as session:
        with pytest.raises(AppError) as exc:
            await AuthService.refresh_tokens(session, first, audit=_record_audit(session))
        await session.rollback()  # what the request does with the error: the revoke stays
    assert exc.value.status_code == 401
    assert (await _session_row(second)).revoked_at is not None
    async with async_session_factory() as session:
        entries = await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "SESSION_TOKEN_REUSED", AuditLog.entity_id == str(user.id))
        )
    assert entries == 1


def _record_audit(session):
    from fw.modules.audit import user_audit_hook

    return user_audit_hook(session)


async def test_a_sign_in_ends_at_its_absolute_limit() -> None:
    """M7: tokens never outlive the family's limit (30 days on the web, 90 on a phone); past
    it, a refresh is refused even with a fresh token."""
    settings = get_settings()
    user = await _user()
    async with async_session_factory() as session:
        web = await AuthService.start_session(session, user.id, "web")
        phone = await AuthService.start_session(session, user.id, "mobile")
        await session.commit()
    web_row, phone_row = await _session_row(web), await _session_row(phone)
    assert phone_row.client == "mobile"
    assert web_row.expires_at <= web_row.family_started_at + timedelta(
        days=settings.SESSION_MAX_DAYS_WEB
    )

    # A web sign-in 29.5 days old: the next token expires at day 30, not 30 days later.
    async with async_session_factory() as session:
        row = await session.get(UserSession, web_row.id)
        assert row is not None
        row.family_started_at = datetime.now(UTC) - timedelta(days=29, hours=12)
        await session.commit()
    async with async_session_factory() as session:
        _, _, newer = await AuthService.refresh_tokens(session, web)
        await session.commit()
    newer_row = await _session_row(newer)
    assert newer_row.expires_at <= newer_row.family_started_at + timedelta(days=30)
    assert newer_row.expires_at < datetime.now(UTC) + timedelta(days=1)

    # Past the limit: refused.
    async with async_session_factory() as session:
        row = await session.get(UserSession, newer_row.id)
        assert row is not None
        row.family_started_at = datetime.now(UTC) - timedelta(days=31)
        await session.commit()
    async with async_session_factory() as session:
        with pytest.raises(AppError) as exc:
            await AuthService.refresh_tokens(session, newer)
    assert exc.value.status_code == 401

    # The phone's 90 days: still fine at day 31.
    async with async_session_factory() as session:
        row = await session.get(UserSession, phone_row.id)
        assert row is not None
        row.family_started_at = datetime.now(UTC) - timedelta(days=31)
        await session.commit()
    async with async_session_factory() as session:
        _, _, phone_next = await AuthService.refresh_tokens(session, phone)
        await session.commit()
    assert (await _session_row(phone_next)).client == "mobile"


# --- M7: the database -------------------------------------------------------------------------


async def test_statement_timeout_on_app_connections() -> None:
    """M7: app connections stop a statement after 30 s; the archive jobs lift it for their own
    transaction only."""
    async with async_session_factory() as session:
        assert await session.scalar(text("SHOW statement_timeout")) == "30s"
        await allow_long_statements(session)
        assert await session.scalar(text("SHOW statement_timeout")) == "15min"
        await session.rollback()
        assert await session.scalar(text("SHOW statement_timeout")) == "30s"


async def test_audit_logs_are_append_only() -> None:
    """M7: UPDATE, DELETE and TRUNCATE on audit_logs are refused in the database; the
    administrative bypass (Clear Database, clean-up) still works."""
    async with async_session_factory() as session:
        entry = AuditLog(action="TEST_APPEND_ONLY", entity_type="test", entity_id=uuid4().hex)
        session.add(entry)
        await session.commit()
        entry_id = entry.id
    for statement, refusal in (
        (f"UPDATE audit_logs SET reason = 'changed' WHERE id = {entry_id}", "append-only"),
        (f"DELETE FROM audit_logs WHERE id = {entry_id}", "append-only"),
        # The app role has no TRUNCATE right at all; the trigger also stops the owner.
        ("TRUNCATE audit_logs", "append-only|permission denied"),
    ):
        async with async_session_factory() as session:
            with pytest.raises(DBAPIError, match=refusal):
                await session.execute(text(statement))
            await session.rollback()
    async with async_session_factory() as session:
        assert await session.get(AuditLog, entry_id) is not None
        await session.execute(text("SET LOCAL fwt.bypass_immutability = 'on'"))
        await session.execute(delete(AuditLog).where(AuditLog.id == entry_id))
        await session.commit()
    async with async_session_factory() as session:
        assert await session.get(AuditLog, entry_id) is None


# --- M7: headers -----------------------------------------------------------------------------------


async def test_api_responses_carry_security_headers(client) -> None:
    """M7: every API response has the security headers (Render has no proxy in front); HSTS only
    over HTTPS; FastAPI's docs page keeps working without the API's CSP."""
    plain = await client.get("/health/liveness")
    assert plain.headers["x-content-type-options"] == "nosniff"
    assert plain.headers["x-frame-options"] == "DENY"
    assert plain.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert plain.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert "strict-transport-security" not in plain.headers

    https = await client.get("/health/liveness", headers={"X-Forwarded-Proto": "https"})
    assert https.headers["strict-transport-security"].startswith("max-age=31536000")

    refused = await client.get("/api/v1/settings")  # 401: error responses too
    assert refused.headers["x-content-type-options"] == "nosniff"

    docs = await client.get("/docs")
    assert docs.status_code == 200
    assert "content-security-policy" not in docs.headers
    assert docs.headers["x-frame-options"] == "DENY"
