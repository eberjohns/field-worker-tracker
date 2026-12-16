"""One-off: recalculate holidays and weekly offs calculated before DEC-89 (owner, 16 Dec 2026).

DEC-89 (O10) made public holidays and weekly offs paid days off: no required hours, and a day
scheduled but not worked is REST, not ABSENT. A day keeps the calculation it was given until
something recalculates it, so days calculated before the change (1-3 Dec 2026 in the UAE, closed
by day close) still show as ABSENT or "Short hours" in the attendance screens and wait in the
Approvals inbox. Their pay is right either way: payroll reads the day type.

The scheduler runs this once after the deploy that brings it (job
``recalc_paid_days_off_dec89``). It recalculates every day whose current calculation is a
holiday or weekly off that still has required hours, except:
- a day in a month whose payroll is approved for the day's country (never touched), and
- a locked day (its payroll is approved).

It is idempotent: a recalculated day has no required hours, so it is not picked again.

After the recalculation:
- a day with nothing left to review (no overtime, shortfall or flag) is AUTO, whatever its
  earlier decision: the absence that was decided no longer exists;
- a day still to review keeps an earlier APPROVED or REJECTED when its worked minutes,
  overtime and status are unchanged (only the shortfall went), so no decision is re-opened.

The counts go to the log, to the job's record in ``scheduled_job_runs`` and to one audit entry
(Settings > Audit Logs).
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

import structlog
from sqlalchemy import column, exists, func, or_, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.attendance.models import AttendanceCalculation, AttendanceRecord
from fw.modules.attendance.service import AttendanceService
from fw.modules.audit import AuditService
from fw.modules.org import Employee, employee_country_on

logger = structlog.get_logger(__name__)

RECALC_REASON = "DEC89_PAID_DAY_OFF"
AUDIT_ACTION = "PAID_DAYS_OFF_RECALCULATED"

# Read only, as AttendanceService.is_payroll_locked does: attendance sits below payroll.
_payroll_runs = table(
    "payroll_runs",
    column("status"),
    column("country"),
    column("period_start"),
    column("period_end"),
)


def _needs_review(calc: AttendanceCalculation) -> bool:
    """The engine's review routing (05 §7): overtime, a shortfall beyond the grace, any flag."""
    return bool(
        (calc.ot1_minutes or 0) > 0
        or (calc.ot2_minutes or 0) > 0
        or (calc.shortfall_minutes or 0) > (calc.grace_minutes or 0)
        or calc.flags
    )


def _outcome(calc: AttendanceCalculation) -> tuple[int, int, int, str]:
    return (calc.worked_minutes, calc.ot1_minutes, calc.ot2_minutes, calc.business_status)


async def recalculate_paid_days_off(
    session: AsyncSession, *, employee_ids: Sequence[UUID] | None = None
) -> dict[str, int]:
    """Recalculate the holidays and weekly offs calculated before DEC-89. Returns the counts.

    ``employee_ids`` limits it to those employees (the scheduler's run takes everyone)."""
    in_approved_month = exists().where(
        _payroll_runs.c.status == "APPROVED",
        _payroll_runs.c.country == employee_country_on(AttendanceRecord.work_date),
        _payroll_runs.c.period_start <= AttendanceRecord.work_date,
        _payroll_runs.c.period_end >= AttendanceRecord.work_date,
    )
    old_rule = (
        select(AttendanceRecord.id)
        .join(
            AttendanceCalculation,
            AttendanceCalculation.id == AttendanceRecord.current_calculation_id,
        )
        .join(Employee, Employee.id == AttendanceRecord.employee_id)
        .where(
            AttendanceCalculation.day_type == "OT2_DAY", AttendanceCalculation.required_minutes > 0
        )
    )
    if employee_ids is not None:
        old_rule = old_rule.where(AttendanceRecord.employee_id.in_(list(employee_ids)))
    left_alone = int(
        await session.scalar(
            select(func.count()).select_from(
                old_rule.where(or_(AttendanceRecord.locked.is_(True), in_approved_month)).subquery()
            )
        )
        or 0
    )
    record_ids = list(
        (
            await session.execute(
                old_rule.where(AttendanceRecord.locked.is_(False), ~in_approved_month).order_by(
                    AttendanceRecord.work_date, AttendanceRecord.employee_id
                )
            )
        )
        .scalars()
        .all()
    )

    counts = {
        "found": len(record_ids),
        "recalculated": 0,
        "absent_now_rest": 0,
        "left_review": 0,
        "unchanged": 0,
        "left_in_approved_months": left_alone,
    }
    for record_id in record_ids:
        record = await session.get(AttendanceRecord, record_id)
        if record is None or record.current_calculation_id is None:
            continue
        old_calc = await session.get(AttendanceCalculation, record.current_calculation_id)
        if old_calc is None:
            continue
        old_status, old_outcome = record.review_status, _outcome(old_calc)
        old_calc_id = old_calc.id

        updated = await AttendanceService.recalculate_day(
            session, record.employee_id, record.work_date, reason=RECALC_REASON
        )
        if updated is None or updated.current_calculation_id == old_calc_id:
            counts["unchanged"] += 1
            continue
        new_calc = await session.get(AttendanceCalculation, updated.current_calculation_id)
        assert new_calc is not None
        counts["recalculated"] += 1
        if not _needs_review(new_calc):
            updated.review_status = "AUTO"
        elif old_status in ("APPROVED", "REJECTED") and _outcome(new_calc) == old_outcome:
            updated.review_status = old_status
        if old_calc.business_status == "ABSENT" and new_calc.business_status == "REST":
            counts["absent_now_rest"] += 1
        if old_status == "PENDING_REVIEW" and updated.review_status != "PENDING_REVIEW":
            counts["left_review"] += 1
    await session.flush()

    await AuditService.log_action(
        session,
        action=AUDIT_ACTION,
        entity_type="ATTENDANCE",
        entity_id="DEC-89",
        diff=dict(counts),
        actor_role="SYSTEM",
        reason=(
            "One-off after DEC-89: holidays and weekly offs calculated before it, in months "
            "whose payroll is not approved"
        ),
    )
    logger.info("paid_days_off_recalculated", **counts)
    return counts
