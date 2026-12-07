"""Employee accounts on the company default password (owner, 7 Dec 2026).

A new employee and every account an import makes start on the company default password (see
``fw.modules.identity.default_password``): they sign in with it and must change it. An Admin
reset puts an account back on it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.identity import User, default_credential_hash, unusable_password_hash
from fw.modules.org.models import Employee
from fw.modules.settings import SettingsService

MAX_DAYS_SETTING = "default_password_max_days"


async def default_password_max_days(session: AsyncSession) -> int:
    value = await SettingsService.get_setting(session, key=MAX_DAYS_SETTING, default=7)
    try:
        return max(1, int(str(value)))
    except ValueError:
        return 7


def default_password_expires_at(given_at: datetime, max_days: int) -> datetime:
    return given_at + timedelta(days=max_days)


async def account_for(session: AsyncSession, employee: Employee) -> User | None:
    return (
        (
            await session.execute(
                select(User).where(
                    or_(User.employee_id == employee.id, User.username == employee.tally_id)
                )
            )
        )
        .scalars()
        .first()
    )


def can_have_account(employee: Employee) -> bool:
    # The only Admin is the standalone ADMIN001 (no employee row).
    return employee.is_active and (employee.role or "").upper() != "ADMIN"


async def _start_hash(session: AsyncSession) -> str:
    """The default's hash, or (none set yet) an unusable one: setting the default moves them."""
    return (await default_credential_hash(session)) or unusable_password_hash()


def _new_account(employee: Employee, credential_hash: str, now: datetime) -> User:
    return User(
        employee_id=employee.id,
        username=employee.tally_id,
        credential_hash=credential_hash,
        role=employee.role or "WORKER",
        must_change_password=True,
        awaiting_first_password=True,
        password_changed_at=now,
        is_active=True,
    )


async def create_account_on_default(session: AsyncSession, employee: Employee) -> User:
    """The new employee's account, on the company default password."""
    user = _new_account(employee, await _start_hash(session), datetime.now(UTC))
    session.add(user)
    await session.flush()
    return user


async def create_accounts_on_default(session: AsyncSession, employees: Iterable[Employee]) -> int:
    """Accounts on the default for active employees that have none (imports)."""
    created = 0
    shared_hash = await _start_hash(session)
    now = datetime.now(UTC)
    for emp in employees:
        if not can_have_account(emp) or await account_for(session, emp) is not None:
            continue
        session.add(_new_account(emp, shared_hash, now))
        created += 1
    await session.flush()
    return created


async def on_default_count(session: AsyncSession, tally_ids: Sequence[str]) -> int:
    """How many of these accounts are still on the company default password."""
    if not tally_ids:
        return 0
    rows = await session.execute(
        select(User.id).where(
            User.username.in_(list(tally_ids)), User.awaiting_first_password.is_(True)
        )
    )
    return len(rows.all())
