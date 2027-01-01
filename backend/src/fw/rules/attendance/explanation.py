"""When a day needs a supervisor's explanation (owner, 2 Jan 2027; client feedback 22 Dec 2026).

The client: "Require supervisors to provide explanations whenever planned and actual working
hours, start time, end time or break duration vary beyond permitted limits." The owner's rule:

- Four per-country settings, 15 minutes each by default, either way (late or early, over or
  under): ``explanation_limit_worked_minutes`` (worked vs required, the engine's variation),
  ``explanation_limit_start_minutes``, ``explanation_limit_end_minutes`` and
  ``explanation_limit_break_minutes``.
- Start and end: a driver's are the accommodation departure and return (camp to camp, DEC-49);
  everyone else's the first site entry and the last site exit. Compared in the country's time.
- A day beyond a limit can't be approved until the supervisor, or anyone above them, writes an
  Explanation comment. Rejecting stays possible.

Pure: no I/O.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

EXPLANATION_REQUIRED = "EXPLANATION_REQUIRED"
EXPLANATION_COMMENT_TYPE = "EXPLANATION"
# Who may explain: the crew supervisor or anyone above (owner, 2 Jan 2027).
EXPLAINER_ROLES: frozenset[str] = frozenset({"SUPERVISOR", "SUPERINTENDENT", "ENGINEER", "ADMIN"})

LIMIT_KEYS: dict[str, str] = {
    "WORKED": "explanation_limit_worked_minutes",
    "START": "explanation_limit_start_minutes",
    "END": "explanation_limit_end_minutes",
    "BREAK": "explanation_limit_break_minutes",
}
DEFAULT_LIMIT_MINUTES = 15


@dataclass(frozen=True)
class ExplanationLimits:
    worked: int = DEFAULT_LIMIT_MINUTES
    start: int = DEFAULT_LIMIT_MINUTES
    end: int = DEFAULT_LIMIT_MINUTES
    break_: int = DEFAULT_LIMIT_MINUTES


@dataclass(frozen=True)
class DayTimes:
    """The calculation's planned and actual values this rule reads."""

    work_date: date
    is_driver: bool
    worked_minutes: int
    required_minutes: int
    planned_break_minutes: int
    break_minutes_used: int
    planned_start: time | None  # accommodation departure (driver) or first site start
    planned_end: time | None  # accommodation return (driver) or last site end
    actual_start: datetime | None  # aware
    actual_end: datetime | None  # aware


@dataclass(frozen=True)
class ExplanationReason:
    kind: str  # WORKED, START, END, BREAK
    minutes: int  # signed: positive = later / more
    limit: int

    @property
    def text(self) -> str:
        m = abs(self.minutes)
        if self.kind == "WORKED":
            return f"worked {m} min {'more' if self.minutes > 0 else 'less'} than required"
        if self.kind == "START":
            return f"started {m} min {'late' if self.minutes > 0 else 'early'}"
        if self.kind == "END":
            return f"finished {m} min {'late' if self.minutes > 0 else 'early'}"
        return f"break {m} min {'longer' if self.minutes > 0 else 'shorter'} than planned"


def _minutes_from_plan(
    actual: datetime | None, planned: time | None, day: date, tz: ZoneInfo, next_day: bool
) -> int | None:
    if actual is None or planned is None:
        return None
    planned_at = datetime.combine(day + timedelta(days=1 if next_day else 0), planned, tzinfo=tz)
    return round((actual - planned_at).total_seconds() / 60)


def explanation_reasons(
    day: DayTimes, limits: ExplanationLimits, tz: ZoneInfo
) -> list[ExplanationReason]:
    """What varies beyond its limit; [] when the day needs no explanation."""
    out: list[ExplanationReason] = []
    worked = day.worked_minutes - day.required_minutes
    if abs(worked) > limits.worked:
        out.append(ExplanationReason("WORKED", worked, limits.worked))
    start = _minutes_from_plan(day.actual_start, day.planned_start, day.work_date, tz, False)
    if start is not None and abs(start) > limits.start:
        out.append(ExplanationReason("START", start, limits.start))
    # An end at or before the start is the next morning (overnight), as in the decision window.
    overnight = (
        day.planned_start is not None
        and day.planned_end is not None
        and day.planned_end <= day.planned_start
    )
    end = _minutes_from_plan(day.actual_end, day.planned_end, day.work_date, tz, overnight)
    if end is not None and abs(end) > limits.end:
        out.append(ExplanationReason("END", end, limits.end))
    brk = day.break_minutes_used - day.planned_break_minutes
    if abs(brk) > limits.break_:
        out.append(ExplanationReason("BREAK", brk, limits.break_))
    return out


def limits_from_settings(values: dict[str, object]) -> ExplanationLimits:
    """Build the limits from setting values keyed by ``LIMIT_KEYS``; a missing or bad one is 15."""

    def pick(kind: str) -> int:
        raw = values.get(LIMIT_KEYS[kind])
        try:
            v = int(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return DEFAULT_LIMIT_MINUTES
        return v if v >= 0 else DEFAULT_LIMIT_MINUTES

    return ExplanationLimits(pick("WORKED"), pick("START"), pick("END"), pick("BREAK"))


def has_explanation(comments: list[tuple[str, str | None]]) -> bool:
    """``comments``: (comment_type, author role). An Explanation by a supervisor or above."""
    return any(
        ctype == EXPLANATION_COMMENT_TYPE and (role or "").upper() in EXPLAINER_ROLES
        for ctype, role in comments
    )
