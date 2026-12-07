"""Job cost allocation weights (owner, 25 Nov 2026: by attended hours, not scheduled hours)."""

from __future__ import annotations

from collections.abc import Hashable
from decimal import Decimal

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


# Supervision cost (DEC-77): a supervisor's, superintendent's or engineer's monthly cost when they
# have no attended or scheduled minutes of their own.
SUPERVISION = "SUPERVISION"  # by responsibility: their worksites, weighted by crew minutes
SUPERVISION_POOL = "SUPERVISION_POOL"  # no worksites: spread by each site's worker cost


def responsibility_weights[K: Hashable](sites: set[K], crew_minutes: dict[K, int]) -> dict[K, int]:
    """Weights for spreading supervision cost over the worksites someone is responsible for.

    Their crew's approved attended minutes on each of those sites; when the crew attended none of
    them, an equal share each (weight 1). Minutes on other sites don't count.
    """
    weights = {k: crew_minutes.get(k, 0) for k in sites if crew_minutes.get(k, 0) > 0}
    if weights:
        return weights
    return dict.fromkeys(sites, 1)


def supervision_weights[K: Hashable](
    sites: set[K],
    crew_minutes: dict[K, int],
    direct_cost_by_site: dict[K, Decimal],
) -> tuple[dict[K, Decimal], str]:
    """The weights and basis for one person's supervision cost.

    With worksites to answer for: ``responsibility_weights`` (SUPERVISION). Without: the overhead
    pool, each site's share of the run's direct (worker) cost (SUPERVISION_POOL). With neither:
    nothing (NONE).
    """
    if sites:
        return {
            k: Decimal(w) for k, w in responsibility_weights(sites, crew_minutes).items()
        }, SUPERVISION
    pool = {k: v for k, v in direct_cost_by_site.items() if v > 0}
    if pool:
        return pool, SUPERVISION_POOL
    return {}, NONE
