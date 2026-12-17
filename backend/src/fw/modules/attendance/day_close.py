"""Day close: a planned day with no attendance becomes ABSENT, pending review (owner, 25 Nov 2026).

Runs once a day for the site day that has just ended. For every employee with ACTIVE scheduled
work that day and no attendance record (the phone sent no events), the day is calculated with
reason DAY_CLOSE. With no visits, the engine marks it ABSENT with the planned hours as shortfall
(missed hours), flags it NO_ATTENDANCE_EVENTS and sends it to review, so it appears in the
attendance review, the dashboard and the approvals count like any flagged day.

Not closed: a day of approved leave, the worker's weekly off, a public holiday of the worker's
country (a paid day off, DEC-89, owner 15 Dec 2026: work scheduled on it is OT2 when worked,
never an absence), or a day with no scheduled work.
A phone that uploads the day later recalculates it as usual (a new calculation version).

Each worker-day is calculated in its own savepoint (audit REL-3, owner 16 Dec 2026): one that
fails is rolled back and skipped, the others are closed, and the day counts as closed, so one
bad record no longer stops this and every later day close of the country. The skipped
worker-days stay open; one Admin alert (DAY_CLOSE_INCOMPLETE) per country and day lists their
Tally IDs (the errors are in the worker log). A phone upload or a recalculation closes them later.
"""

from __future__ import annotations

from datetime import date
from uuid import NAMESPACE_URL, UUID, uuid5

import structlog
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.attendance.models import AttendanceRecord
from fw.modules.attendance.service import AttendanceService
from fw.modules.notifications import NotificationService
from fw.modules.org import Employee, employee_country_on
from fw.modules.scheduling import LeaveRequest, ScheduledWork
from fw.modules.settings import PublicHoliday
from fw.rules.scheduling import INT_TO_WEEKDAY, is_same_weekday

logger = structlog.get_logger(__name__)

DAY_CLOSE_REASON = "DAY_CLOSE"
DAY_CLOSE_INCOMPLETE_ALERT = "DAY_CLOSE_INCOMPLETE"
DAY_CLOSE_REF_TYPE = "DAY_CLOSE"
# The alert lists at most this many Tally IDs (the count is always whole).
MAX_LISTED = 50


def day_close_ref(country: str, work_date: date) -> UUID:
    """The DAY_CLOSE_INCOMPLETE alert's ``ref_id``: one alert per country and day."""
    return uuid5(NAMESPACE_URL, f"fw-day-close:{country}:{work_date.isoformat()}")


class DayCloseService:
    @staticmethod
    async def close_day(session: AsyncSession, target_date: date, country: str) -> dict[str, int]:
        """Calculate every planned, unrecorded employee-day of ``target_date`` in ``country``."""
        country = (country or "AE").upper()
        has_record = exists().where(
            AttendanceRecord.employee_id == ScheduledWork.employee_id,
            AttendanceRecord.work_date == target_date,
        )
        employees = list(
            (
                await session.execute(
                    select(Employee)
                    .join(ScheduledWork, ScheduledWork.employee_id == Employee.id)
                    .where(
                        ScheduledWork.work_date == target_date,
                        ScheduledWork.status == "ACTIVE",
                        # The country on that day: a later move doesn't change it.
                        employee_country_on(target_date) == country,
                        ~has_record,
                    )
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        result = {
            "absent": 0,
            "calculated_other": 0,
            "skipped_leave": 0,
            "skipped_weekly_off": 0,
            "skipped_holiday": 0,
            "failed": 0,
        }
        if not employees:
            return result

        # A public holiday of the country is a paid day off (DEC-89): nobody is closed as absent.
        is_holiday = (
            await session.scalar(
                select(PublicHoliday.id)
                .where(PublicHoliday.holiday_date == target_date, PublicHoliday.country == country)
                .limit(1)
            )
        ) is not None
        if is_holiday:
            result["skipped_holiday"] = len(employees)
            logger.info("attendance_day_closed", work_date=target_date.isoformat(), **result)
            return result

        on_leave = set(
            (
                await session.execute(
                    select(LeaveRequest.employee_id).where(
                        LeaveRequest.employee_id.in_([e.id for e in employees]),
                        LeaveRequest.status == "APPROVED",
                        LeaveRequest.is_active.is_(True),
                        LeaveRequest.from_date <= target_date,
                        LeaveRequest.to_date >= target_date,
                    )
                )
            )
            .scalars()
            .all()
        )
        dow = INT_TO_WEEKDAY[target_date.weekday()]
        # Plain values: a rolled-back savepoint may expire the ORM objects it touched.
        plan = sorted(
            ((e.id, e.tally_id or "", e.weekly_off_day) for e in employees), key=lambda t: t[1]
        )
        failed: list[str] = []
        for emp_id, tally_id, weekly_off_day in plan:
            if emp_id in on_leave:
                result["skipped_leave"] += 1
                continue
            if is_same_weekday(weekly_off_day, dow):
                result["skipped_weekly_off"] += 1
                continue
            try:
                async with session.begin_nested():
                    record = await AttendanceService.recalculate_day(
                        session, emp_id, target_date, reason=DAY_CLOSE_REASON
                    )
                    absent = record is not None and record.business_status == "ABSENT"
            except Exception as exc:
                failed.append(tally_id or str(emp_id))
                logger.error(
                    "day_close_worker_failed",
                    work_date=target_date.isoformat(),
                    country=country,
                    tally_id=tally_id,
                    error=str(exc),
                    exc_info=True,
                )
                continue
            result["absent" if absent else "calculated_other"] += 1
        result["failed"] = len(failed)
        if failed:
            await DayCloseService._alert_incomplete(session, target_date, country, failed)
        await session.flush()
        logger.info("attendance_day_closed", work_date=target_date.isoformat(), **result)
        return result

    @staticmethod
    async def _alert_incomplete(
        session: AsyncSession, target_date: date, country: str, failed: list[str]
    ) -> None:
        listed = ", ".join(failed[:MAX_LISTED]) + (
            f" and {len(failed) - MAX_LISTED} more" if len(failed) > MAX_LISTED else ""
        )
        await NotificationService.create_alert(
            session=session,
            alert_type=DAY_CLOSE_INCOMPLETE_ALERT,
            title=f"Day close incomplete: {target_date.strftime('%d %b %Y')} ({country})",
            message=(
                f"Day close of {target_date.strftime('%d %b %Y')} ({country}) could not calculate "
                f"{len(failed)} worker-day(s), which stay open: {listed}. The other workers were "
                "closed and later days are not held up. The errors are in the worker log; once "
                "the cause is fixed, recalculate these days (Attendance), or a phone upload "
                "will."
            ),
            ref_type=DAY_CLOSE_REF_TYPE,
            ref_id=day_close_ref(country, target_date),
            target_role="ADMIN",
            details={
                "country": country,
                "work_date": target_date.isoformat(),
                "failed": len(failed),
                "tally_ids": failed[:MAX_LISTED],
            },
        )
