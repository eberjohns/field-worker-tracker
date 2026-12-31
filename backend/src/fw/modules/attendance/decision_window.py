"""When a day's attendance may be decided (client feedback, 22 Dec 2026).

"Attendance approval should become available only after the scheduled working hours and
applicable grace period are completed." A day opens for approval or rejection at its scheduled
end (the planned return to accommodation, else the planned last site end) plus its grace
minutes, in the employee's country time. A scheduled end at or before the scheduled start is
the next morning (an overnight shift). A day with no scheduled times opens when its date is over.
"""

from datetime import UTC, date, datetime, time, timedelta

from fw.core.clock import get_country_timezone, get_system_clock, zone_city
from fw.modules.attendance.models import AttendanceCalculation


def decision_opens_at(
    work_date: date, calc: AttendanceCalculation | None, country: str | None
) -> datetime:
    """The instant (UTC) from which the day may be approved or rejected."""
    tz = get_country_timezone(country)
    end = start = None
    grace = 0
    if calc is not None:
        end = calc.planned_accommodation_return or calc.planned_last_site_end
        start = calc.planned_accommodation_departure or calc.planned_first_site_start
        grace = max(0, calc.grace_minutes or 0)
    if end is None:
        local = datetime.combine(work_date + timedelta(days=1), time(0, 0), tzinfo=tz)
        return local.astimezone(UTC)
    local_end = datetime.combine(work_date, end, tzinfo=tz)
    if start is not None and end <= start:
        local_end += timedelta(days=1)
    return (local_end + timedelta(minutes=grace)).astimezone(UTC)


def decision_is_open(opens_at: datetime, now: datetime | None = None) -> bool:
    return (now or get_system_clock().now()) >= opens_at


def decision_wait_message(opens_at: datetime, work_date: date, country: str | None) -> str:
    """ "This day can be decided from 17:10 Dubai time on 31 Dec 2026 ..."."""
    local = opens_at.astimezone(get_country_timezone(country))
    when = local.strftime("%H:%M")
    on = local.strftime("%d %b %Y")
    return (
        f"The day isn't over yet: it can be approved or rejected from {when} {zone_city(country)} "
        f"time on {on}, after the scheduled end and the grace period "
        f"(work date {work_date.strftime('%d %b %Y')})."
    )
