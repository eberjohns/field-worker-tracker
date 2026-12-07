"""put_on_default_password: the primitive behind Admin resets (owner, 7 Dec 2026)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from fw.modules.identity.default_password import put_on_default_password
from fw.modules.identity.models import CompanyDefaultPassword, User, UserSession
from fw.modules.identity.service import hash_password, verify_password


@pytest.mark.asyncio
async def test_reset_puts_the_account_on_the_default_and_signs_out() -> None:
    session = AsyncMock()
    default = CompanyDefaultPassword(
        id=1, credential_hash=hash_password("Company-Default-9"), set_at=datetime.now(UTC)
    )
    session.get.return_value = default
    user = User(
        id=uuid4(),
        employee_id=uuid4(),
        username="WRK001",
        credential_hash="some_old_hash",
        role="WORKER",
        is_active=True,
        must_change_password=False,
        awaiting_first_password=False,
        password_changed_at=datetime.now(UTC) - timedelta(days=30),
        locked_until=datetime.now(UTC) + timedelta(minutes=5),
        failed_attempts=4,
        version=1,
    )
    open_session = UserSession(user_id=user.id, token_hash="h1", expires_at=datetime.now(UTC))
    result = MagicMock()
    result.scalars.return_value.all.return_value = [open_session]
    session.execute.return_value = result

    signed_out = await put_on_default_password(session, user)

    assert user.credential_hash == default.credential_hash
    assert verify_password("Company-Default-9", user.credential_hash)
    assert user.must_change_password is True and user.awaiting_first_password is True
    # The expiry window starts at the reset (19 Nov meeting item 7).
    assert user.password_changed_at is not None
    assert (datetime.now(UTC) - user.password_changed_at).total_seconds() < 60
    assert user.locked_until is None and user.failed_attempts == 0
    assert user.version == 2
    assert open_session.revoked_at is not None and signed_out == 1


@pytest.mark.asyncio
async def test_reset_without_a_default_leaves_an_unusable_password() -> None:
    session = AsyncMock()
    session.get.return_value = None
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    session.execute.return_value = result
    user = User(id=uuid4(), username="WRK002", credential_hash="x", role="WORKER", version=1)

    await put_on_default_password(session, user)

    for guess in ("ChangeMe123!", "", "WRK002"):
        assert not verify_password(guess, user.credential_hash)
    assert user.awaiting_first_password is True
