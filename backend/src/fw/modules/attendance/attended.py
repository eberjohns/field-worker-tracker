"""Approved attended minutes per employee, worksite and day.

One definition, used by the payroll job cost allocation and by planned vs actual (owner,
25 Nov 2026: cost by attended hours instead of scheduled hours):

- **Approved day:** review APPROVED, or not REJECTED with no review reasons
  (``fw.rules.attendance.attended.is_day_approved``; payroll's own rule).
- **Minutes:** the stored site visits (``site_visits``, place SITE) of an approved day. A day
  calculated from manual times (``MANUAL_TIMES``) keeps no visit rows, so its site visits come
  from the current calculation's ``visits_snapshot`` instead.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import and_, any_, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.attendance.models import AttendanceCalculation, AttendanceRecord, SiteVisit
from fw.modules.scheduling.models import ScheduledWork
from fw.rules.attendance import MANUAL_TIMES_FLAG

_ID_CHUNK = 5000


def _approved(calc: type[AttendanceCalculation]) -> Any:
    return or_(
        AttendanceRecord.review_status == "APPROVED",
        and_(
            AttendanceRecord.review_status != "REJECTED",
            calc.id.is_not(None),
            func.coalesce(func.cardinality(calc.review_reasons), 0) == 0,
        ),
    )


def _chunks(ids: list[UUID] | None) -> list[list[UUID] | None]:
    if ids is None:
        return [None]
    unique = list(dict.fromkeys(ids))
    return [unique[i : i + _ID_CHUNK] for i in range(0, len(unique), _ID_CHUNK)]


async def approved_attended_minutes(
    session: AsyncSession,
    date_from: date,
    date_to: date,
    *,
    employee_ids: list[UUID] | None = None,
    worksite_ids: list[UUID] | None = None,
) -> list[tuple[UUID, UUID, date, int]]:
    """(employee_id, worksite_id, work_date, minutes) on approved days in the range.

    Filter by employees, by worksites, or both. An empty list returns nothing.
    """
    if employee_ids is not None and not employee_ids:
        return []
    if worksite_ids is not None and not worksite_ids:
        return []
    calc = AttendanceCalculation
    totals: dict[tuple[UUID, UUID, date], int] = defaultdict(int)

    for emp_chunk in _chunks(employee_ids):
        # 1. Stored site visits on approved days.
        stmt = (
            select(
                SiteVisit.employee_id,
                SiteVisit.worksite_id,
                SiteVisit.work_date,
                func.sum(SiteVisit.duration_minutes),
            )
            .join(
                AttendanceRecord,
                and_(
                    AttendanceRecord.employee_id == SiteVisit.employee_id,
                    AttendanceRecord.work_date == SiteVisit.work_date,
                ),
            )
            .outerjoin(calc, calc.id == AttendanceRecord.current_calculation_id)
            .where(
                SiteVisit.place_type == "SITE",
                SiteVisit.worksite_id.is_not(None),
                SiteVisit.work_date >= date_from,
                SiteVisit.work_date <= date_to,
                _approved(calc),
            )
            .group_by(SiteVisit.employee_id, SiteVisit.worksite_id, SiteVisit.work_date)
        )
        if emp_chunk is not None:
            stmt = stmt.where(SiteVisit.employee_id.in_(emp_chunk))
        if worksite_ids is not None:
            stmt = stmt.where(SiteVisit.worksite_id.in_(worksite_ids))
        for emp, ws_id, work_date, minutes in (await session.execute(stmt)).all():
            if ws_id is not None and minutes:
                totals[(emp, ws_id, work_date)] += int(minutes)

        # 2. Approved manual-times days: their visits live in the calculation's snapshot.
        manual = (
            select(AttendanceRecord.employee_id, AttendanceRecord.work_date, calc.visits_snapshot)
            .join(calc, calc.id == AttendanceRecord.current_calculation_id)
            .where(
                AttendanceRecord.work_date >= date_from,
                AttendanceRecord.work_date <= date_to,
                literal(MANUAL_TIMES_FLAG) == any_(calc.flags),
                _approved(calc),
            )
        )
        if emp_chunk is not None:
            manual = manual.where(AttendanceRecord.employee_id.in_(emp_chunk))
        wanted = set(worksite_ids) if worksite_ids is not None else None
        for emp, work_date, snapshot in (await session.execute(manual)).all():
            for visit in snapshot if isinstance(snapshot, list) else []:
                if not isinstance(visit, dict) or visit.get("place_type") != "SITE":
                    continue
                raw = visit.get("worksite_id")
                minutes = int(visit.get("duration_minutes") or 0)
                if not raw or minutes <= 0:
                    continue
                ws_id = UUID(str(raw))
                if wanted is not None and ws_id not in wanted:
                    continue
                totals[(emp, ws_id, work_date)] += minutes

    return [(emp, ws, d, m) for (emp, ws, d), m in totals.items() if m > 0]


def minutes_per_employee_worksite(
    rows: list[tuple[UUID, UUID, date, int]],
) -> dict[UUID, dict[UUID, int]]:
    """Sum ``approved_attended_minutes`` rows into {employee: {worksite: minutes}}."""
    out: dict[UUID, dict[UUID, int]] = defaultdict(dict)
    for emp, ws_id, _d, minutes in rows:
        out[emp][ws_id] = out[emp].get(ws_id, 0) + minutes
    return dict(out)


async def approved_attendance_days(
    session: AsyncSession, worksite_id: UUID, date_from: date, date_to: date
) -> set[tuple[UUID, date]]:
    """(employee_id, work_date) of approved attendance records, hours or not, of the people
    planned at the worksite that day (ACTIVE scheduled work there).

    The same approval test as ``approved_attended_minutes``; an approved ABSENT day is included.
    One query whatever the number of people.
    """
    calc = AttendanceCalculation
    planned_here = (
        select(ScheduledWork.id)
        .where(
            ScheduledWork.employee_id == AttendanceRecord.employee_id,
            ScheduledWork.work_date == AttendanceRecord.work_date,
            ScheduledWork.worksite_id == worksite_id,
            ScheduledWork.status == "ACTIVE",
        )
        .exists()
    )
    stmt = (
        select(AttendanceRecord.employee_id, AttendanceRecord.work_date)
        .outerjoin(calc, calc.id == AttendanceRecord.current_calculation_id)
        .where(
            AttendanceRecord.work_date >= date_from,
            AttendanceRecord.work_date <= date_to,
            planned_here,
            _approved(calc),
        )
    )
    return {(e, d) for e, d in (await session.execute(stmt)).all()}
