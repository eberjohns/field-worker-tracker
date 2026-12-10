"""The tests' standalone Admin account.

``UserService.get_or_create_system_admin`` had no caller outside the tests and would have created
an ADMIN001 account with a known password and no forced change (audit 2026-12-09 L4), so it lives
here now."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.identity.models import User
from fw.modules.identity.service import hash_password


async def get_or_create_system_admin(session: AsyncSession, password: str | None = None) -> User:
    """The first Admin account (creating ADMIN001 when there is none), active and unlocked."""
    admin = (
        (await session.execute(select(User).where(User.role == "ADMIN").order_by(User.created_at)))
        .scalars()
        .first()
    )
    now = datetime.now(UTC)
    if admin is None:
        admin = User(
            employee_id=None,
            username="ADMIN001",
            credential_hash=hash_password(password or "ChangeMe123!"),
            role="ADMIN",
            is_active=True,
            must_change_password=False,
            password_changed_at=now,
        )
        session.add(admin)
        await session.flush()
        return admin
    if password is not None:
        admin.credential_hash = hash_password(password)
        admin.password_changed_at = now
    admin.is_active = True
    admin.must_change_password = False
    admin.locked_until = None
    admin.failed_attempts = 0
    admin.last_failed_login_at = None
    await session.flush()
    return admin
