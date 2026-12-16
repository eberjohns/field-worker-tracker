"""How much of a day's shortfall payroll deducts (DEC-75, pending client confirmation).

A day's shortfall is the plan minus the worked minutes (05 §6). Payroll used to deduct every
minute of it, so a worker always a few minutes short inside the grace lost about 3 h a month
while working more than the month's hours. Two company settings now decide it, per day:

- ``shortfall_grace_applies`` (default true): a shortfall within the day's grace
  (``grace_period_minutes``, the late-arrival / early-leave grace) is not deducted. Beyond the
  grace the whole shortfall counts, the same line that sends the day to review.
- ``shortfall_rounding_minutes`` (default 15): only whole blocks count, rounded down
  (0 or 1 = every minute).

Both apply to the day's shortfall in regular hours only (``regular_shortfall_minutes``, PAY-1):
hours that would be overtime if worked are never deducted.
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


def regular_shortfall_minutes(
    shortfall_minutes: int,
    *,
    required_minutes: int,
    worked_minutes: int,
    standard_minutes: int,
    is_ot2_day: bool,
) -> int:
    """The part of a day's measured shortfall that is regular time (pre-pilot audit PAY-1;
    owner, 15 Dec 2026: a day is never paid overtime and deducted for the same hours).

    The basic pays the standard day; hours beyond it are overtime (DEC-01: OT1 when worked), so
    a missed hour beyond the standard day is unpaid overtime, not a deduction from the basic:
    - a normal day counts its plan only up to the standard day. With a 10 h plan and an 8 h
      standard, 9 h worked is 1 h OT1 and nothing deducted (before: also 1 h deducted), 7 h
      worked deducts 1 h (before: 3 h), and an absent day deducts 8 h, one standard day like a
      day of unpaid leave (DEC-80; before: 10 h). A driver's plan (DEC-76) is counted the same
      way;
    - on a public holiday or weekly off every hour worked is OT2, so a day worked in part is
      not deducted (before: 3 h worked of a scheduled 8 h gave 3 h OT2 and 5 h deducted). Nor
      is one not worked at all: it is a paid day off (O10, DEC-89, owner 15 Dec 2026; before,
      a scheduled holiday not worked was deducted in full). This also covers days calculated
      before DEC-89, which still carry the plan as their shortfall.

    Never more than the measured shortfall. DEC-75's grace and rounding apply to the result."""
    if shortfall_minutes <= 0:
        return 0
    if is_ot2_day:
        return 0
    regular_plan = min(required_minutes, max(0, standard_minutes))
    return min(shortfall_minutes, max(0, regular_plan - worked_minutes))
