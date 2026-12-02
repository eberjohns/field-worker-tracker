"""Create the first Admin, or reset the only Admin's password in an emergency (runbook 11).

Run it on the server, inside the API container:

    docker compose exec api python tools/admin_account.py create
    docker compose exec api python tools/admin_account.py reset

``create`` makes the standalone ADMIN001 account on a new database (refused when an Admin
already exists). ``reset`` is for when the only Admin is locked out or has lost the password:
it sets a new password, unlocks and re-activates the account, signs out every session of it,
and makes the Admin choose a new password at the next sign-in. Both write an audit entry
(never the password).

The password is typed twice (hidden), or ``--generate`` makes a random one and prints it once.
``--password-stdin`` reads it from standard input (scripts and tests).
"""

import argparse
import asyncio
import getpass
import secrets
import sys
from datetime import UTC, datetime

from sqlalchemy import select, update

import fw.main  # noqa: F401  (loads every model, so the mappers resolve)
from fw.core.db import async_session_factory, engine
from fw.modules.audit import AuditService
from fw.modules.identity import User, hash_password
from fw.modules.identity.models import UserSession
from fw.rules.password import PasswordPolicyViolation, validate_password_strength

ADMIN_USERNAME = "ADMIN001"
MIN_LENGTH = 12


def choose_password(args: argparse.Namespace) -> tuple[str, bool]:
    """Return (password, generated)."""
    if args.generate:
        return secrets.token_urlsafe(15), True
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        if not sys.stdin.isatty():
            sys.exit(
                "No terminal: run with `docker compose exec` (not -T), or use --generate or "
                "--password-stdin."
            )
        password = getpass.getpass("New Admin password: ")
        if getpass.getpass("Type it again: ") != password:
            sys.exit("The two passwords differ; nothing changed.")
    try:
        validate_password_strength(password, min_length=MIN_LENGTH)
    except PasswordPolicyViolation as exc:
        sys.exit(f"{exc}; nothing changed.")
    return password, False


async def create(args: argparse.Namespace) -> None:
    async with async_session_factory() as session:
        existing = (
            await session.execute(select(User).where(User.role == "ADMIN"))
        ).scalar_one_or_none()
        if existing is not None:
            sys.exit(
                f"An Admin already exists ({existing.username}). Use `reset` if it is locked "
                "out; nothing changed."
            )
        password, generated = choose_password(args)
        now = datetime.now(UTC)
        admin = User(
            employee_id=None,
            username=ADMIN_USERNAME,
            credential_hash=hash_password(password),
            role="ADMIN",
            is_active=True,
            must_change_password=generated,
            password_changed_at=now,
        )
        session.add(admin)
        await session.flush()
        await AuditService.log_action(
            session=session,
            action="ADMIN_CREATED_FROM_SERVER",
            entity_type="user",
            entity_id=str(admin.id),
            diff={"username": ADMIN_USERNAME, "must_change_password": generated},
            actor_role="SYSTEM",
            reason="tools/admin_account.py create",
        )
        await session.commit()
    report(ADMIN_USERNAME, password, generated, "created")


async def reset(args: argparse.Namespace) -> None:
    async with async_session_factory() as session:
        admin = (
            await session.execute(select(User).where(User.role == "ADMIN"))
        ).scalar_one_or_none()
        if admin is None:
            sys.exit("There is no Admin yet: use `create`; nothing changed.")
        password, generated = choose_password(args)
        now = datetime.now(UTC)
        was = {
            "is_active": admin.is_active,
            "locked": admin.locked_until is not None and admin.locked_until > now,
            "failed_attempts": admin.failed_attempts,
        }
        admin.credential_hash = hash_password(password)
        admin.password_changed_at = now
        admin.must_change_password = True
        admin.is_active = True
        admin.locked_until = None
        admin.failed_attempts = 0
        admin.last_failed_login_at = None
        signed_out = (
            await session.execute(
                update(UserSession)
                .where(UserSession.user_id == admin.id, UserSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
        ).rowcount
        await AuditService.log_action(
            session=session,
            action="ADMIN_EMERGENCY_RESET",
            entity_type="user",
            entity_id=str(admin.id),
            diff={"before": was, "sessions_signed_out": signed_out},
            actor_role="SYSTEM",
            reason="tools/admin_account.py reset (server console)",
        )
        await session.commit()
        username = admin.username
    report(username, password, generated, "reset")


def report(username: str, password: str, generated: bool, what: str) -> None:
    print(f"Admin {username} {what}.")
    if generated:
        print(f"Temporary password (shown once, not stored anywhere): {password}")
    if generated or what == "reset":
        print("At the next sign-in the Admin must choose a new password.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=["create", "reset"])
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--generate", action="store_true", help="make a random password")
    how.add_argument("--password-stdin", action="store_true", help="read it from stdin")
    args = parser.parse_args()

    async def run() -> None:
        try:
            await (create(args) if args.action == "create" else reset(args))
        finally:
            await engine.dispose()

    asyncio.run(run())


if __name__ == "__main__":
    main()
