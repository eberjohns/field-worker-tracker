"""DAY_PLAN resolution, shared by the snapshot and the change log.

One rule decides what a phone shows for a date (``docs/mobile/sync-contract.md``, DAY_PLAN), in
this order:

1. approved leave covering the date: ``LEAVE``;
2. a public holiday with scheduled work: ``WORKING`` with the planned times and the alarm, as on
   any working day (holidays are worked as normal and paid as OT2), plus
   ``is_public_holiday: true`` and ``holiday_name`` (contract revision 1.3.0);
3. a public holiday without scheduled work: ``SKIPPED``, marker ``PUBLIC_HOLIDAY``;
4. scheduled work (a non-cancelled row, or a Base Planner template entry on a date with no row):
   ``WORKING``;
5. the worker's weekly off day: ``OFF``, marker ``WEEKLY_OFF``;
6. otherwise ``FREE``.

``is_public_holiday`` and ``holiday_name`` are set on every status when the date is a holiday of
the worker's country.

**Planned times** come from the shared resolver attendance uses (DEC-71,
``fw.rules.time_rules.resolve_day_schedule``): the levels Employee > Drivers > Worksites > Company
season > Company default, the day's scheduled sites in order (start times from the first site,
end times from the last, the longest site break), the crew break in the worker's salary row
unless a season or Worksites rule has a longer break, and the company default settings for any
point no rule sets. ``standard_hours`` is the salary row's
standard hours (8 without one) plus the rule's standard-hours change (for example Ramadan).

The snapshot builds every date of the window with ``resolve_day_plans``; the change-log listeners
(holiday added, moved or removed; scheduled work changed) re-resolve only the dates that changed,
so an incremental sync ends with the same DAY_PLAN a full sync sends (DEC-69).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.jobs import JobItem, Worksite
from fw.modules.org import Employee
from fw.modules.scheduling import BaseRosterEntry, BaseRosterTemplate, LeaveRequest, ScheduledWork
from fw.modules.settings import (
    PublicHoliday,
    SettingsService,
    country_time_rules,
    load_default_times,
    time_rule_definitions,
)
from fw.modules.sync.schemas import DayPlanPayload, DayPlanPlannedTimes
from fw.rules.scheduling import INT_TO_WEEKDAY
from fw.rules.time_rules import (
    DefaultTimes,
    ResolvedTimeSchedule,
    WorkerContext,
    resolve_day_schedule,
)

SYNC_WINDOW_DAYS = 30  # the snapshot's window: today .. today + 30
_ID_CHUNK = 5000
_DEFAULT_STANDARD_HOURS = Decimal("8")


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


def _hhmm(t: time | None, default: time) -> str:
    return (t or default).strftime("%H:%M")


@dataclass(frozen=True)
class PlannedDay:
    """The resolved planned times and standard hours of one working day."""

    planned: DayPlanPlannedTimes
    standard_hours: int


def plan_working_day(
    schedule: ResolvedTimeSchedule,
    defaults: DefaultTimes,
    *,
    salary_standard_hours: Decimal | None,
) -> PlannedDay:
    """The phone's planned times and standard hours for a resolved working day."""
    base = salary_standard_hours if salary_standard_hours is not None else _DEFAULT_STANDARD_HOURS
    standard_minutes = max(0, int(base * 60) + schedule.standard_hours_change_minutes)
    return PlannedDay(
        planned=DayPlanPlannedTimes(
            # The phone always gets five points; a worker without accommodation gets the
            # company defaults for the accommodation times (only the alarm uses them).
            accommodation_start=_hhmm(schedule.accommodation_start, defaults.accommodation_start),
            first_site_start=_hhmm(schedule.first_site_start, defaults.first_site_start),
            break_minutes=schedule.break_minutes,
            last_site_end=_hhmm(schedule.last_site_end, defaults.last_site_end),
            accommodation_end=_hhmm(schedule.accommodation_end, defaults.accommodation_end),
        ),
        standard_hours=round(standard_minutes / 60),
    )


def resolve_day_plan(
    day: date,
    *,
    is_leave: bool,
    holiday_name: str | None,
    is_scheduled: bool,
    weekly_off_day: str | None,
    working: PlannedDay | None,
    alarm_lead_minutes: int,
) -> DayPlanPayload:
    """The DAY_PLAN for one worker and date (the order is in the module docstring).

    ``working``: the planned day, needed when ``is_scheduled``.
    """
    day_str = day.isoformat()
    holiday = {"is_public_holiday": holiday_name is not None, "holiday_name": holiday_name}
    if is_leave:
        return DayPlanPayload(work_date=day_str, status="LEAVE", **holiday)
    if is_scheduled and working is not None:
        return DayPlanPayload(
            work_date=day_str,
            status="WORKING",
            planned=working.planned,
            standard_hours=working.standard_hours,
            alarm_time=subtract_minutes(working.planned.accommodation_start, alarm_lead_minutes),
            **holiday,
        )
    if holiday_name is not None:
        return DayPlanPayload(
            work_date=day_str, status="SKIPPED", marker="PUBLIC_HOLIDAY", **holiday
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


def _chunks(ids: list[UUID]) -> list[list[UUID]]:
    return [ids[i : i + _ID_CHUNK] for i in range(0, len(ids), _ID_CHUNK)]


def _salary_on(
    rows: list[tuple[date, Decimal | None, int | None]], day: date
) -> tuple[Decimal | None, int | None]:
    """The salary row in force on ``day`` (rows sorted by effective date): hours and break."""
    found: tuple[Decimal | None, int | None] = (None, None)
    for effective_from, hours, brk in rows:
        if effective_from > day:
            break
        found = (Decimal(hours) if hours is not None else None, brk)
    return found


async def _defaults_on(
    session: AsyncSession,
    cache: dict[tuple[str, date], DefaultTimes],
    country: str,
    day: date,
) -> DefaultTimes:
    """The company default times in force on ``day`` (dated settings), as attendance reads them."""
    if (country, day) not in cache:
        cache[(country, day)] = await load_default_times(session, country, as_of=day)
    return cache[(country, day)]


async def resolve_day_plans(
    session: AsyncSession, employees: Sequence[Employee], dates: Iterable[date]
) -> dict[tuple[UUID, date], DayPlanPayload]:
    """DAY_PLANs for many workers and dates.

    A fixed number of queries per country and per 5,000 workers, plus the dated company default
    settings once per country and working date.
    """
    days = sorted(set(dates))
    if not employees or not days:
        return {}
    first, last = days[0], days[-1]
    ids = [e.id for e in employees]

    leave: set[tuple[UUID, date]] = set()
    rows: dict[UUID, set[date]] = defaultdict(set)
    # The day's scheduled sites in order (DEC-71: first and last site decide start and end).
    row_sites: dict[tuple[UUID, date], list[tuple[int, str, UUID]]] = defaultdict(list)
    cancelled: dict[UUID, set[date]] = defaultdict(set)
    blueprints: dict[UUID, list[tuple[BaseRosterEntry, BaseRosterTemplate, UUID]]] = defaultdict(
        list
    )
    salaries: dict[UUID, list[tuple[date, Decimal | None, int | None]]] = defaultdict(list)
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
        for sw_id, emp_id, work_date, status, site_id, seq in (
            await session.execute(
                select(
                    ScheduledWork.id,
                    ScheduledWork.employee_id,
                    ScheduledWork.work_date,
                    ScheduledWork.status,
                    ScheduledWork.worksite_id,
                    ScheduledWork.sequence,
                ).where(
                    ScheduledWork.employee_id.in_(chunk),
                    ScheduledWork.work_date.in_(days),
                )
            )
        ).all():
            (cancelled if status == "CANCELLED" else rows)[emp_id].add(work_date)
            if status != "CANCELLED":
                row_sites[(emp_id, work_date)].append((seq or 0, str(sw_id), site_id))
        for entry, tmpl, bp_site in (
            await session.execute(
                select(BaseRosterEntry, BaseRosterTemplate, JobItem.worksite_id)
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
            blueprints[entry.employee_id].append((entry, tmpl, bp_site))
        # The crew break and standard hours live in the salary row (DEC-03), read as attendance
        # reads them.
        for emp_id, effective_from, hours, brk in (
            await session.execute(
                text(
                    "SELECT employee_id, effective_from, standard_hours, break_minutes "
                    "FROM employee_salary WHERE employee_id = ANY(:ids) "
                    "AND effective_from <= :last ORDER BY effective_from"
                ),
                {"ids": chunk, "last": last},
            )
        ).all():
            salaries[emp_id].append((effective_from, hours, brk))

    by_country: dict[str, list[Employee]] = defaultdict(list)
    for e in employees:
        by_country[e.country].append(e)

    plans: dict[tuple[UUID, date], DayPlanPayload] = {}
    dated_defaults: dict[tuple[str, date], DefaultTimes] = {}
    for country, people in by_country.items():
        holidays: dict[date, str] = {
            d: name
            for d, name in (
                await session.execute(
                    select(PublicHoliday.holiday_date, PublicHoliday.name).where(
                        PublicHoliday.country == country,
                        PublicHoliday.holiday_date.in_(days),
                    )
                )
            ).all()
        }
        rules = time_rule_definitions(await country_time_rules(session, country))
        lead = await alarm_lead_minutes(session, country)
        for e in people:
            worker = WorkerContext(
                employee_id=e.id,
                country=country,
                is_driver=bool(e.is_driver),
                has_accommodation=e.accommodation_id is not None,
            )
            for d in days:
                if d in rows[e.id]:
                    sites = [s for _q, _i, s in sorted(row_sites[(e.id, d)])]
                    scheduled = True
                else:
                    sites = (
                        []
                        if d in cancelled[e.id]
                        else [
                            s for en, t, s in blueprints[e.id] if blueprint_entry_matches(en, t, d)
                        ]
                    )
                    scheduled = bool(sites)
                is_leave = (e.id, d) in leave
                working = None
                if scheduled and not is_leave:
                    hours, brk = _salary_on(salaries[e.id], d)
                    defaults = await _defaults_on(session, dated_defaults, country, d)
                    schedule = resolve_day_schedule(rules, worker, d, sites, defaults, brk)
                    working = plan_working_day(schedule, defaults, salary_standard_hours=hours)
                plans[(e.id, d)] = resolve_day_plan(
                    d,
                    is_leave=is_leave,
                    holiday_name=holidays.get(d),
                    is_scheduled=scheduled,
                    weekly_off_day=e.weekly_off_day,
                    working=working,
                    alarm_lead_minutes=lead,
                )
    return plans


def in_sync_window(day: date, today: date) -> bool:
    return today <= day <= today + timedelta(days=SYNC_WINDOW_DAYS)
