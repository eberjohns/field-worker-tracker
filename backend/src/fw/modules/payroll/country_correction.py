"""Correcting a country entered by mistake (DEC-87, owner 11 Dec 2026).

A move (DEC-86) is a real transfer: it starts on the 1st of a month and the days before it keep
the old country. A correction says the worker was always in the other country:
``employees.country`` changes in place and no COUNTRY history row is written, so every day, past
and future, reads the corrected country. That is safe only while nothing depends on the old
one, so a correction is allowed only when the worker has no attendance days, no phone events, no
record in an approved payroll run and no move, done or pending. Draft runs don't block it: they
are listed, to be re-run.

Salary amounts have no currency of their own, so after a correction the same numbers are read in
the new country's currency. On the Profile the Admin confirms them; the import lists each
correction with "salary now read in <currency>, check it".
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.errors import AppError
from fw.modules.attendance import AttendanceRecord
from fw.modules.events import MobileEventLog
from fw.modules.org import (
    COUNTRY_ATTRIBUTE,
    Employee,
    EmployeeAttributeHistory,
    OrgService,
    PendingProfileChange,
)
from fw.modules.payroll.models import (
    RUN_APPROVED,
    RUN_DRAFT,
    EmployeeSalary,
    PayrollRecord,
    PayrollRun,
)
from fw.rules.countries import Country, currency_for, get_country

COUNTRY_CORRECTION_NOT_ALLOWED = "COUNTRY_CORRECTION_NOT_ALLOWED"
SALARY_NOT_CONFIRMED = "SALARY_NOT_CONFIRMED"


@dataclass(frozen=True)
class CorrectionBlocker:
    """Something that depends on the worker's current country, so a correction would change
    it. ``message`` is a phrase that follows "has", e.g. "12 attendance days"."""

    code: Literal[
        "ATTENDANCE_DAYS",
        "PHONE_EVENTS",
        "PAYROLL_APPROVED",
        "COUNTRY_MOVED",
        "COUNTRY_MOVE_PENDING",
    ]
    message: str


@dataclass(frozen=True)
class DraftToRerun:
    """A draft payroll run to re-run after a correction. ``LEAVES``: the worker is in it now and
    leaves it at the re-run; ``JOINS``: a draft of the new country, which the worker joins."""

    run_id: UUID
    country: str
    period_start: date
    period_end: date
    run_no: int
    change: Literal["LEAVES", "JOINS"]


@dataclass(frozen=True)
class CorrectionCheck:
    """Whether a worker's country can be corrected, and what a correction would ask for."""

    employee_id: UUID
    current_country: str
    blockers: list[CorrectionBlocker]
    salary_rows: int
    drafts_to_rerun: list[DraftToRerun] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return not self.blockers

    @property
    def message(self) -> str | None:
        return blocked_message(self.blockers) if self.blockers else None


@dataclass(frozen=True)
class CountryCorrection:
    employee: Employee
    previous_country: str
    country: str
    currency: str
    salary_rows: int
    drafts_to_rerun: list[DraftToRerun]


def _name(code: str) -> str:
    c = get_country(code)
    return c.name if c else code


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def blocked_message(blockers: list[CorrectionBlocker]) -> str:
    """The reason a correction is refused, in one sentence for the Admin."""
    return (
        f"The country can't be corrected: the worker has {_join([b.message for b in blockers])}. "
        "A correction is only for a worker entered with the wrong country who has no attendance "
        "or payroll yet; otherwise move the worker (Profile › Move to another country)."
    )


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


async def country_correction_blockers(
    session: AsyncSession, employee_ids: Collection[UUID]
) -> dict[UUID, list[CorrectionBlocker]]:
    """What stops each worker's country being corrected (empty: allowed). Five queries,
    whatever the number of workers (the import checks a whole file at once)."""
    ids = list(set(employee_ids))
    out: dict[UUID, list[CorrectionBlocker]] = {i: [] for i in ids}
    if not ids:
        return out

    # Every attendance day counts, ABSENT days from day close included: they were planned,
    # closed and reviewed in the country the worker had.
    days = await session.execute(
        select(AttendanceRecord.employee_id, func.count(), func.min(AttendanceRecord.work_date))
        .where(AttendanceRecord.employee_id.in_(ids))
        .group_by(AttendanceRecord.employee_id)
    )
    for emp_id, n, first in days.all():
        out[emp_id].append(
            CorrectionBlocker(
                "ATTENDANCE_DAYS",
                f"{_plural(n, 'attendance day', 'attendance days')} (from {first.isoformat()})",
            )
        )

    events = await session.execute(
        select(MobileEventLog.employee_id, func.count())
        .where(MobileEventLog.employee_id.in_(ids))
        .group_by(MobileEventLog.employee_id)
    )
    for emp_id, n in events.all():
        out[emp_id].append(
            CorrectionBlocker("PHONE_EVENTS", _plural(n, "phone event", "phone events"))
        )

    approved = await session.execute(
        select(PayrollRecord.employee_id, func.max(PayrollRun.period_start))
        .join(PayrollRun, PayrollRun.id == PayrollRecord.payroll_run_id)
        .where(PayrollRecord.employee_id.in_(ids), PayrollRun.status == RUN_APPROVED)
        .group_by(PayrollRecord.employee_id)
    )
    for emp_id, month in approved.all():
        out[emp_id].append(
            CorrectionBlocker(
                "PAYROLL_APPROVED", f"a record in the approved payroll of {month:%B %Y}"
            )
        )

    h = EmployeeAttributeHistory
    moved = await session.execute(
        select(h.employee_id, func.max(h.effective_from))
        .where(h.employee_id.in_(ids), h.attribute_name == COUNTRY_ATTRIBUTE)
        .group_by(h.employee_id)
    )
    for emp_id, on in moved.all():
        out[emp_id].append(
            CorrectionBlocker("COUNTRY_MOVED", f"a move to another country on {on.isoformat()}")
        )

    p = PendingProfileChange
    pending = await session.execute(
        select(p.employee_id, p.new_value, p.effective_from).where(
            p.employee_id.in_(ids),
            p.attribute_name == COUNTRY_ATTRIBUTE,
            p.status == "PENDING",
        )
    )
    for emp_id, new_value, on in pending.all():
        out[emp_id].append(
            CorrectionBlocker(
                "COUNTRY_MOVE_PENDING",
                f"a pending move to {_name(new_value)} from {on.isoformat()}",
            )
        )
    return out


async def drafts_to_rerun(
    session: AsyncSession, employee: Employee, new_country: str | None
) -> list[DraftToRerun]:
    """The draft runs a correction makes out of date: the ones the worker is in now, and, for
    an active worker, the new country's drafts of the months they were employed."""
    leaves = (
        (
            await session.execute(
                select(PayrollRun)
                .join(PayrollRecord, PayrollRecord.payroll_run_id == PayrollRun.id)
                .where(PayrollRecord.employee_id == employee.id, PayrollRun.status == RUN_DRAFT)
                .distinct()
            )
        )
        .scalars()
        .all()
    )
    out = [_draft(r, "LEAVES") for r in leaves]
    if new_country and employee.is_active:
        stmt = select(PayrollRun).where(
            PayrollRun.country == new_country, PayrollRun.status == RUN_DRAFT
        )
        if employee.join_date is not None:
            stmt = stmt.where(PayrollRun.period_end >= employee.join_date)
        if employee.employment_end_date is not None:
            stmt = stmt.where(PayrollRun.period_start <= employee.employment_end_date)
        out += [_draft(r, "JOINS") for r in (await session.execute(stmt)).scalars().all()]
    return sorted(out, key=lambda d: (d.period_start, d.change != "LEAVES", d.country))


def _draft(run: PayrollRun, change: Literal["LEAVES", "JOINS"]) -> DraftToRerun:
    return DraftToRerun(
        run_id=run.id,
        country=run.country,
        period_start=run.period_start,
        period_end=run.period_end,
        run_no=run.run_no,
        change=change,
    )


def draft_label(d: DraftToRerun) -> str:
    """E.g. "AE November 2026 (run 4): the worker leaves it"."""
    what = "the worker leaves it" if d.change == "LEAVES" else "the worker joins it"
    return f"{d.country} {d.period_start:%B %Y} (run {d.run_no}): {what}"


async def _salary_rows(session: AsyncSession, employee_id: UUID) -> int:
    n = await session.scalar(
        select(func.count())
        .select_from(EmployeeSalary)
        .where(EmployeeSalary.employee_id == employee_id)
    )
    return int(n or 0)


def _target(employee: Employee, country: str) -> Country:
    target = get_country(country)
    if target is None:
        raise AppError(
            code="COUNTRY_UNKNOWN", message=f"Unknown country {country}.", status_code=422
        )
    if target.code == employee.country:
        raise AppError(
            code="COUNTRY_UNCHANGED",
            message=f"{employee.tally_id} is already in {target.name}.",
            status_code=422,
        )
    return target


async def check_country_correction(
    session: AsyncSession, employee_id: UUID, country: str | None = None
) -> CorrectionCheck:
    """Can this worker's country be corrected (to ``country``, which lists the drafts the
    worker would join)? For the Profile, before the Admin opens the dialog."""
    employee = await OrgService.get_employee(session, employee_id)
    target = _target(employee, country).code if country else None
    blockers = (await country_correction_blockers(session, [employee.id]))[employee.id]
    return CorrectionCheck(
        employee_id=employee.id,
        current_country=employee.country,
        blockers=blockers,
        salary_rows=await _salary_rows(session, employee.id),
        drafts_to_rerun=await drafts_to_rerun(session, employee, target),
    )


async def correct_country(
    session: AsyncSession,
    employee_id: UUID,
    country: str,
    reason: str,
    actor_user_id: UUID | None,
    actor_role: str,
    *,
    salary_confirmed: bool,
    import_batch_id: UUID | None = None,
) -> CountryCorrection:
    """Correct a country entered by mistake, if nothing depends on it yet (DEC-87).

    Refuses COUNTRY_UNCHANGED (422), then COUNTRY_CORRECTION_NOT_ALLOWED (409) naming what
    depends on the current country, then SALARY_NOT_CONFIRMED (422) when the worker has salary
    rows the Admin hasn't confirmed in the new currency. From an import (``import_batch_id``)
    there is no confirmation: the import result lists the correction with its currency.
    Audited as CORRECT_EMPLOYEE_COUNTRY; the phone gets its profile and day plans again.
    """
    employee = await OrgService.get_employee(session, employee_id)
    target = _target(employee, country)
    reason = reason.strip()
    if not reason:
        raise AppError(code="REASON_REQUIRED", message="Give a reason.", status_code=422)
    blockers = (await country_correction_blockers(session, [employee.id]))[employee.id]
    if blockers:
        raise AppError(
            code=COUNTRY_CORRECTION_NOT_ALLOWED,
            message=blocked_message(blockers),
            status_code=409,
            extra={"blockers": [b.code for b in blockers]},
        )
    salary_rows = await _salary_rows(session, employee.id)
    if salary_rows and not salary_confirmed and import_batch_id is None:
        raise AppError(
            code=SALARY_NOT_CONFIRMED,
            message=(
                f"The worker's salary amounts will be read in {target.currency}. Check them and "
                "confirm, or fix them on the Salary tab first."
            ),
            status_code=422,
        )

    previous = employee.country
    drafts = await drafts_to_rerun(session, employee, target.code)
    await OrgService.correct_country(
        session,
        employee,
        target.code,
        reason,
        actor_user_id,
        actor_role,
        details={
            "currency": {
                "old": currency_for(previous),
                "new": target.currency,
            },
            "salary_rows": salary_rows,
            "salary_confirmed": bool(salary_confirmed and import_batch_id is None),
            "drafts_to_rerun": [draft_label(d) for d in drafts],
            "import_batch_id": str(import_batch_id) if import_batch_id else None,
        },
    )
    return CountryCorrection(
        employee=employee,
        previous_country=previous,
        country=target.code,
        currency=target.currency,
        salary_rows=salary_rows,
        drafts_to_rerun=drafts,
    )
