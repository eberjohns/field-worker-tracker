"""Joiners and leavers (DEC-90, owner answer O11, 16 Dec 2026).

A worker is in a month's payroll for the days they were employed in it: from their join date up
to their last working day (``Employee.employment_end_date``). Their fixed monthly pay (the salary
portion: basic and every fixed allowance) and the employer's monthly provisions are prorated by
calendar days: amount / days in the month x days employed. Hourly rates (overtime, deductions)
still come from the full basic.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fw.rules.payroll.formulas import round_money


def employed_period(
    period_start: date,
    period_end: date,
    join_date: date | None,
    last_working_day: date | None,
) -> tuple[date, date] | None:
    """The days of the month the worker was employed, as (first, last), or None for none.

    No join date: employed from before the month. No last working day: still employed."""
    first = max(period_start, join_date) if join_date else period_start
    last = min(period_end, last_working_day) if last_working_day else period_end
    return (first, last) if first <= last else None


def days_in(first: date, last: date) -> int:
    """Calendar days from ``first`` to ``last``, both included."""
    return (last - first).days + 1


def prorated(amount: Decimal, days_employed: int, days_in_month: int) -> Decimal:
    """``amount`` for ``days_employed`` of ``days_in_month`` calendar days, to the cent (half
    up). A whole month returns the amount itself, so full-month pay never changes."""
    if days_employed >= days_in_month:
        return round_money(amount)
    if days_employed <= 0:
        return Decimal("0.00")
    return round_money(Decimal(amount) * Decimal(days_employed) / Decimal(days_in_month))
