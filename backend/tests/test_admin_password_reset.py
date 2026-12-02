"""issue_temporary_password: the primitive behind Admin resets and new accounts (2 Dec 2026)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from fw.modules.identity.models import User, UserSession
from fw.modules.identity.service import verify_password
from fw.modules.identity.temporary_passwords import (
    generate_temporary_password,
    issue_temporary_password,
)
from fw.rules.password import validate_password_strength


@pytest.mark.asyncio
async def test_issue_sets_a_fresh_temporary_password_and_signs_out() -> None:
    session = AsyncMock()
    user = User(
        id=uuid4(),
        employee_id=uuid4(),
        username="WRK001",
        credential_hash="some_old_hash",
        role="WORKER",
        is_active=True,
        must_change_password=False,
        awaiting_first_password=True,
        password_changed_at=datetime.now(UTC) - timedelta(days=30),
        locked_until=datetime.now(UTC) + timedelta(minutes=5),
        failed_attempts=4,
        version=1,
    )
    open_session = UserSession(user_id=user.id, token_hash="h1", expires_at=datetime.now(UTC))
    result = MagicMock()
    result.scalars.return_value.all.return_value = [open_session]
    session.execute.return_value = result

    issued = await issue_temporary_password(session, user)

    assert verify_password(issued.password, user.credential_hash)
    assert user.must_change_password is True
    assert user.awaiting_first_password is False
    # The expiry window starts when the password is issued (19 Nov meeting item 7).
    assert user.password_changed_at == issued.issued_at
    assert (datetime.now(UTC) - issued.issued_at).total_seconds() < 60
    assert user.locked_until is None and user.failed_attempts == 0
    assert user.version == 2
    assert open_session.revoked_at is not None and issued.sessions_signed_out == 1


def test_generated_passwords_are_random_readable_and_strong() -> None:
    seen = {generate_temporary_password() for _ in range(200)}
    assert len(seen) == 200
    for pw in seen:
        assert len(pw) == 14 and pw.count("-") == 2
        assert not set(pw) & set("0O1lI")
        assert any(c.isupper() for c in pw) and any(c.islower() for c in pw)
        assert any(c.isdigit() for c in pw)
        validate_password_strength(pw)
