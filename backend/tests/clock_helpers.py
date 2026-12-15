"""Pin the application clock in a test (``fw.core.clock``), so a test gives the same result at
any hour. The usual trap: between 20:00 and 24:00 UTC it is already tomorrow in Dubai (and from
21:00 in Riyadh), so a test that takes "today" from the UTC date disagrees with the app, which
uses each country's own date (``site_today``)."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, time

from fw.core.clock import FrozenClock, SystemClock, set_system_clock


def utc_today_at(hour: int, minute: int = 0) -> datetime:
    """Today's UTC date at this UTC time (near the real date, so rows other code stamps with
    the real clock stay consistent)."""
    return datetime.combine(datetime.now(UTC).date(), time(hour, minute), tzinfo=UTC)


@contextmanager
def pinned_clock(at: datetime) -> Iterator[FrozenClock]:
    """The app clock reads ``at`` inside the block; the real clock again after."""
    clock = FrozenClock(at)
    set_system_clock(clock)
    try:
        yield clock
    finally:
        set_system_clock(SystemClock())
