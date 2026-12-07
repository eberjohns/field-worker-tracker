"""List the accounts still on the company default password (owner, 7 Dec 2026).

Every account that hasn't chosen its own password signs in with the company default (set by
the Admin in Settings; only its hash is stored). This lists, by Tally ID (or username when the
account has no employee), each account that hasn't chosen its own password yet:

- on the company default (or, while none is set, unable to sign in);
- on another password it must change (a demo password), with the day it expires
  (`default_password_max_days`);
- expired (the next sign-in locks it; Admin resets it with Reset password).

It also flags any account whose password is still the built-in development password
`ChangeMe123!` (the local reset tool sets it for ADMIN001).

Read-only: it runs SELECTs only and never prints a password or a name.

Usage (from the repo root, against the database in DATABASE_URL):
  uv run --project backend python tools/default_password_accounts.py
  uv run --project backend python tools/default_password_accounts.py --active-only
"""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.modules.identity import User, verify_password
from fw.modules.identity import get_default_password
from fw.modules.org import Employee, default_password_expires_at, default_password_max_days

BUILT_IN_DEFAULT = "ChangeMe123!"


async def main(active_only: bool) -> None:
    async with async_session_factory() as session:
        max_days = await default_password_max_days(session)
        default_set = await get_default_password(session) is not None
        stmt = select(
            User.username,
            User.role,
            User.is_active,
            User.must_change_password,
            User.awaiting_first_password,
            User.password_changed_at,
            User.credential_hash,
            Employee.tally_id,
        ).outerjoin(Employee, Employee.id == User.employee_id)
        if active_only:
            stmt = stmt.where(User.is_active.is_(True))
        users = (await session.execute(stmt.order_by(User.role, Employee.tally_id))).all()

    with ThreadPoolExecutor() as pool:
        built_in = list(
            pool.map(lambda u: verify_password(BUILT_IN_DEFAULT, u.credential_hash), users)
        )

    now = datetime.now(UTC)
    rows: list[tuple[object, str]] = []
    for u, is_built_in in zip(users, built_in, strict=True):
        expires = (
            default_password_expires_at(u.password_changed_at, max_days)
            if u.password_changed_at
            else None
        )
        if u.awaiting_first_password and not default_set:
            state = "on the company default, but none is set: can't sign in"
        elif u.awaiting_first_password:
            state = "on the company default" + (
                f", must change by {expires:%Y-%m-%d}" if expires and expires > now else ", EXPIRED"
            )
        elif u.must_change_password:
            expires = (
                default_password_expires_at(u.password_changed_at, max_days)
                if u.password_changed_at
                else None
            )
            if expires is None:
                state = "must change"
            elif expires <= now:
                state = f"must change, EXPIRED {expires:%Y-%m-%d}"
            else:
                state = f"must change by {expires:%Y-%m-%d}"
        elif is_built_in:
            state = "own password, but it is the built-in development password"
        else:
            continue
        if is_built_in and u.must_change_password:
            state += " (built-in development password)"
        rows.append((u, state))

    print(f"Accounts checked: {len(users)}  (default password valid {max_days} days)")
    print("Company default password: " + ("set" if default_set else "NOT SET"))
    print(f"Accounts not on a password of their own: {len(rows)}")
    by_role: dict[str, int] = {}
    for u, state in rows:
        ident = u.tally_id or f"user:{u.username}"
        active = "active" if u.is_active else "inactive"
        print(f"  {ident:<16} {u.role:<15} {active:<9} {state}")
        by_role[u.role] = by_role.get(u.role, 0) + 1
    print("By role: " + (", ".join(f"{r} {n}" for r, n in sorted(by_role.items())) or "none"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--active-only", action="store_true", help="Skip deactivated accounts")
    asyncio.run(main(parser.parse_args().active_only))
