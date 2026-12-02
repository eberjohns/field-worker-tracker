"""Per-account one-time temporary passwords (owner, 2 Dec 2026; replaces the company default).

- Every new account and every Admin reset gets its own random temporary password.
- It is returned once, to the caller that issued it, and never stored in plain text, logged or
  audited. Only its hash is kept, like any password.
- The account must change it at first sign-in (``must_change_password``). It expires after
  ``default_password_max_days`` days from issue (the existing lock rule, DEC-53/DEC-66).
- Accounts made in bulk (an import, a crew) start **awaiting a first password**: the hash is of a
  random secret that is thrown away, so nobody can sign in until an Admin downloads the
  hand-out, which is when their passwords are generated.
"""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.identity.models import User, UserSession
from fw.modules.identity.service import hash_password

# No look-alikes (0/O, 1/l/I) so a printed slip can be typed without mistakes.
_UPPER: Final[str] = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOWER: Final[str] = "abcdefghijkmnpqrstuvwxyz"
_DIGITS: Final[str] = "23456789"
_ALL: Final[str] = _UPPER + _LOWER + _DIGITS


def generate_temporary_password() -> str:
    """A random password like ``Kp7m-4Xq9-Wt2z``: 12 characters (about 71 bits) in 3 groups,
    with at least one upper-case letter, one lower-case letter and one digit."""
    while True:
        chars = [secrets.choice(_ALL) for _ in range(12)]
        if (
            any(c in _UPPER for c in chars)
            and any(c in _LOWER for c in chars)
            and any(c in _DIGITS for c in chars)
        ):
            return "-".join("".join(chars[i : i + 4]) for i in (0, 4, 8))


def unusable_password_hash() -> str:
    """The hash of a random secret nobody keeps: an account that can't sign in yet."""
    return hash_password(secrets.token_urlsafe(32))


def temporary_password_expires_at(issued_at: datetime, max_days: int) -> datetime:
    return issued_at + timedelta(days=max_days)


@dataclass(frozen=True)
class IssuedPassword:
    user_id: UUID
    username: str
    password: str
    issued_at: datetime
    sessions_signed_out: int


async def issue_temporary_password(
    session: AsyncSession,
    user: User,
    *,
    password: str | None = None,
    now: datetime | None = None,
) -> IssuedPassword:
    """Give ``user`` a new temporary password and return it (the only copy).

    Forces a change at the next sign-in, restarts the expiry window, clears any lock and signs
    out every session. ``password`` is for tools only (the demo generator's known passwords);
    the API always generates one.
    """
    issued_at = now or datetime.now(UTC)
    plain = password or generate_temporary_password()
    # Argon2 takes tens of milliseconds: off the event loop (a hand-out hashes hundreds).
    user.credential_hash = await asyncio.to_thread(hash_password, plain)
    user.must_change_password = True
    user.awaiting_first_password = False
    user.password_changed_at = issued_at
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
        s.revoked_at = issued_at
    await session.flush()
    return IssuedPassword(
        user_id=user.id,
        username=user.username,
        password=plain,
        issued_at=issued_at,
        sessions_signed_out=len(open_sessions),
    )
