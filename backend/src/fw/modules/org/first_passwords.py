"""Accounts and their temporary passwords for employees (owner, 2 Dec 2026).

- ``issue_for_employee``: one account (Admin reset, new employee). The password goes back to
  the caller once.
- ``issue_first_passwords``: accounts made in bulk (import, a crew). Generated when the Admin
  downloads the hand-out, never stored; each account can be handed out only once this way (after
  that, Admin resets it on its own).
- ``build_handout``: a ZIP with a printable PDF (one page group per supervisor, one slip per
  person, cut lines) and the same list as CSV.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.simple_pdf import A4_HEIGHT, A4_WIDTH, SimplePdf
from fw.modules.identity import (
    IssuedPassword,
    User,
    issue_temporary_password,
    temporary_password_expires_at,
    unusable_password_hash,
)
from fw.modules.org.models import Employee, EmployeeReportingLine
from fw.modules.settings import SettingsService

MAX_DAYS_SETTING = "default_password_max_days"
# Who hands a slip out: the direct supervisor, else the next manager up.
_HANDOUT_ORDER = ("SUPERVISOR", "SUPERINTENDENT", "ENGINEER")


@dataclass(frozen=True)
class FirstPasswordSlip:
    tally_id: str
    name: str
    role: str
    password: str
    valid_until: date
    handed_out_by_tally_id: str
    handed_out_by_name: str


async def temporary_password_max_days(session: AsyncSession) -> int:
    value = await SettingsService.get_setting(session, key=MAX_DAYS_SETTING, default=7)
    try:
        return max(1, int(str(value)))
    except ValueError:
        return 7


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


def new_account(employee: Employee, *, awaiting: bool, credential_hash: str | None = None) -> User:
    """An account for ``employee`` that nobody can sign in to yet (unusable password).

    ``credential_hash``: one unusable hash shared by a bulk call (hashing is slow).
    """
    return User(
        employee_id=employee.id,
        username=employee.tally_id,
        credential_hash=credential_hash or unusable_password_hash(),
        role=employee.role or "WORKER",
        must_change_password=True,
        awaiting_first_password=awaiting,
        is_active=True,
    )


async def issue_for_employee(
    session: AsyncSession, employee: Employee, *, password: str | None = None
) -> tuple[User, IssuedPassword, bool]:
    """Reset (or create) the employee's account with a new temporary password.

    Returns the account, the issued password (the only copy) and whether it was created.
    """
    user = await account_for(session, employee)
    created = user is None
    if user is None:
        user = new_account(employee, awaiting=False)
        session.add(user)
        await session.flush()
    issued = await issue_temporary_password(session, user, password=password)
    return user, issued, created


def can_have_account(employee: Employee) -> bool:
    # The only Admin is the standalone ADMIN001 (no employee row).
    return employee.is_active and (employee.role or "").upper() != "ADMIN"


async def create_awaiting_accounts(session: AsyncSession, employees: Iterable[Employee]) -> int:
    """Accounts awaiting a first password for active employees that have none (imports)."""
    created = 0
    shared_hash = unusable_password_hash()
    for emp in employees:
        if not can_have_account(emp) or await account_for(session, emp) is not None:
            continue
        session.add(new_account(emp, awaiting=True, credential_hash=shared_hash))
        created += 1
    await session.flush()
    return created


async def crew_of(session: AsyncSession, manager_id: UUID) -> list[Employee]:
    """Everyone who reports directly to ``manager_id`` (any relationship), active."""
    rows = await session.execute(
        select(Employee)
        .join(EmployeeReportingLine, EmployeeReportingLine.employee_id == Employee.id)
        .where(
            EmployeeReportingLine.manager_id == manager_id,
            EmployeeReportingLine.is_active.is_(True),
            Employee.is_active.is_(True),
        )
        .order_by(Employee.tally_id)
    )
    return list(dict.fromkeys(rows.scalars().all()))


async def awaiting_count(session: AsyncSession, tally_ids: Sequence[str]) -> int:
    if not tally_ids:
        return 0
    rows = await session.execute(
        select(User.id).where(
            User.username.in_(list(tally_ids)), User.awaiting_first_password.is_(True)
        )
    )
    return len(rows.all())


async def issue_first_passwords(
    session: AsyncSession,
    employees: Sequence[Employee],
    *,
    create_missing: bool,
    now: datetime | None = None,
) -> list[FirstPasswordSlip]:
    """Issue first passwords to the employees whose account awaits one (and, with
    ``create_missing``, to those with no account yet). Others are left alone."""
    max_days = await temporary_password_max_days(session)
    shared_hash = unusable_password_hash()
    issued: list[tuple[Employee, IssuedPassword]] = []
    for emp in employees:
        if not can_have_account(emp):
            continue
        user = await account_for(session, emp)
        if user is None:
            if not create_missing:
                continue
            user = new_account(emp, awaiting=True, credential_hash=shared_hash)
            session.add(user)
            await session.flush()
        if not user.awaiting_first_password:
            continue
        issued.append((emp, await issue_temporary_password(session, user, now=now)))
    managers = await _handout_managers(session, [emp.id for emp, _ in issued])
    slips = [
        FirstPasswordSlip(
            tally_id=emp.tally_id,
            name=emp.name,
            role=emp.role,
            password=pw.password,
            valid_until=temporary_password_expires_at(pw.issued_at, max_days).date(),
            handed_out_by_tally_id=managers[emp.id].tally_id if emp.id in managers else "",
            handed_out_by_name=managers[emp.id].name if emp.id in managers else "",
        )
        for emp, pw in issued
    ]
    return sorted(slips, key=lambda s: (s.handed_out_by_tally_id or "~", s.tally_id))


async def _handout_managers(
    session: AsyncSession, employee_ids: list[UUID]
) -> dict[UUID, Employee]:
    if not employee_ids:
        return {}
    rows = (
        await session.execute(
            select(EmployeeReportingLine, Employee)
            .join(Employee, Employee.id == EmployeeReportingLine.manager_id)
            .where(
                EmployeeReportingLine.employee_id.in_(employee_ids),
                EmployeeReportingLine.is_active.is_(True),
            )
        )
    ).all()
    best: dict[UUID, tuple[int, Employee]] = {}
    for line, manager in rows:
        if line.relationship not in _HANDOUT_ORDER:
            continue
        rank = _HANDOUT_ORDER.index(line.relationship)
        if line.employee_id not in best or rank < best[line.employee_id][0]:
            best[line.employee_id] = (rank, manager)
    return {eid: m for eid, (_, m) in best.items()}


# --- the hand-out file -------------------------------------------------------------------------

_MARGIN = 40.0
_SLIP_HEIGHT = 112.0
_HEADER_HEIGHT = 70.0


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _csv_cell(value: str) -> str:
    # Keep spreadsheet apps from running a cell as a formula.
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def handout_csv(slips: Sequence[FirstPasswordSlip]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(
        [
            "hand_out_by_tally_id",
            "hand_out_by_name",
            "tally_id",
            "name",
            "role",
            "temporary_password",
            "valid_until",
        ]
    )
    for s in slips:
        writer.writerow(
            [
                _csv_cell(s.handed_out_by_tally_id),
                _csv_cell(s.handed_out_by_name),
                _csv_cell(s.tally_id),
                _csv_cell(s.name),
                s.role,
                s.password,
                s.valid_until.isoformat(),
            ]
        )
    return ("﻿" + buf.getvalue()).encode("utf-8")


def handout_pdf(slips: Sequence[FirstPasswordSlip], issued_on: date) -> bytes:
    pdf = SimplePdf()
    groups: dict[tuple[str, str], list[FirstPasswordSlip]] = {}
    for s in slips:
        groups.setdefault((s.handed_out_by_tally_id, s.handed_out_by_name), []).append(s)
    right = A4_WIDTH - _MARGIN
    for (mgr_tally, mgr_name), group in groups.items():
        title = f"Hand out: {mgr_name} ({mgr_tally})" if mgr_tally else "Hand out: no supervisor"
        y = A4_HEIGHT  # forces a new page
        page_no = 0
        for slip in group:
            if y + _SLIP_HEIGHT > A4_HEIGHT - _MARGIN:
                pdf.new_page()
                page_no += 1
                pdf.text(_MARGIN, _MARGIN + 8, _clip(title, 70), size=14, font="bold")
                pdf.text(
                    _MARGIN,
                    _MARGIN + 26,
                    f"First passwords issued {issued_on.isoformat()}, page {page_no}. "
                    "Give each slip to its owner only; destroy this sheet afterwards.",
                    size=8.5,
                )
                y = _MARGIN + _HEADER_HEIGHT - 20
                pdf.line(_MARGIN, y, right, y, dash=(5, 3), gray=0.45)
                pdf.text(right - 46, y - 3, "cut here", size=7, font="regular")
            pdf.text(_MARGIN + 6, y + 20, "Field Worker Tracker: your sign-in", size=8.5)
            pdf.text(_MARGIN + 6, y + 40, _clip(slip.name, 60), size=12, font="bold")
            pdf.text(_MARGIN + 6, y + 60, "Tally ID", size=9)
            pdf.text(_MARGIN + 120, y + 60, slip.tally_id, size=13, font="mono")
            pdf.text(_MARGIN + 6, y + 80, "Temporary password", size=9)
            pdf.text(_MARGIN + 120, y + 80, slip.password, size=13, font="mono")
            pdf.text(
                _MARGIN + 6,
                y + 98,
                f"Valid until {slip.valid_until.isoformat()}. Sign in with your Tally ID and this "
                "password, then choose your own password.",
                size=8,
            )
            y += _SLIP_HEIGHT
            pdf.line(_MARGIN, y, right, y, dash=(5, 3), gray=0.45)
            pdf.text(right - 46, y - 3, "cut here", size=7, font="regular")
    return pdf.output()


def build_handout(slips: Sequence[FirstPasswordSlip], issued_on: date) -> tuple[str, bytes]:
    """The ZIP to download (file name, bytes): the printable PDF plus the CSV."""
    stem = f"first-passwords-{issued_on.isoformat()}"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{stem}.pdf", handout_pdf(slips, issued_on))
        zf.writestr(f"{stem}.csv", handout_csv(slips))
    return f"{stem}.zip", buf.getvalue()
