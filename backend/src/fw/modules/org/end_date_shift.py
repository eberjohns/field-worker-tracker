"""One-off: end dates saved by deactivations before DEC-90 become last working days (owner,
16 Dec 2026).

Before DEC-90, deactivating an employee saved the dialog's "Effective date", the first day not
worked (its schedules were cancelled from that day), as the employment end date. DEC-90 (owner
answer O11) makes the end date the last working day everywhere: payroll pays up to and
including it. Read that way, the dates saved before would pay one day too many.

The scheduler runs this once after the deploy that brings it (job ``shift_end_dates_dec90``).
It moves an inactive employee's end date back one day when it came from a deactivation before
DEC-90: their latest ``DEACTIVATE_EMPLOYEE`` audit entry has no ``last_working_day`` (entries
from DEC-90 on have one) and its ``effective_date`` is the saved end date. An end date set
another way (an import, the profile, an earlier date the deactivation kept) is left alone.

Approved payroll months are frozen and not recalculated. It is idempotent: a moved date no
longer equals the entry's effective date, so it is not picked again.

Each move gets an audit entry on the employee; the counts go to the log, to the job's record in
``scheduled_job_runs`` and to one audit entry (Settings > Audit Logs).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.audit import AuditLog, AuditService
from fw.modules.org.models import Employee

logger = structlog.get_logger(__name__)

SHIFT_ACTION = "EMPLOYMENT_END_DATE_SHIFTED"
AUDIT_ACTION = "DEACTIVATION_END_DATES_SHIFTED"


async def shift_deactivation_end_dates(
    session: AsyncSession, *, employee_ids: Sequence[UUID] | None = None
) -> dict[str, int]:
    """Move end dates saved by deactivations before DEC-90 back one day. Returns the counts.

    ``employee_ids`` limits it to those employees (the scheduler's run takes everyone)."""
    stmt = select(Employee).where(
        Employee.is_active.is_(False), Employee.employment_end_date.is_not(None)
    )
    if employee_ids is not None:
        stmt = stmt.where(Employee.id.in_(list(employee_ids)))
    employees = list((await session.execute(stmt.order_by(Employee.tally_id))).scalars().all())

    # Each employee's latest deactivation entry (oldest first, so the latest one stays).
    latest: dict[str, dict[str, Any]] = {}
    if employees:
        rows = await session.execute(
            select(AuditLog.entity_id, AuditLog.diff)
            .where(
                AuditLog.action == "DEACTIVATE_EMPLOYEE",
                AuditLog.entity_id.in_([str(e.id) for e in employees]),
            )
            .order_by(AuditLog.created_at, AuditLog.id)
        )
        for entity_id, diff in rows.all():
            latest[entity_id] = diff or {}

    counts = {"found": len(employees), "shifted": 0, "left_alone": 0}
    for emp in employees:
        end = emp.employment_end_date
        diff = latest.get(str(emp.id))
        if (
            end is None
            or diff is None
            or "last_working_day" in diff
            or diff.get("effective_date") != end.isoformat()
        ):
            counts["left_alone"] += 1
            continue
        new_end = end - timedelta(days=1)
        emp.employment_end_date = new_end
        emp.version += 1
        counts["shifted"] += 1
        await AuditService.log_action(
            session,
            action=SHIFT_ACTION,
            entity_type="employee",
            entity_id=str(emp.id),
            diff={"employment_end_date": {"old": end.isoformat(), "new": new_end.isoformat()}},
            actor_role="SYSTEM",
            reason="DEC-90 one-off: the deactivation's first day off becomes the last working day",
        )
    await session.flush()

    await AuditService.log_action(
        session,
        action=AUDIT_ACTION,
        entity_type="EMPLOYEE",
        entity_id="DEC-90",
        diff=dict(counts),
        actor_role="SYSTEM",
        reason=(
            "One-off after DEC-90: end dates saved by deactivations before it moved back one "
            "day, to the last working day"
        ),
    )
    logger.info("deactivation_end_dates_shifted", **counts)
    return counts
