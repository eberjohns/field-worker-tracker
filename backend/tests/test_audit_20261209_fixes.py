"""Audit 2026-12-09 fixes: M1 (the phone reads the default password's expiry setting), M3
(Clear Database refused in production, owner O8) and L2 (each worker's own country's day)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from fw.core.config import get_settings
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.events.models import MobileEventLog
from fw.modules.identity import User
from fw.modules.org.models import RegisteredDevice
from fw.modules.settings.models import CompanySettingValue
from tests.default_password_helpers import TEST_DEFAULT_PASSWORD, ensure_test_default
from tests.test_batch6_features import db_required
from tests.test_default_password import _admin, _employee, _h, _phone

pytestmark = [db_required, pytest.mark.asyncio]


@pytest.fixture
async def client():
    async with async_session_factory() as session:
        await ensure_test_default(session)
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        yield c


async def _age_password(tally_id: str, days: int) -> None:
    async with async_session_factory() as session:
        user = (await session.execute(select(User).where(User.username == tally_id))).scalar_one()
        user.password_changed_at = datetime.now(UTC) - timedelta(days=days)
        user.locked_until = None
        await session.commit()


async def test_phone_login_reads_the_default_password_expiry_setting(client) -> None:
    """M1: with 30 days set, a worker on the default password signs in on the phone on day 10
    (the phone used a fixed 7 days) and is locked after day 30, as on the web."""
    admin = await _admin()
    emp = await _employee("WORKER")
    await client.post(f"/api/v1/employees/{emp.id}/reset-password", headers=_h(admin))
    async with async_session_factory() as session:
        row = CompanySettingValue(
            setting_key="default_password_max_days",
            value=30,
            unit="days",
            effective_from=datetime.now(UTC).date(),
        )
        session.add(row)
        await session.commit()
        row_id = row.id
    try:
        await _age_password(emp.tally_id, 10)
        ok = await client.post(
            "/api/v1/mobile/auth/login", json=_phone(emp.tally_id, TEST_DEFAULT_PASSWORD)
        )
        assert ok.status_code == 200, ok.text

        await _age_password(emp.tally_id, 31)
        late = await client.post(
            "/api/v1/mobile/auth/login", json=_phone(emp.tally_id, TEST_DEFAULT_PASSWORD)
        )
        assert late.status_code == 403, late.text
        assert late.json()["reason"] == "DEFAULT_PASSWORD_EXPIRED"
        assert "default password" in late.json()["detail"]
    finally:
        async with async_session_factory() as session:
            stored = await session.get(CompanySettingValue, row_id)
            if stored is not None:
                await session.delete(stored)
            await session.commit()


async def test_clear_database_is_refused_in_production(client, monkeypatch) -> None:
    """M3 / O8: the API refuses (403 RESET_DISABLED) before anything else, and says the tab is
    not offered; local and staging keep it."""
    admin = await _admin()
    status = await client.get("/api/v1/settings/reset-database", headers=_h(admin))
    assert status.status_code == 200
    assert status.json() == {"allowed": True, "environment": get_settings().APP_ENV}

    monkeypatch.setattr(get_settings(), "APP_ENV", "production")
    status = await client.get("/api/v1/settings/reset-database", headers=_h(admin))
    assert status.json() == {"allowed": False, "environment": "production"}
    refused = await client.post(
        "/api/v1/settings/reset-database",
        headers=_h(admin),
        json={"confirmation_text": "RESET", "admin_password": "not-checked"},
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "RESET_DISABLED"


async def test_trail_uses_the_workers_own_country_day(client) -> None:
    """L2: 20:30 UTC on 10 March is 23:30 in Riyadh (10 March) but 00:30 in Dubai (11 March).
    An SA worker's event belongs to 10 March, on the trail and in its day list."""
    admin = await _admin()
    emp = await _employee("WORKER")
    at = datetime(2031, 3, 10, 20, 30, tzinfo=UTC)
    async with async_session_factory() as session:
        worker = await session.get(type(emp), emp.id)
        assert worker is not None
        worker.country = "SA"
        device = RegisteredDevice(
            employee_id=emp.id, device_identifier=f"l2-{emp.tally_id}", platform="ANDROID"
        )
        session.add(device)
        await session.flush()
        session.add(
            MobileEventLog(
                event_id=uuid4(),
                employee_id=emp.id,
                device_id=device.id,
                event_type="LOCATION",
                event_timestamp_utc=at,
                server_received_at=at,
                latitude=24.7136,
                longitude=46.6753,
                processing_status="ENRICHED",
            )
        )
        await session.commit()

    day = await client.get(f"/api/v1/live/trail/{emp.id}?date=2031-03-10", headers=_h(admin))
    assert day.status_code == 200, day.text
    assert len(day.json()) == 1
    next_day = await client.get(f"/api/v1/live/trail/{emp.id}?date=2031-03-11", headers=_h(admin))
    assert next_day.json() == []
    days = await client.get(f"/api/v1/live/trail/{emp.id}/days?month=2031-03", headers=_h(admin))
    assert days.json()["dates"] == ["2031-03-10"]
