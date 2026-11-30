"""Worksite schedule calendar (Batch 10 C): per-day and per-item required, planned and attended.

One call per worksite and range (a month or a week shown). The figures come from a fixed number
of SQL queries, whatever the size of the worksite or the range:
items, budget-only staff types, occurrences, scheduled work (with names), approved leave, and
the approved attended minutes (two queries, shared with payroll and planned vs actual), and the
planned people's approved attendance days (an approved ABSENT has no minutes but is final).

- **Required** staff-hours: each occurrence's snapshot (required staff x hours per staff), on its
  due date for weekly items; for windowed items (monthly and longer) on the days it is scheduled,
  or as a GAP on the window's last day once an unscheduled window has ended
  (``fw.rules.scheduling.day_status``).
- **Planned**: ACTIVE scheduled work of the item that day. A worker on approved leave that day
  doesn't count; the cover assigned in their place (weekly-off or leave cover) does.
- **Attended**: approved attended minutes at the worksite that day (``approved_attended_minutes``),
  split over the worker's planned items there that day by planned hours. Minutes with no plan that
  day are returned per day as ``unassigned_attended_hours`` and count only when every item is shown.
- ``has_approved_attendance``: a person planned on the item that day has an approved attendance
  record, with hours or not. A past day with it is judged by attendance alone (0 hours = GAP).

No money: hours and staff counts only.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import site_today
from fw.modules.attendance.attended import approved_attendance_days, approved_attended_minutes
from fw.modules.jobs import JobItem, JobOccurrence, Worksite
from fw.modules.org.models import Employee
from fw.modules.scheduling import LeaveRequest, ScheduledWork, SchedulingService
from fw.rules.scheduling.day_status import (
    GAP,
    day_status,
    due_marker_days,
    is_windowed,
    spread_window_requirement,
)

MAX_CALENDAR_DAYS = 42  # a month grid (six weeks)
_ZERO = Decimal("0")
_HOURS = Decimal("60")


class CalendarItem(BaseModel):
    id: UUID
    sub_item_code: str
    staff_grade_description: str | None = None
    frequency_unit: str | None = None


class CalendarPerson(BaseModel):
    employee_id: UUID
    tally_id: str
    name: str
    hours: Decimal
    is_cover: bool = False
    covers_for_tally_id: str | None = None
    attended_hours: Decimal = _ZERO


class CalendarDueWindow(BaseModel):
    window_start: date
    window_end: date


class CalendarItemDay(BaseModel):
    job_item_id: UUID
    status: str
    required_staff: int = 0
    planned_staff: int = 0
    required_hours: Decimal = _ZERO
    planned_hours: Decimal = _ZERO
    attended_hours: Decimal = _ZERO
    has_approved_attendance: bool = False
    due_windows: list[CalendarDueWindow] = []
    people: list[CalendarPerson] = []


class CalendarDay(BaseModel):
    date: date
    status: str
    required_hours: Decimal = _ZERO
    planned_hours: Decimal = _ZERO
    attended_hours: Decimal = _ZERO
    unassigned_attended_hours: Decimal = _ZERO
    has_approved_attendance: bool = False
    due_marker: bool = False
    items: list[CalendarItemDay] = []


class CalendarTotals(BaseModel):
    required_hours: Decimal = _ZERO
    planned_hours: Decimal = _ZERO
    gap_days: int = 0
    done_hours: Decimal = _ZERO


class WorksiteCalendarResponse(BaseModel):
    worksite_id: UUID
    from_date: date
    to_date: date
    today: date
    items: list[CalendarItem]
    days: list[CalendarDay]
    totals: CalendarTotals


class _Cell:
    __slots__ = (
        "required",
        "req_staff",
        "planned",
        "attended",
        "approved",
        "due",
        "people",
        "staff",
    )

    def __init__(self) -> None:
        self.required = _ZERO
        self.req_staff = 0
        self.planned = _ZERO
        self.attended = _ZERO
        self.approved = False
        self.due: list[CalendarDueWindow] = []
        self.people: dict[UUID, CalendarPerson] = {}
        self.staff: set[UUID] = set()


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


async def worksite_calendar(
    session: AsyncSession,
    worksite: Worksite,
    from_date: date,
    to_date: date,
    *,
    today: date | None = None,
) -> WorksiteCalendarResponse:
    today = today or site_today(worksite.country)

    # 1. Items (budget-only staff types never generate occurrences and aren't tracked).
    budget_only = await SchedulingService(session).get_budget_only_staff_types(worksite.country)
    items = [
        i
        for i in (
            await session.execute(
                select(JobItem)
                .where(JobItem.worksite_id == worksite.id)
                .order_by(JobItem.sub_item_code)
            )
        )
        .scalars()
        .all()
        if (i.staff_grade_description or "").strip().lower() not in budget_only
    ]
    item_ids = [i.id for i in items]

    # 2. Occurrences whose window overlaps the range.
    occs = (
        (
            await session.execute(
                select(JobOccurrence).where(
                    JobOccurrence.job_item_id.in_(item_ids),
                    JobOccurrence.status != "CANCELLED",
                    JobOccurrence.window_end >= from_date,
                    JobOccurrence.window_start <= to_date,
                )
            )
        )
        .scalars()
        .all()
        if item_ids
        else []
    )

    # 3. Scheduled work over the range and the windows it overlaps, with names.
    span_from = min([from_date, *[o.window_start for o in occs]])
    span_to = max([to_date, *[o.window_end for o in occs]])
    original = Employee.__table__.alias("original_employee")
    sw_rows = (
        await session.execute(
            select(
                ScheduledWork.id,
                ScheduledWork.employee_id,
                ScheduledWork.job_item_id,
                ScheduledWork.occurrence_id,
                ScheduledWork.work_date,
                ScheduledWork.assigned_hours,
                ScheduledWork.is_weekly_off_cover,
                ScheduledWork.original_employee_id,
                Employee.tally_id,
                Employee.name,
                original.c.tally_id.label("original_tally_id"),
            )
            .join(Employee, Employee.id == ScheduledWork.employee_id)
            .outerjoin(original, original.c.id == ScheduledWork.original_employee_id)
            .where(
                ScheduledWork.worksite_id == worksite.id,
                ScheduledWork.status == "ACTIVE",
                ScheduledWork.work_date >= span_from,
                ScheduledWork.work_date <= span_to,
            )
        )
    ).all()

    # 4. Approved leave of the planned people: their own rows don't count on those days.
    emp_ids = {r.employee_id for r in sw_rows}
    on_leave: set[tuple[UUID, date]] = set()
    for emp_id, start, end in (
        await session.execute(
            select(LeaveRequest.employee_id, LeaveRequest.from_date, LeaveRequest.to_date).where(
                LeaveRequest.employee_id.in_(emp_ids),
                LeaveRequest.status == "APPROVED",
                LeaveRequest.from_date <= span_to,
                LeaveRequest.to_date >= span_from,
            )
        )
    ).all():
        d = max(start, span_from)
        while d <= min(end, span_to):
            on_leave.add((emp_id, d))
            d += timedelta(days=1)
    rows = [r for r in sw_rows if (r.employee_id, r.work_date) not in on_leave]

    # 5. Approved attended minutes at the worksite, split over each person's planned items.
    attended = await approved_attended_minutes(
        session, from_date, min(to_date, today), worksite_ids=[worksite.id]
    )
    approved_days = await approved_attendance_days(
        session, worksite.id, from_date, min(to_date, today - timedelta(days=1))
    )

    cells: dict[tuple[date, UUID], _Cell] = defaultdict(_Cell)

    def cell(d: date, item_id: UUID) -> _Cell:
        return cells[(d, item_id)]

    # Planned hours and people.
    planned_by_emp_day: dict[tuple[UUID, date], list[tuple[UUID, Decimal]]] = defaultdict(list)
    for r in rows:
        hours = Decimal(r.assigned_hours or 0)
        planned_by_emp_day[(r.employee_id, r.work_date)].append((r.job_item_id, hours))
        if not (from_date <= r.work_date <= to_date):
            continue
        c = cell(r.work_date, r.job_item_id)
        c.planned += hours
        c.staff.add(r.employee_id)
        if (r.employee_id, r.work_date) in approved_days:
            c.approved = True
        person = c.people.get(r.employee_id)
        if person is None:
            c.people[r.employee_id] = CalendarPerson(
                employee_id=r.employee_id,
                tally_id=r.tally_id,
                name=r.name,
                hours=hours,
                is_cover=bool(r.is_weekly_off_cover or r.original_employee_id),
                covers_for_tally_id=r.original_tally_id,
            )
        else:
            person.hours += hours

    # Required hours.
    rows_by_occ: dict[UUID, list] = defaultdict(list)
    loose_by_item: dict[UUID, list] = defaultdict(list)
    for r in rows:
        (rows_by_occ[r.occurrence_id] if r.occurrence_id else loose_by_item[r.job_item_id]).append(
            r
        )
    taken_loose: set[UUID] = set()
    for o in sorted(occs, key=lambda o: (o.window_start, o.slot_index)):
        required = Decimal(o.required_staff_count) * Decimal(o.required_hours_per_staff)
        if not is_windowed(o.window_start, o.window_end):
            d = o.due_date or o.window_start
            if from_date <= d <= to_date:
                c = cell(d, o.job_item_id)
                c.required += required
                c.req_staff += o.required_staff_count
            continue
        linked = list(rows_by_occ.get(o.id, []))
        if not linked:
            # Rows without an occurrence link: the first free ones inside this window.
            for r in loose_by_item.get(o.job_item_id, []):
                if r.id not in taken_loose and o.window_start <= r.work_date <= o.window_end:
                    linked.append(r)
                    taken_loose.add(r.id)
        planned_by_day: dict[date, Decimal] = defaultdict(lambda: _ZERO)
        for r in linked:
            planned_by_day[r.work_date] += Decimal(r.assigned_hours or 0)
        if linked:
            for d, share in spread_window_requirement(required, dict(planned_by_day)).items():
                if from_date <= d <= to_date:
                    c = cell(d, o.job_item_id)
                    c.required += share
                    c.req_staff = max(c.req_staff, o.required_staff_count)
        elif o.window_end < today:
            if from_date <= o.window_end <= to_date:
                c = cell(o.window_end, o.job_item_id)
                c.required += required
                c.req_staff += o.required_staff_count
        else:
            window = CalendarDueWindow(window_start=o.window_start, window_end=o.window_end)
            for d in due_marker_days(o.window_start, o.window_end, o.due_date, today):
                if from_date <= d <= to_date:
                    cell(d, o.job_item_id).due.append(window)

    unassigned: dict[date, Decimal] = defaultdict(lambda: _ZERO)
    for emp_id, _ws, d, minutes in attended:
        hours = Decimal(minutes) / _HOURS
        plan = planned_by_emp_day.get((emp_id, d), [])
        total = sum((h for _, h in plan), _ZERO)
        if total <= _ZERO:
            unassigned[d] += hours
            continue
        for item_id, h in plan:
            share = hours * h / total
            c = cell(d, item_id)
            c.attended += share
            person = c.people.get(emp_id)
            if person is not None:
                person.attended_hours += share

    # Assemble.
    days: list[CalendarDay] = []
    totals = CalendarTotals()
    d = from_date
    while d <= to_date:
        item_days: list[CalendarItemDay] = []
        req = plan_h = att = _ZERO
        due_marker = approved = False
        for item in items:
            c = cells.get((d, item.id))
            if c is None:
                continue
            item_days.append(
                CalendarItemDay(
                    job_item_id=item.id,
                    status=day_status(d, today, c.required, c.planned, c.attended, c.approved),
                    required_staff=c.req_staff,
                    planned_staff=len(c.staff),
                    required_hours=_q(c.required),
                    planned_hours=_q(c.planned),
                    attended_hours=_q(c.attended),
                    has_approved_attendance=c.approved,
                    due_windows=c.due,
                    people=sorted(
                        (
                            p.model_copy(
                                update={
                                    "hours": _q(p.hours),
                                    "attended_hours": _q(p.attended_hours),
                                }
                            )
                            for p in c.people.values()
                        ),
                        key=lambda p: p.tally_id,
                    ),
                )
            )
            req += c.required
            plan_h += c.planned
            att += c.attended
            approved = approved or c.approved
            due_marker = due_marker or bool(c.due)
        un = unassigned.get(d, _ZERO)
        approved = approved or un > _ZERO
        status = day_status(d, today, req, plan_h, att + un, approved)
        days.append(
            CalendarDay(
                date=d,
                status=status,
                required_hours=_q(req),
                planned_hours=_q(plan_h),
                attended_hours=_q(att),
                unassigned_attended_hours=_q(un),
                has_approved_attendance=approved,
                due_marker=due_marker,
                items=item_days,
            )
        )
        totals.required_hours += req
        totals.planned_hours += plan_h
        totals.done_hours += att + un
        totals.gap_days += 1 if status == GAP else 0
        d += timedelta(days=1)

    totals.required_hours = _q(totals.required_hours)
    totals.planned_hours = _q(totals.planned_hours)
    totals.done_hours = _q(totals.done_hours)
    return WorksiteCalendarResponse(
        worksite_id=worksite.id,
        from_date=from_date,
        to_date=to_date,
        today=today,
        items=[
            CalendarItem(
                id=i.id,
                sub_item_code=i.sub_item_code,
                staff_grade_description=i.staff_grade_description,
                frequency_unit=i.frequency_unit,
            )
            for i in items
        ],
        days=days,
        totals=totals,
    )
