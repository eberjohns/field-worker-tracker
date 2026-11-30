"""Job cost allocation weights (owner, 25 Nov 2026: by attended hours, not scheduled hours)."""

from __future__ import annotations

from collections.abc import Hashable

ATTENDED = "ATTENDED"
SCHEDULED = "SCHEDULED"
NONE = "NONE"


def allocation_minutes[K: Hashable](
    attended: dict[K, int], scheduled: dict[K, int]
) -> tuple[dict[K, int], str]:
    """The minutes per worksite that a worker's monthly cost is split by, and their basis.

    Approved attended minutes when there are any (ATTENDED); otherwise the scheduled minutes,
    so a month with nothing approved yet still lands on the planned worksites (SCHEDULED);
    otherwise nothing (NONE: the cost is not allocated to any worksite).
    """
    att = {k: m for k, m in attended.items() if m > 0}
    if att:
        return att, ATTENDED
    sched = {k: m for k, m in scheduled.items() if m > 0}
    if sched:
        return sched, SCHEDULED
    return {}, NONE
