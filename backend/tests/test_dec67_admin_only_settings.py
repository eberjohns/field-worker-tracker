"""DEC-67: company settings, public holidays and consent notices are Admin only to change.

Engineers (and every other role) can still read them.
"""

from datetime import date
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from fw.core.db import async_session_factory
from fw.main import app
from tests.test_batch6_features import create_user_with_token, get_admin_user_and_token


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _headers(role: str) -> dict[str, str]:
    async with async_session_factory() as session:
        if role == "ADMIN":
            _, token = await get_admin_user_and_token(session)
        else:
            _, token = await create_user_with_token(session, role)
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["ENGINEER", "SUPERINTENDENT", "SUPERVISOR"])
async def test_non_admin_writes_are_forbidden(role: str) -> None:
    headers = await _headers(role)
    async with _client() as client:
        put = await client.put(
            "/api/v1/settings/stale_device_hours",
            json={"value": 30, "effective_from": "2099-01-01"},
            headers=headers,
        )
        holiday = await client.post(
            "/api/v1/public-holidays",
            json={"holiday_date": "2099-12-02", "name": "Test day", "country": "AE"},
            headers=headers,
        )
        delete = await client.delete(f"/api/v1/public-holidays/{uuid4()}", headers=headers)
        consent = await client.post(
            "/api/v1/consent-policies",
            json={"version": 999, "language": "en", "title": "T", "body": "B"},
            headers=headers,
        )
    assert put.status_code == 403
    assert holiday.status_code == 403
    assert delete.status_code == 403
    assert consent.status_code == 403


@pytest.mark.asyncio
async def test_engineer_can_read() -> None:
    headers = await _headers("ENGINEER")
    async with _client() as client:
        for path in (
            "/api/v1/settings",
            "/api/v1/settings/stale_device_hours/history",
            "/api/v1/public-holidays",
            "/api/v1/consent-policies",
        ):
            res = await client.get(path, headers=headers)
            assert res.status_code == 200, (path, res.text)


@pytest.mark.asyncio
async def test_admin_can_still_write() -> None:
    headers = await _headers("ADMIN")
    day = date(2099, 12, 3).isoformat()
    async with _client() as client:
        put = await client.put(
            "/api/v1/settings/stale_device_hours",
            json={"value": 24, "effective_from": "2099-01-01"},
            headers=headers,
        )
        holiday = await client.post(
            "/api/v1/public-holidays",
            json={"holiday_date": day, "name": "DEC-67 day", "country": "AE"},
            headers=headers,
        )
        assert put.status_code == 200, put.text
        assert holiday.status_code in (200, 201), holiday.text
        removed = await client.delete(
            f"/api/v1/public-holidays/{holiday.json()[0]['id']}", headers=headers
        )
        assert removed.status_code == 204
