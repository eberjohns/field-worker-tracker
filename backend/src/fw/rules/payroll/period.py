"""Payroll periods (DEC-79, owner 9 Dec 2026): a payroll run covers exactly one calendar month
of one country, from the 1st to the month's last day."""

from __future__ import annotations

from calendar import monthrange
from datetime import date


def month_bounds(year: int, month: int) -> tuple[date, date]:
    """The first and last day of a calendar month."""
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def is_calendar_month(start: date, end: date) -> bool:
    """Whether ``start`` to ``end`` is exactly one calendar month."""
    return (start, end) == month_bounds(start.year, start.month)


def periods_overlap(a_start: date, a_end: date, b_start: date, b_end: date) -> bool:
    """Whether two inclusive date ranges share at least one day."""
    return a_start <= b_end and b_start <= a_end
