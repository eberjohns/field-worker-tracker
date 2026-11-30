"""Worksite calendar: the status of one day (or one job item on one day), Batch 10 C.

Statuses (owner, 30 Nov 2026):
- NOT_APPLICABLE: nothing required that day (no occurrence or window falls on it).
- GAP: staff-hours are required and nothing is planned.
- PARTLY_COVERED: planned < required.
- COVERED: planned >= required (today or later, or a past day without approved attendance yet).
- DONE: a past day whose approved attended hours >= required.

A past day that has approved attendance but less than required is PARTLY_COVERED: the
attendance is final, so the plan no longer counts. Weekly-off and leave covers count as planned
(the caller adds cover rows and leaves out the absent person's own row).

Windowed items (monthly and longer):
- a scheduled window puts its requirement on the scheduled days, in proportion to the hours
  planned on each, so every scheduled day of the window shows the window's coverage;
- an unscheduled window that is still open requires nothing on any day; the days of its "due
  week" carry a marker instead (``due_marker_days``);
- an unscheduled window that has ended is a GAP on its last day.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

NOT_APPLICABLE = "NOT_APPLICABLE"
GAP = "GAP"
PARTLY_COVERED = "PARTLY_COVERED"
COVERED = "COVERED"
DONE = "DONE"

STATUSES = (NOT_APPLICABLE, GAP, PARTLY_COVERED, COVERED, DONE)

# A window longer than a week is "windowed" (MONTH, QUARTER, YEAR); weekly windows are dated.
WINDOWED_MIN_DAYS = 8

_ZERO = Decimal("0")


def day_status(
    day: date,
    today: date,
    required_hours: Decimal,
    planned_hours: Decimal,
    attended_hours: Decimal,
) -> str:
    """The status of a day from its required, planned and approved attended hours."""
    if required_hours <= _ZERO:
        return NOT_APPLICABLE
    if day < today and attended_hours > _ZERO:
        return DONE if attended_hours >= required_hours else PARTLY_COVERED
    if planned_hours <= _ZERO:
        return GAP
    if planned_hours < required_hours:
        return PARTLY_COVERED
    return COVERED


def is_windowed(window_start: date, window_end: date) -> bool:
    return (window_end - window_start).days + 1 >= WINDOWED_MIN_DAYS


def spread_window_requirement(
    required_hours: Decimal, planned_by_day: dict[date, Decimal]
) -> dict[date, Decimal]:
    """A scheduled window's requirement over its scheduled days, in proportion to planned hours.

    Each day then shows the window's own coverage (planned/required is the same on every day).
    Days with planned hours of zero get nothing.
    """
    total = sum(planned_by_day.values(), _ZERO)
    if total <= _ZERO:
        return {}
    return {d: required_hours * h / total for d, h in planned_by_day.items() if h > _ZERO}


def due_marker_days(
    window_start: date, window_end: date, suggested: date | None, today: date
) -> list[date]:
    """Days of an open, unscheduled window that show the "due this week" marker.

    The week (Mon-Sun) of the suggested date, or of today once that has passed, clipped to the
    window. Empty when the window has ended.
    """
    if window_end < today:
        return []
    anchor = max(suggested or window_start, today, window_start)
    if anchor > window_end:
        return []
    monday = anchor - timedelta(days=anchor.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]
    return [d for d in days if window_start <= d <= window_end]
