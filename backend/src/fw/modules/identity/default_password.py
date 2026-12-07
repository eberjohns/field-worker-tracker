"""The company default password (owner, 7 Dec 2026; replaces DEC-72's per-account passwords).

- One password for the whole company, set by the Admin in Settings. Only its hash is stored
  (``company_default_password``); no API returns it and nothing logs it.
- An account **on the default** (``users.awaiting_first_password``) has never chosen its own
  password: new employees, imported accounts and Admin resets. Its ``credential_hash`` is a copy
  of the default's hash, so every sign-in path (web, phone) works unchanged.
- It must be changed at the first sign-in (``must_change_password``) and can't be changed back to
  the default. It expires after ``default_password_max_days`` from when it was given (the
  existing lock rule, DEC-53/DEC-66).
- Changing the default moves every account still on it to the new one and restarts their window.
- Until a default is set, accounts on it can't sign in (their hash is of a random secret).
"""

from __future__ import annotations

import asyncio
import secrets
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.identity.models import CompanyDefaultPassword, User, UserSession
from fw.modules.identity.service import hash_password, verify_password
from fw.rules.password import validate_password_strength


def unusable_password_hash() -> str:
    """The hash of a random secret nobody keeps: an account that can't sign in yet."""
    return hash_password(secrets.token_urlsafe(32))


async def get_default_password(session: AsyncSession) -> CompanyDefaultPassword | None:
    return await session.get(CompanyDefaultPassword, 1)


async def default_credential_hash(session: AsyncSession) -> str | None:
    row = await get_default_password(session)
    return row.credential_hash if row else None


async def is_default_password(session: AsyncSession, plain: str) -> bool:
    """Whether ``plain`` is the company default (so it can't become someone's own password)."""
    h = await default_credential_hash(session)
    return bool(h) and await asyncio.to_thread(verify_password, plain, h or "")


async def set_default_password(
    session: AsyncSession, plain: str, *, actor_user_id: UUID | None, now: datetime | None = None
) -> int:
    """Set the company default and move every account still on it. Returns how many moved.

    Raises ``PasswordPolicyViolation`` when the password is too weak.
    """
    validate_password_strength(plain)
    now = now or datetime.now(UTC)
    new_hash = await asyncio.to_thread(hash_password, plain)
    row = await get_default_password(session)
    if row is None:
        session.add(
            CompanyDefaultPassword(
                id=1, credential_hash=new_hash, set_at=now, set_by_user_id=actor_user_id
            )
        )
    else:
        row.credential_hash = new_hash
        row.set_at = now
        row.set_by_user_id = actor_user_id
    moved = await session.execute(
        update(User)
        .where(User.awaiting_first_password.is_(True), User.role != "ADMIN")
        .values(
            credential_hash=new_hash,
            password_changed_at=now,
            must_change_password=True,
            version=User.version + 1,
        )
    )
    await session.flush()
    return int(getattr(moved, "rowcount", 0) or 0)


async def put_on_default_password(
    session: AsyncSession, user: User, *, now: datetime | None = None
) -> int:
    """Put ``user`` back on the company default (an Admin reset). Returns the sessions signed out.

    Forces a change at the next sign-in, restarts the expiry window and clears any lock.
    """
    now = now or datetime.now(UTC)
    user.credential_hash = (await default_credential_hash(session)) or unusable_password_hash()
    user.awaiting_first_password = True
    user.must_change_password = True
    user.password_changed_at = now
    user.locked_until = None
    user.failed_attempts = 0
    user.last_failed_login_at = None
    user.version += 1
    open_sessions = (
        (
            await session.execute(
                select(UserSession).where(
                    UserSession.user_id == user.id, UserSession.revoked_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    for s in open_sessions:
        s.revoked_at = now
    await session.flush()
    return len(open_sessions)
