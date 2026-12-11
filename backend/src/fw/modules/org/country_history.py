"""The country a worker belonged to on a date (DEC-86).

A move to another country takes effect on the 1st of a month. When it applies, the employee's
``country`` becomes the new one and a COUNTRY row is written to ``employee_attribute_history``
(old value, new value, effective date). ``employees.country`` is therefore always the country in
force today; a day **before** a move takes the ``old_value`` of the first move dated after it.

Everything that works on a past day reads the country through here, so a move never changes a
past day or a past payroll month: attendance recalculation, late phone events, day close
catch-up, payroll drafts, attendance times and the attendance reports. A worker who never moved
has no COUNTRY rows and keeps ``employees.country`` for every date.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.org.models import Employee, EmployeeAttributeHistory

COUNTRY_ATTRIBUTE = "COUNTRY"


def employee_country_on(day: Any, employee_id: Any = None, current: Any = None) -> Any:
    """A SQL expression: the worker's country on ``day`` (a date or a date column).

    ``employee_id`` and ``current`` default to ``Employee.id`` and ``Employee.country``, so
    the enclosing query must select from ``employees``; pass other columns to use it elsewhere.
    """
    h = EmployeeAttributeHistory
    emp_id = Employee.id if employee_id is None else employee_id
    now = Employee.country if current is None else current
    first_later_move = (
        select(h.old_value)
        .where(
            h.employee_id == emp_id,
            h.attribute_name == COUNTRY_ATTRIBUTE,
            h.effective_from > day,
        )
        .order_by(h.effective_from, h.created_at)
        .limit(1)
        .correlate_except(h)
        .scalar_subquery()
    )
    return func.coalesce(first_later_move, now)


def row_country_on(employee_id: Any, day: Any) -> Any:
    """``employee_country_on`` for a query on another table (site visits, gaps): the worker
    and the date are that table's columns; the current country is looked up."""
    current = (
        select(Employee.country)
        .where(Employee.id == employee_id)
        .correlate_except(Employee)
        .scalar_subquery()
    )
    return employee_country_on(day, employee_id=employee_id, current=current)


class CountryTimeline:
    """The moves of some workers, loaded once, for many (worker, date) questions."""

    def __init__(self, moves: dict[UUID, list[tuple[date, str | None]]]) -> None:
        self._moves = moves  # per worker: (effective_from, old_value), by date

    @classmethod
    async def load(cls, session: AsyncSession, employee_ids: Iterable[UUID]) -> CountryTimeline:
        ids = list({e for e in employee_ids if e is not None})
        moves: dict[UUID, list[tuple[date, str | None]]] = {}
        if ids:
            h = EmployeeAttributeHistory
            rows = await session.execute(
                select(h.employee_id, h.effective_from, h.old_value)
                .where(h.employee_id.in_(ids), h.attribute_name == COUNTRY_ATTRIBUTE)
                .order_by(h.effective_from, h.created_at)
            )
            for emp_id, eff, old in rows.all():
                moves.setdefault(emp_id, []).append((eff, old))
        return cls(moves)

    def on(self, employee_id: UUID, current: str | None, day: date) -> str | None:
        """The country on ``day``; ``current`` is the worker's ``employees.country``."""
        for eff, old in self._moves.get(employee_id, ()):
            if eff > day:
                return old
        return current


async def country_on(
    session: AsyncSession, employee_id: UUID, current: str | None, day: date
) -> str | None:
    """One worker's country on one day."""
    return (await CountryTimeline.load(session, [employee_id])).on(employee_id, current, day)
