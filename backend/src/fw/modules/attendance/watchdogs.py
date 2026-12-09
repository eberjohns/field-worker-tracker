from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import get_country_timezone, get_system_clock
from fw.modules.events.models import MobileEventLog
from fw.modules.notifications.models import Alert
from fw.modules.org.models import Employee, EmployeeReportingLine, RegisteredDevice
from fw.modules.scheduling.models import ScheduledWork

logger = structlog.get_logger(__name__)


def _day_start_utc(day: date, country: str | None) -> datetime:
    return datetime.combine(day, time(0), tzinfo=get_country_timezone(country)).astimezone(UTC)


async def _employees_with_events(
    session: AsyncSession, workers: list[tuple[Employee, str]], day: date
) -> set[UUID]:
    """Workers with at least one stored event (accepted or enriched) during their site day."""
    conditions = [
        (MobileEventLog.employee_id == e.id)
        & (MobileEventLog.event_timestamp_utc >= _day_start_utc(day, e.country))
        & (MobileEventLog.event_timestamp_utc < _day_start_utc(day + timedelta(days=1), e.country))
        for e, _alarm in workers
    ]
    found: set[UUID] = set()
    for i in range(0, len(conditions), 500):
        found.update(
            (
                await session.execute(
                    select(MobileEventLog.employee_id)
                    .where(or_(*conditions[i : i + 500]))
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
    return found


async def _resolve_open(
    session: AsyncSession,
    employee_ids: set[UUID],
    day: date | None,
    now: datetime,
    *,
    work_dates: Iterable[date] = (),
) -> int:
    """Resolve open NO_ACTIVITY alerts of these workers for ``day`` (or ``work_dates``)."""
    days = [d.isoformat() for d in ([day] if day else list(work_dates))]
    if not employee_ids or not days:
        return 0
    alerts = (
        (
            await session.execute(
                select(Alert).where(
                    Alert.alert_type == "NO_ACTIVITY",
                    Alert.status == "OPEN",
                    Alert.employee_id.in_(list(employee_ids)),
                    Alert.details["work_date"].astext.in_(days),
                )
            )
        )
        .scalars()
        .all()
    )
    for a in alerts:
        a.status = "RESOLVED"
        a.resolved_at = now
    if alerts:
        await session.flush()
    return len(alerts)


class AttendanceWatchdogs:
    """Watchdogs for worker inactivity and stale devices."""

    @staticmethod
    async def check_no_activity(
        session: AsyncSession,
        today_date: date,
        no_activity_alert_after_minutes: int = 60,
        *,
        country: str | None = None,
        now: datetime | None = None,
    ) -> int:
        """NO_ACTIVITY alerts (doc 05 §10; audit 2026-12-09 H2).

        A worker with scheduled work on ``today_date`` (their country's site date) gets one alert
        for that day when no event has arrived since the start of that day by the day's alarm
        time (DAY_PLAN: planned accommodation start minus ``alarm_lead_minutes``) plus
        ``no_activity_alert_after_minutes``. A worker on leave (DAY_PLAN not WORKING) is skipped.
        An open alert of that day whose worker has sent an event since is resolved here, and at
        once by the events listener (``resolve_no_activity``). ``country``: only that country's
        workers (the scheduler runs each country on its own site date); ``None``: everyone.
        """
        from fw.modules.sync.day_plans import resolve_day_plans

        now_utc = (now or get_system_clock().now()).astimezone(UTC)
        stmt = (
            select(Employee)
            .join(ScheduledWork, ScheduledWork.employee_id == Employee.id)
            .where(
                ScheduledWork.work_date == today_date,
                ScheduledWork.status == "ACTIVE",
                Employee.is_active.is_(True),
            )
            .distinct()
        )
        if country:
            stmt = stmt.where(Employee.country == country)
        employees = list((await session.execute(stmt)).scalars().all())
        if not employees:
            return 0

        plans = await resolve_day_plans(session, employees, [today_date])
        due: dict[UUID, tuple[Employee, str]] = {}
        for e in employees:
            plan = plans.get((e.id, today_date))
            if plan is None or plan.status != "WORKING" or not plan.alarm_time:
                continue
            tz = get_country_timezone(e.country)
            alarm = datetime.combine(today_date, time.fromisoformat(plan.alarm_time), tzinfo=tz)
            if plan.planned and plan.alarm_time > plan.planned.accommodation_start:
                alarm -= timedelta(days=1)  # the alarm wrapped past midnight
            if now_utc >= alarm + timedelta(minutes=no_activity_alert_after_minutes):
                due[e.id] = (e, plan.alarm_time)
        if not due:
            return 0

        active = await _employees_with_events(session, list(due.values()), today_date)
        await _resolve_open(session, active, today_date, now_utc)

        open_ids = set(
            (
                await session.execute(
                    select(Alert.employee_id).where(
                        Alert.alert_type == "NO_ACTIVITY",
                        Alert.status == "OPEN",
                        Alert.employee_id.in_(list(due)),
                        Alert.details["work_date"].astext == today_date.isoformat(),
                    )
                )
            )
            .scalars()
            .all()
        )
        raised_count = 0
        for emp_id, (employee, alarm_time) in due.items():
            if emp_id in active or emp_id in open_ids:
                continue
            sup_id = (
                await session.execute(
                    select(EmployeeReportingLine.manager_id)
                    .where(
                        EmployeeReportingLine.employee_id == emp_id,
                        EmployeeReportingLine.relationship == "SUPERVISOR",
                        EmployeeReportingLine.is_active.is_(True),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            session.add(
                Alert(
                    alert_type="NO_ACTIVITY",
                    title="No Activity Detected",
                    message=(
                        f"Scheduled today but no location event has arrived since the alarm "
                        f"({alarm_time}) plus {no_activity_alert_after_minutes} minutes."
                    ),
                    ref_type="ATTENDANCE",
                    ref_id=emp_id,
                    employee_id=emp_id,
                    target_user_id=None,
                    target_role="SUPERVISOR",
                    status="OPEN",
                    details={
                        "work_date": today_date.isoformat(),
                        "alarm_time": alarm_time,
                        "after_minutes": no_activity_alert_after_minutes,
                        "country": employee.country,
                        "supervisor_id": str(sup_id) if sup_id else None,
                    },
                )
            )
            raised_count += 1

        await session.flush()
        return raised_count

    @staticmethod
    async def resolve_no_activity(
        session: AsyncSession, employee_id: UUID, work_dates: Iterable[date]
    ) -> int:
        """Resolve the worker's open NO_ACTIVITY alerts of these days: their first event of the
        day has arrived (doc 05 §10, "clears on the first event")."""
        return await _resolve_open(
            session, {employee_id}, None, get_system_clock().now(), work_dates=work_dates
        )

    @staticmethod
    async def check_stale_devices(
        session: AsyncSession,
        stale_device_hours: int = 24,
    ) -> int:
        """Raise STALE_DEVICE alerts for active registered devices with no contact past threshold."""
        now = datetime.now(UTC)
        cutoff = now - timedelta(hours=stale_device_hours)
        raised_count = 0

        dev_q = select(RegisteredDevice).where(
            RegisteredDevice.is_active.is_(True),
            RegisteredDevice.last_seen_at < cutoff,
        )
        dev_res = await session.execute(dev_q)
        stale_devices = dev_res.scalars().all()

        for dev in stale_devices:
            alert_q = select(Alert.id).where(
                Alert.alert_type == "STALE_DEVICE",
                Alert.ref_id == dev.id,
                Alert.status == "OPEN",
            )
            alert_res = await session.execute(alert_q)
            if alert_res.scalar_one_or_none() is not None:
                continue

            alert = Alert(
                alert_type="STALE_DEVICE",
                title="Stale Device",
                message=f"Device {dev.device_model or dev.device_identifier} has not contacted the server for over {stale_device_hours} hours.",
                ref_type="REGISTERED_DEVICE",
                ref_id=dev.id,
                employee_id=dev.employee_id,
                target_user_id=None,
                target_role="ADMIN",
                status="OPEN",
                details={
                    "last_seen_at": dev.last_seen_at.isoformat() if dev.last_seen_at else None,
                    "app_version": dev.app_version,
                },
            )
            session.add(alert)
            raised_count += 1

        await session.flush()
        return raised_count
