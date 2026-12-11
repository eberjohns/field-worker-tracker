"""When day close may run (owner, 11 Dec 2026).

Day close turns a planned day with no attendance into ABSENT, pending review. It waits
``day_close_delay_minutes`` (default 120) after the country's midnight, so a phone that recorded
the evening (a night shift running past midnight, a late return to camp) has time to upload it
before the day is closed. Within the wait, the day that just ended is left open.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

DAY_CLOSE_DELAY_KEY = "day_close_delay_minutes"
DEFAULT_DAY_CLOSE_DELAY_MINUTES = 120
# Twelve hours: a longer wait would leave yesterday open into the next afternoon.
MAX_DAY_CLOSE_DELAY_MINUTES = 720


def parse_day_close_delay(value: object) -> int:
    """A ``day_close_delay_minutes`` value as whole minutes, 0 to 720. Takes a number or the
    text of one (an import cell). Raises ValueError for anything else."""
    minutes: int | None = None
    if isinstance(value, bool):
        minutes = None
    elif isinstance(value, int):
        minutes = value
    elif isinstance(value, float) and value.is_integer():
        minutes = int(value)
    elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
        minutes = int(value.strip())
    if minutes is None or not 0 <= minutes <= MAX_DAY_CLOSE_DELAY_MINUTES:
        raise ValueError(
            f"day_close_delay_minutes must be whole minutes from 0 to "
            f"{MAX_DAY_CLOSE_DELAY_MINUTES} (12 hours)."
        )
    return minutes


def day_close_delay_or_default(value: object) -> int:
    """The wait from a stored setting value; the default when it is missing or unusable."""
    try:
        return parse_day_close_delay(value)
    except ValueError:
        return DEFAULT_DAY_CLOSE_DELAY_MINUTES


def last_closable_day(local_now: datetime, delay_minutes: int) -> date:
    """The latest site day day close may close: yesterday once ``delay_minutes`` have passed
    since local midnight, else the day before. ``local_now`` is the country's local time."""
    return (local_now - timedelta(minutes=delay_minutes)).date() - timedelta(days=1)
