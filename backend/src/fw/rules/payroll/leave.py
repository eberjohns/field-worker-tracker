"""Leave in payroll (DEC-80, owner 9 Dec 2026; pending client confirmation, C7).

Leave counts the worker's **working days** only: their weekly off and the public holidays of
their country inside the leave are not leave days. The deduction for unpaid leave is never more
than the month's basic salary."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, timedelta
from decimal import Decimal


def leave_working_days(
    leave_start: date,
    leave_end: date,
    period_start: date,
    period_end: date,
    *,
    weekly_off_day: str | None,
    holidays: Collection[date],
) -> int:
    """The leave's days inside the period, less the weekly off day (``MONDAY`` .. ``SUNDAY``;
    ``None``: no weekly off) and public holidays."""
    start, end = max(leave_start, period_start), min(leave_end, period_end)
    off = (weekly_off_day or "").strip().upper()
    count = 0
    day = start
    while day <= end:
        if day.strftime("%A").upper() != off and day not in holidays:
            count += 1
        day += timedelta(days=1)
    return count


def capped_unpaid_leave_hours(hours: Decimal, divisor: Decimal) -> Decimal:
    """Unpaid leave hours to deduct: at most ``divisor`` hours, since the deduction is
    hours x basic / divisor, so the leave never takes more than the month's basic."""
    return min(hours, divisor) if divisor > 0 else hours
