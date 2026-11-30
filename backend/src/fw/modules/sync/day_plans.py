"""DAY_PLAN resolution, shared by the snapshot and the change log.

One rule decides what a phone shows for a date (``docs/mobile/sync-contract.md``, DAY_PLAN), in
this order:

1. approved leave covering the date: ``LEAVE``;
2. a public holiday of the worker's country: ``SKIPPED``, marker ``PUBLIC_HOLIDAY``;
3. scheduled work (a non-cancelled row, or a Base Planner template entry on a date with no row):
   ``WORKING`` with the planned times from the time rules and the alarm time;
4. the worker's weekly off day: ``OFF``, marker ``WEEKLY_OFF``;
5. otherwise ``FREE``.

The snapshot builds every date of the window with it; the change-log listeners (holiday added,
moved or removed; scheduled work changed) re-resolve only the dates that changed, so an
incremental sync ends with the same DAY_PLAN a full sync would send (owner, 30 Nov 2026, O6).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.jobs import JobItem, Worksite
from fw.modules.org import Employee
from fw.modules.scheduling import BaseRosterEntry, BaseRosterTemplate, LeaveRequest, ScheduledWork
from fw.modules.settings import PublicHoliday, SettingsService, TimeRule
from fw.modules.sync.schemas import DayPlanPayload, DayPlanPlannedTimes
from fw.rules.scheduling import INT_TO_WEEKDAY

SYNC_WINDOW_DAYS = 30  # the snapshot's window: today .. today + 30
_ID_CHUNK = 5000


def subtract_minutes(time_str: str, minutes_to_subtract: int) -> str:
    """Subtract minutes from an 'HH:MM' time, wrapping past midnight."""
    hours, minutes = (int(p) for p in time_str.split(":")[:2])
    dt = datetime(2026, 1, 1, hours, minutes, tzinfo=UTC) - timedelta(minutes=minutes_to_subtract)
    return dt.strftime("%H:%M")


def parse_int_setting(val: Any, default: int) -> int:
    if isinstance(val, dict):
        val = val.get("value", default)
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def blueprint_entry_matches(entry: BaseRosterEntry, tmpl: BaseRosterTemplate, day: date) -> bool:
    """Whether a Base Planner template entry gives the worker work on ``day``."""
    if tmpl.start_date and tmpl.start_date > day:
        return False
    if tmpl.end_date and tmpl.end_date < day:
        return False
    dow = INT_TO_WEEKDAY[day.weekday()]
    mask = (entry.weekday_mask or "").upper()
    if mask in ("ALL", dow):
        return True
    parts = mask.split("_")
    return len(parts) == 2 and parts[1] == dow and parts[0] == f"W{(day.day - 1) // 7 + 1}"


def planned_times(time_rules: Sequence[TimeRule], day: date) -> DayPlanPlannedTimes:
    """Planned times for a working day: the first active rule covering the date, else defaults."""
    acc_start, site_start, break_mins, site_end, acc_end = "05:00", "06:00", 30, "15:30", "17:00"
    for r in time_rules:
        if r.start_date and r.end_date and not (r.start_date <= day <= r.end_date):
            continue
        if r.accommodation_start:
            acc_start = r.accommodation_start.strftime("%H:%M")
        if r.first_site_start:
            site_start = r.first_site_start.strftime("%H:%M")
        if r.break_minutes is not None:
            break_mins = r.break_minutes
        if r.last_site_end:
            site_end = r.last_site_end.strftime("%H:%M")
        if r.accommodation_end:
            acc_end = r.accommodation_end.strftime("%H:%M")
        break
    return DayPlanPlannedTimes(
        accommodation_start=acc_start,
        first_site_start=site_start,
        break_minutes=break_mins,
        last_site_end=site_end,
        accommodation_end=acc_end,
    )


def resolve_day_plan(
    day: date,
    *,
    is_leave: bool,
    is_holiday: bool,
    is_scheduled: bool,
    weekly_off_day: str | None,
    time_rules: Sequence[TimeRule],
    alarm_lead_minutes: int,
) -> DayPlanPayload:
    """The DAY_PLAN for one worker and date (the order is in the module docstring)."""
    day_str = day.isoformat()
    if is_leave:
        return DayPlanPayload(work_date=day_str, status="LEAVE")
    if is_holiday:
        return DayPlanPayload(work_date=day_str, status="SKIPPED", marker="PUBLIC_HOLIDAY")
    if is_scheduled:
        planned = planned_times(time_rules, day)
        return DayPlanPayload(
            work_date=day_str,
            status="WORKING",
            planned=planned,
            standard_hours=8,
            alarm_time=subtract_minutes(planned.accommodation_start, alarm_lead_minutes),
        )
    if day.strftime("%A").upper() == (weekly_off_day or "FRIDAY").upper():
        return DayPlanPayload(work_date=day_str, status="OFF", marker="WEEKLY_OFF")
    return DayPlanPayload(work_date=day_str, status="FREE")


async def alarm_lead_minutes(session: AsyncSession, country: str) -> int:
    raw = await SettingsService.get_setting(
        session, key="alarm_lead_minutes", country=country, default=None
    )
    if raw is None:
        raw = await SettingsService.get_setting(
            session, key="day_plan_alarm_lead_minutes", country=country, default=30
        )
    return parse_int_setting(raw, 30)


async def country_time_rules(session: AsyncSession, country: str) -> list[TimeRule]:
    return list(
        (
            await session.execute(
                select(TimeRule).where(
                    TimeRule.is_active.is_(True),
                    or_(TimeRule.country == country, TimeRule.country.is_(None)),
                )
            )
        )
        .scalars()
        .all()
    )


def _chunks(ids: list[UUID]) -> list[list[UUID]]:
    return [ids[i : i + _ID_CHUNK] for i in range(0, len(ids), _ID_CHUNK)]


async def resolve_day_plans(
    session: AsyncSession, employees: Sequence[Employee], dates: Iterable[date]
) -> dict[tuple[UUID, date], DayPlanPayload]:
    """DAY_PLANs for many workers and dates, with the snapshot's rule.

    A fixed number of queries per country and per 5,000 workers, whatever the number of dates.
    """
    days = sorted(set(dates))
    if not employees or not days:
        return {}
    first, last = days[0], days[-1]
    ids = [e.id for e in employees]

    leave: set[tuple[UUID, date]] = set()
    rows: dict[UUID, set[date]] = defaultdict(set)
    cancelled: dict[UUID, set[date]] = defaultdict(set)
    blueprints: dict[UUID, list[tuple[BaseRosterEntry, BaseRosterTemplate]]] = defaultdict(list)
    for chunk in _chunks(ids):
        for emp_id, start, end in (
            await session.execute(
                select(
                    LeaveRequest.employee_id, LeaveRequest.from_date, LeaveRequest.to_date
                ).where(
                    LeaveRequest.employee_id.in_(chunk),
                    LeaveRequest.status == "APPROVED",
                    LeaveRequest.from_date <= last,
                    LeaveRequest.to_date >= first,
                )
            )
        ).all():
            leave.update((emp_id, d) for d in days if start <= d <= end)
        for emp_id, work_date, status in (
            await session.execute(
                select(
                    ScheduledWork.employee_id, ScheduledWork.work_date, ScheduledWork.status
                ).where(
                    ScheduledWork.employee_id.in_(chunk),
                    ScheduledWork.work_date.in_(days),
                )
            )
        ).all():
            (cancelled if status == "CANCELLED" else rows)[emp_id].add(work_date)
        for entry, tmpl in (
            await session.execute(
                select(BaseRosterEntry, BaseRosterTemplate)
                .join(BaseRosterTemplate, BaseRosterEntry.template_id == BaseRosterTemplate.id)
                .join(JobItem, BaseRosterTemplate.job_item_id == JobItem.id)
                .join(Worksite, JobItem.worksite_id == Worksite.id)
                .where(
                    BaseRosterEntry.employee_id.in_(chunk),
                    BaseRosterTemplate.is_active.is_(True),
                    JobItem.is_active.is_(True),
                    Worksite.is_active.is_(True),
                )
            )
        ).all():
            blueprints[entry.employee_id].append((entry, tmpl))

    by_country: dict[str, list[Employee]] = defaultdict(list)
    for e in employees:
        by_country[e.country].append(e)

    plans: dict[tuple[UUID, date], DayPlanPayload] = {}
    for country, people in by_country.items():
        holidays = set(
            (
                await session.execute(
                    select(PublicHoliday.holiday_date).where(
                        PublicHoliday.country == country,
                        PublicHoliday.holiday_date.in_(days),
                    )
                )
            )
            .scalars()
            .all()
        )
        rules = await country_time_rules(session, country)
        lead = await alarm_lead_minutes(session, country)
        for e in people:
            for d in days:
                scheduled = d in rows[e.id] or (
                    d not in cancelled[e.id]
                    and any(blueprint_entry_matches(en, t, d) for en, t in blueprints[e.id])
                )
                plans[(e.id, d)] = resolve_day_plan(
                    d,
                    is_leave=(e.id, d) in leave,
                    is_holiday=d in holidays,
                    is_scheduled=scheduled,
                    weekly_off_day=e.weekly_off_day,
                    time_rules=rules,
                    alarm_lead_minutes=lead,
                )
    return plans


def in_sync_window(day: date, today: date) -> bool:
    return today <= day <= today + timedelta(days=SYNC_WINDOW_DAYS)
