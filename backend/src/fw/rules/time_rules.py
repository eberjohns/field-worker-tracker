"""Time rules: levels, precedence and the one resolver for a worker's day (DEC-71, ADR-012).

Owner decisions, 2 Dec 2026:

- **Levels**, most specific first: Employee > Drivers > Worksites > Company season > Company
  default. A Company rule without an end date is the company default and must set all five
  planned times; a Company rule with an end date is a season and may set only some. Each rule
  sets only the fields it fills; the rest come from the next level down. Within one level the
  rule that started later wins.
- **Mixed day** (the worker's scheduled sites fall under different Worksites rules): the start
  times (accommodation start, first site start) come from the rules of the day's first scheduled
  site, the end times (last site end, accommodation end) from the day's last scheduled site, and
  the break is the longest break among the day's sites.
- **Crew break** (the salary structure's break) is the break unless a Company season or
  Worksites rule in effect for one of the day's sites has a longer one; then the longer wins.
  An Employee or Drivers rule that sets a break is the most specific and wins outright.
- Points no rule sets come from the company default settings (``default_*``).

Attendance, the phone's DAY_PLAN (snapshot and change log) and the planners all call
``resolve_day_schedule``.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, time
from enum import StrEnum
from typing import Any
from uuid import UUID


class TimeRuleScope(StrEnum):
    """Who a rule applies to (stored as ``time_rules.scope_type``)."""

    COMPANY = "COMPANY"
    WORKSITES = "WORKSITES"
    DRIVERS = "DRIVERS"
    EMPLOYEE = "EMPLOYEE"


class TimeRuleLevel(StrEnum):
    """The five levels; a Company rule is a default or a season by its end date."""

    COMPANY_DEFAULT = "COMPANY_DEFAULT"
    COMPANY_SEASON = "COMPANY_SEASON"
    WORKSITES = "WORKSITES"
    DRIVERS = "DRIVERS"
    EMPLOYEE = "EMPLOYEE"


LEVEL_RANK: dict[TimeRuleLevel, int] = {
    TimeRuleLevel.COMPANY_DEFAULT: 1,
    TimeRuleLevel.COMPANY_SEASON: 2,
    TimeRuleLevel.WORKSITES: 3,
    TimeRuleLevel.DRIVERS: 4,
    TimeRuleLevel.EMPLOYEE: 5,
}

LEVEL_LABELS: dict[str, str] = {
    TimeRuleLevel.COMPANY_DEFAULT: "Company default",
    TimeRuleLevel.COMPANY_SEASON: "Company season",
    TimeRuleLevel.WORKSITES: "Worksites",
    TimeRuleLevel.DRIVERS: "Drivers",
    TimeRuleLevel.EMPLOYEE: "Employee",
}


def rule_level(scope_type: str | None, end_date: date | None) -> TimeRuleLevel | None:
    """The level of a rule; None for a scope that no longer exists (TEAM)."""
    scope = str(scope_type or "").upper()
    if scope == TimeRuleScope.COMPANY:
        return TimeRuleLevel.COMPANY_DEFAULT if end_date is None else TimeRuleLevel.COMPANY_SEASON
    if scope == TimeRuleScope.WORKSITES:
        return TimeRuleLevel.WORKSITES
    if scope == TimeRuleScope.DRIVERS:
        return TimeRuleLevel.DRIVERS
    if scope == TimeRuleScope.EMPLOYEE:
        return TimeRuleLevel.EMPLOYEE
    return None


@dataclass(frozen=True)
class TimeRuleDefinition:
    """Domain model of a time rule (BR-ST-01..05, DEC-03, DEC-41, DEC-71)."""

    id: UUID | str
    name: str
    country: str | None
    scope_type: TimeRuleScope | str
    start_date: date
    scope_employee_id: UUID | None = None
    end_date: date | None = None
    worksite_ids: frozenset[UUID] = frozenset()
    accommodation_start: time | None = None
    first_site_start: time | None = None
    break_minutes: int | None = None
    last_site_end: time | None = None
    accommodation_end: time | None = None
    standard_hours_change_minutes: int | None = None
    notes: str | None = None
    is_active: bool = True

    @property
    def level(self) -> TimeRuleLevel | None:
        return rule_level(str(self.scope_type), self.end_date)


@dataclass(frozen=True)
class WorkerContext:
    """What the resolver needs to know about the worker."""

    employee_id: UUID
    country: str
    is_driver: bool = False
    has_accommodation: bool = True


@dataclass
class WinningFieldSource:
    rule_id: UUID | str
    rule_name: str
    scope_type: str
    field_name: str
    value: Any
    level: str = ""
    worksite_id: UUID | None = None


@dataclass
class MatchedRuleExplanation:
    rule_id: UUID | str
    rule_name: str
    scope_type: str
    level: str
    is_match: bool
    status: str  # WON, PARTIAL_INHERITED, SHADOWED, EXCLUDED
    reasons: list[str] = field(default_factory=list)


BREAK_FROM_SALARY = "SALARY_STRUCTURE"
BREAK_FROM_TIME_RULE = "TIME_RULE"
BREAK_FROM_DEFAULT = "COMPANY_DEFAULT"


@dataclass
class ResolvedTimeSchedule:
    """Effective 5-point planned schedule of one worker's day, and where each point came from."""

    accommodation_start: time | None
    first_site_start: time | None
    break_minutes: int
    last_site_end: time | None
    accommodation_end: time | None
    planned_total_minutes: int
    planned_worked_minutes: int
    standard_hours_change_minutes: int
    has_accommodation: bool
    winning_rule_id: UUID | str | None
    winning_rule_name: str | None
    break_source: str = BREAK_FROM_TIME_RULE
    winning_sources: dict[str, WinningFieldSource] = field(default_factory=dict)
    matched_rules: list[MatchedRuleExplanation] = field(default_factory=list)
    site_ids: list[UUID] = field(default_factory=list)


def driver_planned_minutes(schedule: ResolvedTimeSchedule) -> int | None:
    """A driver's plan for a day with assigned work (DEC-76): the planned camp-to-camp day minus
    the break. None without planned accommodation times (then the site hours stay the plan).
    Attendance (the day's required minutes) and payroll (the Sched column) both use this."""
    if (
        schedule.has_accommodation
        and schedule.accommodation_start is not None
        and schedule.accommodation_end is not None
        and schedule.planned_total_minutes > schedule.break_minutes
    ):
        return schedule.planned_total_minutes - schedule.break_minutes
    return None


@dataclass(frozen=True)
class DefaultTimes:
    """Company default planned times (settings ``default_*``), used where no time rule sets one."""

    accommodation_start: time = time(5, 0)
    first_site_start: time = time(6, 0)
    break_minutes: int = 30
    last_site_end: time = time(15, 30)
    accommodation_end: time = time(17, 0)


def time_to_minutes(t: time | None) -> int | None:
    if t is None:
        return None
    return t.hour * 60 + t.minute


def time_diff_minutes(start: time | None, end: time | None) -> int:
    """Difference in minutes between two times on the same day (wrapping past midnight)."""
    if start is None or end is None:
        return 0
    diff = (time_to_minutes(end) or 0) - (time_to_minutes(start) or 0)
    return diff + 24 * 60 if diff < 0 else diff


# --- Company default rule (owner, 1 Dec 2026) --------------------------------------------------

#: The five planned points every company default rule must set.
DEFAULT_RULE_FIELDS: tuple[str, ...] = (
    "accommodation_start",
    "first_site_start",
    "break_minutes",
    "last_site_end",
    "accommodation_end",
)
START_FIELDS: tuple[str, ...] = ("accommodation_start", "first_site_start")
END_FIELDS: tuple[str, ...] = ("last_site_end", "accommodation_end")

#: The label of a time filled from the company default settings (`default_*`).
COMPANY_DEFAULT_SOURCE_ID = "COMPANY_DEFAULT"
COMPANY_DEFAULT_SOURCE_NAME = "Company default settings"
COMPANY_DEFAULT_SCOPE = "DEFAULT"


def is_default_rule(scope_type: str | None, end_date: date | None) -> bool:
    """A company default rule: a Company rule with no end date (the bottom level)."""
    return rule_level(scope_type, end_date) == TimeRuleLevel.COMPANY_DEFAULT


def missing_default_fields(rule: Any) -> list[str]:
    """The planned points a company default rule leaves empty (none for any other rule)."""
    if not is_default_rule(getattr(rule, "scope_type", None), getattr(rule, "end_date", None)):
        return []
    return [f for f in DEFAULT_RULE_FIELDS if getattr(rule, f, None) is None]


# --- The resolver -------------------------------------------------------------------------------


def _match(
    rule: TimeRuleDefinition, worker: WorkerContext, day: date, sites: set[UUID]
) -> list[str]:
    """Why ``rule`` does not apply to the worker's day (empty: it applies)."""
    reasons: list[str] = []
    if not rule.is_active:
        reasons.append("Rule is inactive")
    if rule.start_date > day:
        reasons.append(f"Starts after the day ({rule.start_date} > {day})")
    elif rule.end_date is not None and rule.end_date < day:
        reasons.append(f"Ended before the day ({rule.end_date} < {day})")
    if rule.country is not None and rule.country.upper() != worker.country.upper():
        reasons.append(f"Country mismatch ({rule.country} != {worker.country})")
    level = rule.level
    if level is None:
        reasons.append(f"Unknown level {rule.scope_type}")
    elif level == TimeRuleLevel.EMPLOYEE and rule.scope_employee_id != worker.employee_id:
        reasons.append("Applies to a different employee")
    elif level == TimeRuleLevel.DRIVERS and not worker.is_driver:
        reasons.append("Worker is not a driver")
    elif level == TimeRuleLevel.WORKSITES and not (rule.worksite_ids & sites):
        reasons.append("None of the day's scheduled sites")
    return reasons


def _order_key(rule: TimeRuleDefinition) -> tuple[int, int, str]:
    level = rule.level
    return (LEVEL_RANK[level] if level else 0, rule.start_date.toordinal(), str(rule.id))


def _source(
    rule: TimeRuleDefinition, name: str, value: Any, site: UUID | None
) -> WinningFieldSource:
    level = rule.level
    return WinningFieldSource(
        rule_id=rule.id,
        rule_name=rule.name,
        scope_type=str(rule.scope_type).upper(),
        field_name=name,
        value=value.strftime("%H:%M") if isinstance(value, time) else value,
        level=str(level) if level else "",
        worksite_id=site if level == TimeRuleLevel.WORKSITES else None,
    )


def _default_source(name: str, value: Any) -> WinningFieldSource:
    return WinningFieldSource(
        rule_id=COMPANY_DEFAULT_SOURCE_ID,
        rule_name=COMPANY_DEFAULT_SOURCE_NAME,
        scope_type=COMPANY_DEFAULT_SCOPE,
        field_name=name,
        value=value.strftime("%H:%M") if isinstance(value, time) else value,
        level=COMPANY_DEFAULT_SCOPE,
    )


def resolve_day_schedule(
    rules: Sequence[TimeRuleDefinition],
    worker: WorkerContext,
    day: date,
    site_ids: Sequence[UUID],
    defaults: DefaultTimes,
    salary_break_minutes: int | None = None,
) -> ResolvedTimeSchedule:
    """The planned schedule of ``worker`` on ``day`` (the rules are in the module docstring).

    ``site_ids``: the day's scheduled sites in order (first to last); empty on a day without
    scheduled work. ``defaults``: the company default settings in force on ``day``.
    ``salary_break_minutes``: the crew break of the worker's salary row, if any.
    """
    sites = list(dict.fromkeys(site_ids))
    site_set = set(sites)
    evaluations = [(r, _match(r, worker, day, site_set)) for r in rules]
    ordered = sorted((r for r, why in evaluations if not why), key=_order_key, reverse=True)

    def chain(site: UUID | None) -> list[TimeRuleDefinition]:
        return [
            r
            for r in ordered
            if r.level != TimeRuleLevel.WORKSITES or (site is not None and site in r.worksite_ids)
        ]

    def pick(name: str, site: UUID | None) -> tuple[Any, TimeRuleDefinition | None]:
        for r in chain(site):
            value = getattr(r, name)
            if value is not None:
                return value, r
        return None, None

    first = sites[0] if sites else None
    last = sites[-1] if sites else None
    values: dict[str, Any] = {}
    sources: dict[str, WinningFieldSource] = {}
    used: set[str] = set()

    for name, site in [(n, first) for n in START_FIELDS] + [(n, last) for n in END_FIELDS]:
        value, rule = pick(name, site)
        if rule is not None:
            values[name] = value
            sources[name] = _source(rule, name, value, site)
            used.add(str(rule.id))
    std_change, std_rule = pick("standard_hours_change_minutes", first)
    if std_rule is not None:
        sources["standard_hours_change_minutes"] = _source(
            std_rule, "standard_hours_change_minutes", std_change, first
        )
        used.add(str(std_rule.id))

    # The break.
    break_minutes: int = defaults.break_minutes
    brk_source: str = BREAK_FROM_DEFAULT
    personal = next(
        (
            r
            for r in ordered
            if r.level in (TimeRuleLevel.EMPLOYEE, TimeRuleLevel.DRIVERS)
            and r.break_minutes is not None
        ),
        None,
    )
    if personal is not None:
        break_minutes = int(personal.break_minutes or 0)
        brk_source = BREAK_FROM_TIME_RULE
        sources["break_minutes"] = _source(personal, "break_minutes", break_minutes, None)
        used.add(str(personal.id))
    else:
        candidates: list[tuple[int, TimeRuleDefinition, UUID | None]] = []
        for site in sites or [None]:
            value, rule = pick("break_minutes", site)
            if rule is not None:
                candidates.append((int(value), rule, site))
        longest = max(candidates, key=lambda c: c[0]) if candidates else None
        seasonal = [
            c
            for c in candidates
            if c[1].level in (TimeRuleLevel.COMPANY_SEASON, TimeRuleLevel.WORKSITES)
        ]
        longer = max(seasonal, key=lambda c: c[0]) if seasonal else None
        if salary_break_minutes is not None and salary_break_minutes > 0:
            if longer is not None and longer[0] > salary_break_minutes:
                chosen: tuple[int, TimeRuleDefinition, UUID | None] | None = longer
            else:
                chosen = None
                break_minutes = salary_break_minutes
                brk_source = BREAK_FROM_SALARY
        else:
            chosen = longest
            if chosen is None:
                break_minutes = defaults.break_minutes
                brk_source = BREAK_FROM_DEFAULT
                sources["break_minutes"] = _default_source("break_minutes", break_minutes)
        if chosen is not None:
            break_minutes = chosen[0]
            brk_source = BREAK_FROM_TIME_RULE
            sources["break_minutes"] = _source(chosen[1], "break_minutes", chosen[0], chosen[2])
            used.add(str(chosen[1].id))

    # Points no rule sets: the company default settings.
    for name in ("first_site_start", "last_site_end") + (
        ("accommodation_start", "accommodation_end") if worker.has_accommodation else ()
    ):
        if name not in values:
            values[name] = getattr(defaults, name)
            sources[name] = _default_source(name, values[name])

    acc_start = values.get("accommodation_start")
    first_site = values.get("first_site_start")
    last_site = values.get("last_site_end")
    acc_end = values.get("accommodation_end")
    if worker.has_accommodation and acc_start and acc_end:
        planned_total = time_diff_minutes(acc_start, acc_end)
    else:
        planned_total = time_diff_minutes(first_site, last_site)
    planned_worked = max(0, time_diff_minutes(first_site, last_site) - break_minutes)

    head = chain(first)
    winner = head[0] if head else None
    explanations: list[MatchedRuleExplanation] = []
    for r, why in evaluations:
        if why:
            status = "EXCLUDED"
        elif winner is not None and r.id == winner.id:
            status = "WON"
        elif str(r.id) in used:
            status = "PARTIAL_INHERITED"
        else:
            status = "SHADOWED"
        level = r.level
        explanations.append(
            MatchedRuleExplanation(
                rule_id=r.id,
                rule_name=r.name,
                scope_type=str(r.scope_type),
                level=str(level) if level else "",
                is_match=not why,
                status=status,
                reasons=why,
            )
        )

    return ResolvedTimeSchedule(
        accommodation_start=acc_start,
        first_site_start=first_site,
        break_minutes=break_minutes,
        last_site_end=last_site,
        accommodation_end=acc_end,
        planned_total_minutes=planned_total,
        planned_worked_minutes=planned_worked,
        standard_hours_change_minutes=int(std_change or 0),
        has_accommodation=worker.has_accommodation,
        winning_rule_id=winner.id if winner else None,
        winning_rule_name=winner.name if winner else COMPANY_DEFAULT_SOURCE_NAME,
        break_source=brk_source,
        winning_sources=sources,
        matched_rules=explanations,
        site_ids=sites,
    )


def planned_sources(
    schedule: ResolvedTimeSchedule, site_labels: dict[UUID, str] | None = None
) -> dict[str, Any]:
    """Where each planned point came from, for the attendance day view: a time rule (its id,
    name, level and, for a Worksites rule, the site), the company default settings, or (break
    only) the salary structure's crew break."""
    labels = site_labels or {}
    out: dict[str, Any] = {}
    for name in DEFAULT_RULE_FIELDS:
        if name == "break_minutes" and schedule.break_source == BREAK_FROM_SALARY:
            out[name] = {"kind": BREAK_FROM_SALARY, "label": "Salary structure (crew break)"}
            continue
        src = schedule.winning_sources.get(name)
        if src is None or src.scope_type == COMPANY_DEFAULT_SCOPE:
            if name.startswith("accommodation") and not schedule.has_accommodation:
                continue
            out[name] = {"kind": BREAK_FROM_DEFAULT, "label": COMPANY_DEFAULT_SOURCE_NAME}
            continue
        entry: dict[str, Any] = {
            "kind": BREAK_FROM_TIME_RULE,
            "label": src.rule_name,
            "rule_id": str(src.rule_id),
            "scope_type": src.scope_type,
            "level": src.level,
            "level_label": LEVEL_LABELS.get(src.level, src.level),
        }
        if src.worksite_id is not None:
            entry["worksite_id"] = str(src.worksite_id)
            if src.worksite_id in labels:
                entry["site"] = labels[src.worksite_id]
        out[name] = entry
    return out
