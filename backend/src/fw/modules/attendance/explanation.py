"""A day's supervisor-explanation state (owner, 2 Jan 2027): the rule is in
``fw.rules.attendance.explanation``; this reads the settings, the calculation and the comments."""

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import get_country_timezone, site_today
from fw.modules.attendance.models import AttendanceCalculation, AttendanceComment
from fw.modules.identity.models import User
from fw.modules.settings import SettingsService
from fw.rules.attendance.explanation import (
    LIMIT_KEYS,
    DayTimes,
    ExplanationLimits,
    ExplanationReason,
    explanation_reasons,
    has_explanation,
    limits_from_settings,
)


class LimitsCache:
    """The limits per country, read once per request (in force today: they apply when deciding)."""

    def __init__(self) -> None:
        self._by_country: dict[str | None, ExplanationLimits] = {}

    async def get(self, session: AsyncSession, country: str | None) -> ExplanationLimits:
        if country not in self._by_country:
            today = site_today(country)
            values = {
                key: await SettingsService.get_setting(session, key, country, today)
                for key in LIMIT_KEYS.values()
            }
            self._by_country[country] = limits_from_settings(values)
        return self._by_country[country]


def day_times(work_date: date, calc: AttendanceCalculation, is_driver: bool) -> DayTimes:
    if is_driver:
        planned_start, planned_end = (
            calc.planned_accommodation_departure,
            calc.planned_accommodation_return,
        )
        actual_start, actual_end = calc.accommodation_departure_at, calc.accommodation_return_at
    else:
        planned_start, planned_end = calc.planned_first_site_start, calc.planned_last_site_end
        actual_start, actual_end = calc.first_site_entry_at, calc.last_site_exit_at
    return DayTimes(
        work_date=work_date,
        is_driver=is_driver,
        worked_minutes=calc.worked_minutes or 0,
        required_minutes=calc.required_minutes or 0,
        planned_break_minutes=calc.planned_break_minutes or 0,
        break_minutes_used=calc.break_minutes_used or 0,
        planned_start=planned_start,
        planned_end=planned_end,
        actual_start=actual_start,
        actual_end=actual_end,
    )


def reasons_for(
    work_date: date,
    calc: AttendanceCalculation | None,
    is_driver: bool,
    limits: ExplanationLimits,
    country: str | None,
) -> list[ExplanationReason]:
    if calc is None:
        return []
    return explanation_reasons(
        day_times(work_date, calc, is_driver), limits, get_country_timezone(country)
    )


async def explanation_given(session: AsyncSession, attendance_id: UUID) -> bool:
    rows = await session.execute(
        select(AttendanceComment.comment_type, User.role)
        .join(User, User.id == AttendanceComment.author_user_id)
        .where(AttendanceComment.attendance_id == attendance_id)
    )
    return has_explanation([(t, r) for t, r in rows.all()])
