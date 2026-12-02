"""List the accounts that still sign in with a company default password (audit 2026-12-01 C1).

Read-only: it runs SELECTs only and never prints a password or a name. Each account is listed by
Tally ID (or username when the account has no employee), with its role, whether it is active,
whether it is already flagged to change its password, and whether its password matches the
current default or an earlier one.

Usage (from the repo root, against the database in DATABASE_URL):
  uv run --project backend python tools/default_password_accounts.py
  uv run --project backend python tools/default_password_accounts.py --active-only
"""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.modules.identity import User, verify_password
from fw.modules.org import Employee
from fw.modules.settings.models import CompanySettingValue

DEFAULT_KEYS = ("default_password", "mobile_default_password")
BUILT_IN_DEFAULT = "ChangeMe123!"  # the reset/seed default before an Admin sets one


def _candidates(rows: list[tuple[str, object]]) -> list[tuple[str, str]]:
    """(label, password) for every default ever configured: newest first, then the built-in."""
    seen: dict[str, str] = {}
    for i, (_, value) in enumerate(rows):
        v = value.get("value") if isinstance(value, dict) else value
        text = str(v).strip() if v is not None else ""
        if text and text not in seen:
            seen[text] = "current default" if i == 0 else "earlier default"
    seen.setdefault(BUILT_IN_DEFAULT, "built-in default")
    return [(label, pw) for pw, label in seen.items()]


def _match(credential_hash: str, candidates: list[tuple[str, str]]) -> str | None:
    for label, pw in candidates:
        if verify_password(pw, credential_hash):
            return label
    return None


async def main(active_only: bool) -> None:
    async with async_session_factory() as session:
        setting_rows = (
            await session.execute(
                select(CompanySettingValue.setting_key, CompanySettingValue.value)
                .where(CompanySettingValue.setting_key.in_(DEFAULT_KEYS))
                .order_by(
                    CompanySettingValue.effective_from.desc(),
                    CompanySettingValue.created_at.desc(),
                )
            )
        ).all()
        stmt = select(
            User.username,
            User.role,
            User.is_active,
            User.must_change_password,
            User.credential_hash,
            Employee.tally_id,
        ).outerjoin(Employee, Employee.id == User.employee_id)
        if active_only:
            stmt = stmt.where(User.is_active.is_(True))
        users = (
            await session.execute(stmt.order_by(User.role, Employee.tally_id))
        ).all()

    candidates = _candidates([(k, v) for k, v in setting_rows])
    with ThreadPoolExecutor() as pool:
        matches = list(pool.map(lambda u: _match(u.credential_hash, candidates), users))

    hits = [(u, m) for u, m in zip(users, matches, strict=True) if m]
    flagged_only = [
        u
        for u, m in zip(users, matches, strict=True)
        if not m and u.must_change_password
    ]
    print(f"Accounts checked: {len(users)}  (defaults compared: {len(candidates)})")
    print(f"Accounts whose password is a default: {len(hits)}")
    for u, m in hits:
        ident = u.tally_id or f"user:{u.username}"
        flags = ("active" if u.is_active else "inactive") + (
            ", must change" if u.must_change_password else ", NOT flagged to change"
        )
        print(f"  {ident:<16} {u.role:<15} {flags:<34} {m}")
    by_role: dict[str, int] = {}
    for u, _ in hits:
        by_role[u.role] = by_role.get(u.role, 0) + 1
    print(
        "By role: "
        + (", ".join(f"{r} {n}" for r, n in sorted(by_role.items())) or "none")
    )
    print(f"Flagged to change but password is not a known default: {len(flagged_only)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--active-only", action="store_true", help="Skip deactivated accounts"
    )
    asyncio.run(main(parser.parse_args().active_only))
