"""A phone's access token lasts 15 minutes (contract rev 1.5.2, owner 16 Dec 2026).

Before, phone tokens lasted ACCESS_TOKEN_MINUTES (60 by default) like web tokens, while the login
and refresh replies said ``expires_in: 900`` and the contract said 15 minutes. Web tokens keep
ACCESS_TOKEN_MINUTES.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from fw.core.config import get_settings
from fw.core.db import async_session_factory
from fw.main import app
from fw.modules.identity import MOBILE_ACCESS_TOKEN_SECONDS, AuthService, User
from fw.modules.identity.service import hash_password
from fw.modules.org import Employee
from tests.test_batch6_features import db_required

pytestmark = [db_required, pytest.mark.asyncio]

PASSWORD = "Worker-Pass-2026!"


def _lifetime(token: str) -> int:
    payload = jwt.decode(
        token, get_settings().JWT_SECRET, algorithms=["HS256"], options={"verify_exp": False}
    )
    return int(payload["exp"]) - int(payload["iat"])


async def _worker() -> tuple[User, str]:
    tally = f"TL{uuid4().hex[:7]}"
    async with async_session_factory() as session:
        emp = Employee(
            tally_id=tally, name="Token Worker", role="WORKER", country="AE", is_active=True
        )
        session.add(emp)
        await session.flush()
        user = User(
            username=tally,
            credential_hash=hash_password(PASSWORD),
            role="WORKER",
            is_active=True,
            employee_id=emp.id,
            must_change_password=False,
        )
        session.add(user)
        await session.commit()
        return user, tally


async def _login(client: AsyncClient, tally: str) -> dict[str, Any]:
    res = await client.post(
        "/api/v1/mobile/auth/login",
        json={
            "tally_id": tally,
            "password": PASSWORD,
            "device": {"device_identifier": f"phone-{tally}", "platform": "ANDROID"},
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def _clock_back(monkeypatch: pytest.MonkeyPatch, minutes: int) -> None:
    """Tokens issued from now on are issued ``minutes`` ago (the token code's clock only)."""

    class _Earlier(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return datetime.now(tz) - timedelta(minutes=minutes)

    monkeypatch.setattr("fw.modules.identity.service.datetime", _Earlier)


async def test_phone_tokens_last_15_minutes_as_the_replies_say() -> None:
    assert MOBILE_ACCESS_TOKEN_SECONDS == 900
    _user, tally = await _worker()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        login = await _login(client, tally)
        assert login["expires_in"] == 900
        assert _lifetime(login["access_token"]) == 900

        res = await client.post(
            "/api/v1/mobile/auth/refresh", json={"refresh_token": login["refresh_token"]}
        )
        assert res.status_code == 200, res.text
        assert res.json()["expires_in"] == 900
        assert _lifetime(res.json()["access_token"]) == 900


async def test_a_phone_token_issued_16_minutes_ago_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _user, tally = await _worker()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        _clock_back(monkeypatch, 14)
        fresh_enough = (await _login(client, tally))["access_token"]
        _clock_back(monkeypatch, 16)
        too_old = (await _login(client, tally))["access_token"]
        monkeypatch.undo()

        ok = await client.get(
            "/api/v1/mobile/sync/changes",
            params={"cursor": 0},
            headers={"Authorization": f"Bearer {fresh_enough}"},
        )
        assert ok.status_code == 200, ok.text
        # Before: the token lasted 60 minutes, so 16 minutes on it still worked.
        refused = await client.get(
            "/api/v1/mobile/sync/changes",
            params={"cursor": 0},
            headers={"Authorization": f"Bearer {too_old}"},
        )
        assert refused.status_code == 401
        assert refused.json()["code"] == "INVALID_TOKEN"


async def test_web_tokens_keep_access_token_minutes() -> None:
    web = get_settings().ACCESS_TOKEN_MINUTES * 60
    user, _tally = await _worker()
    assert _lifetime(AuthService.create_access_token(user)) == web
    async with async_session_factory() as session:
        raw = await AuthService.start_session(session, user.id, "web", datetime.now(UTC))
        await session.commit()
        _u, access, _new_raw = await AuthService.refresh_tokens(
            session=session, raw_refresh_token=raw
        )
        await session.commit()
    assert _lifetime(access) == web
