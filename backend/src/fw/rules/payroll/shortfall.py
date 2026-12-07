"""How much of a day's shortfall payroll deducts (DEC-75, pending client confirmation).

A day's shortfall is the plan minus the worked minutes (05 §6). Payroll used to deduct every
minute of it, so a worker always a few minutes short inside the grace lost about 3 h a month
while working more than the month's hours. Two company settings now decide it, per day:

- ``shortfall_grace_applies`` (default true): a shortfall within the day's grace
  (``grace_period_minutes``, the late-arrival / early-leave grace) is not deducted. Beyond the
  grace the whole shortfall counts, the same line that sends the day to review.
- ``shortfall_rounding_minutes`` (default 15): only whole blocks count, rounded down
  (0 or 1 = every minute).
"""


def deductible_shortfall_minutes(
    shortfall_minutes: int,
    grace_minutes: int,
    *,
    grace_applies: bool,
    rounding_minutes: int,
) -> int:
    """The minutes of one day's shortfall that payroll deducts."""
    if shortfall_minutes <= 0:
        return 0
    if grace_applies and shortfall_minutes <= grace_minutes:
        return 0
    if rounding_minutes > 1:
        return (shortfall_minutes // rounding_minutes) * rounding_minutes
    return shortfall_minutes
