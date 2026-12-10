"""The no-activity watchdog follows doc 05 §10 (audit 2026-12-09 H2).

An alert only after the day's alarm time plus ``no_activity_alert_after_minutes``; only events of
that site day count; one alert per worker and day; the day's first event clears it."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import get_country_timezone
from fw.modules.attendance.watchdogs import AttendanceWatchdogs
from fw.modules.events.models import MobileEventLog
from fw.modules.jobs.models import JobItem, Worksite
from fw.modules.notifications.models import Alert
from fw.modules.org.models import Employee, Group, RegisteredDevice, Zone
from fw.modules.scheduling.models import LeaveRequest, ScheduledWork
from fw.modules.sync.day_plans import resolve_day_plans
from tests.system_admin import get_or_create_system_admin

DAY = date(2031, 3, 10)
AFTER = 60


async def _setup(session: AsyncSession, country: str = "AE") -> tuple[Employee, RegisteredDevice]:
    tag = uuid4().hex[:6]
    grp, zone = Group(code=f"G{tag}", name=f"NA {tag}"), Zone(code=f"Z{tag}", name=f"NA {tag}")
    session.add_all([grp, zone])
    await session.flush()
    site = Worksite(
        job_number=f"NA{tag}",
        job_name="No activity site",
        group_id=grp.id,
        zone_id=zone.id,
        country=country,
        is_active=True,
    )
    session.add(site)
    await session.flush()
    item = JobItem(
        worksite_id=site.id,
        sub_item_code="A",
        staff_grade_description="Gardener Expert",
        planned_grade_code="G2B",
        frequency_unit="WEEK",
        occurrences_per_period=Decimal("6.0"),
        period_interval=1,
        required_staff_count=1,
        hours_per_occurrence_per_staff=Decimal("8.0"),
        start_date=date(2031, 1, 1),
        deployment_type="PERMANENT",
        is_active=True,
    )
    worker = Employee(
        tally_id=f"NA{tag}", name="No activity worker", role="WORKER", country=country
    )
    session.add_all([item, worker])
    await session.flush()
    device = RegisteredDevice(
        employee_id=worker.id,
        device_identifier=f"na-{tag}",
        platform="ANDROID",
        is_active=True,
        last_seen_at=datetime.now(UTC),
    )
    session.add(device)
    for d in (DAY - timedelta(days=1), DAY):
        session.add(
            ScheduledWork(
                employee_id=worker.id,
                work_date=d,
                worksite_id=site.id,
                job_item_id=item.id,
                assigned_hours=Decimal("8.0"),
                sequence=1,
                status="ACTIVE",
                source="DIRECT",
            )
        )
    await session.commit()
    return worker, device


def _event(worker: Employee, device: RegisteredDevice, at: datetime) -> MobileEventLog:
    return MobileEventLog(
        event_id=uuid4(),
        employee_id=worker.id,
        device_id=device.id,
        event_type="LOCATION",
        event_timestamp_utc=at,
        server_received_at=at,
        processing_status="ENRICHED",
    )


async def _threshold(session: AsyncSession, worker: Employee) -> datetime:
    """The day's alarm time plus the delay, in UTC."""
    plan = (await resolve_day_plans(session, [worker], [DAY]))[(worker.id, DAY)]
    assert plan.status == "WORKING" and plan.alarm_time
    tz = get_country_timezone(worker.country)
    alarm = datetime.combine(DAY, time.fromisoformat(plan.alarm_time), tzinfo=tz)
    return (alarm + timedelta(minutes=AFTER)).astimezone(UTC)


async def _alerts(session: AsyncSession, worker_id: UUID) -> list[Alert]:
    return list(
        (
            await session.execute(
                select(Alert)
                .where(Alert.alert_type == "NO_ACTIVITY", Alert.employee_id == worker_id)
                .order_by(Alert.created_at)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def _cleanup(session: AsyncSession, worker_id: UUID) -> None:
    await session.execute(delete(Alert).where(Alert.employee_id == worker_id))
    await session.execute(delete(LeaveRequest).where(LeaveRequest.employee_id == worker_id))
    await session.execute(delete(ScheduledWork).where(ScheduledWork.employee_id == worker_id))
    await session.commit()


async def _check(session: AsyncSession, now: datetime, country: str = "AE") -> int:
    raised = await AttendanceWatchdogs.check_no_activity(
        session, DAY, AFTER, country=country, now=now
    )
    await session.commit()
    return raised


@pytest.mark.asyncio
async def test_old_events_dont_count_and_the_alert_waits_for_the_alarm(
    db_session: AsyncSession,
) -> None:
    session = db_session
    worker, device = await _setup(session)
    try:
        # The worker's only event is ten days old: it doesn't count for today.
        session.add(
            _event(worker, device, datetime.combine(DAY, time(6), UTC) - timedelta(days=10))
        )
        await session.commit()
        due = await _threshold(session, worker)

        assert await _check(session, due - timedelta(minutes=1)) == 0
        assert await _alerts(session, worker.id) == []

        assert await _check(session, due + timedelta(minutes=1)) == 1
        [alert] = await _alerts(session, worker.id)
        assert alert.status == "OPEN"
        assert alert.details["work_date"] == DAY.isoformat()
        assert alert.details["alarm_time"]

        # One alert per day: the next 15-minute run raises nothing.
        assert await _check(session, due + timedelta(minutes=16)) == 0

        # Another country's run doesn't see the worker.
        assert await _check(session, due + timedelta(minutes=16), country="SA") == 0
    finally:
        await _cleanup(session, worker.id)


@pytest.mark.asyncio
async def test_the_first_event_of_the_day_clears_the_alert(db_session: AsyncSession) -> None:
    session = db_session
    worker, device = await _setup(session)
    try:
        due = await _threshold(session, worker)
        # Yesterday's alert is still open: it doesn't block today's.
        session.add(
            Alert(
                alert_type="NO_ACTIVITY",
                title="No Activity Detected",
                message="yesterday",
                ref_type="ATTENDANCE",
                ref_id=worker.id,
                employee_id=worker.id,
                target_role="SUPERVISOR",
                status="OPEN",
                details={"work_date": (DAY - timedelta(days=1)).isoformat()},
            )
        )
        await session.commit()
        assert await _check(session, due + timedelta(minutes=5)) == 1

        # The first event arrives: the listener resolves today's alert, not yesterday's.
        session.add(_event(worker, device, due + timedelta(minutes=10)))
        await session.flush()
        assert await AttendanceWatchdogs.resolve_no_activity(session, worker.id, [DAY]) == 1
        await session.commit()
        by_day = {a.details["work_date"]: a.status for a in await _alerts(session, worker.id)}
        assert by_day == {
            (DAY - timedelta(days=1)).isoformat(): "OPEN",
            DAY.isoformat(): "RESOLVED",
        }
        # And the watchdog doesn't raise it again.
        assert await _check(session, due + timedelta(minutes=30)) == 0
    finally:
        await _cleanup(session, worker.id)


@pytest.mark.asyncio
async def test_the_watchdog_resolves_an_alert_when_events_arrived(db_session: AsyncSession) -> None:
    """Even without the listener (an event stored another way), the next run clears it."""
    session = db_session
    worker, device = await _setup(session)
    try:
        due = await _threshold(session, worker)
        assert await _check(session, due + timedelta(minutes=5)) == 1
        session.add(_event(worker, device, due + timedelta(minutes=7)))
        await session.commit()
        assert await _check(session, due + timedelta(minutes=20)) == 0
        assert [a.status for a in await _alerts(session, worker.id)] == ["RESOLVED"]
    finally:
        await _cleanup(session, worker.id)


@pytest.mark.asyncio
async def test_a_worker_on_leave_gets_no_alert(db_session: AsyncSession) -> None:
    session = db_session
    worker, _device = await _setup(session)
    admin = await get_or_create_system_admin(session)
    try:
        due = await _threshold(session, worker)
        session.add(
            LeaveRequest(
                employee_id=worker.id,
                leave_type="ANNUAL",
                from_date=DAY,
                to_date=DAY,
                status="APPROVED",
                reason="test",
                recorded_by_user_id=admin.id,
            )
        )
        await session.commit()
        assert await _check(session, due + timedelta(hours=2)) == 0
    finally:
        await _cleanup(session, worker.id)
