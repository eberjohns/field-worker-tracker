"""The countries the system supports (owner, 7 Dec 2026; DEC-73; Settings › Countries, DEC-96).

Since v1.108.0 the list lives in the ``countries`` table and the Admin edits it in
Settings › Countries. This module keeps the list the process is using: the API loads it at
startup and after every change, the worker at every pass (``fw.modules.settings.countries``).
Until then it holds ``SEED_COUNTRIES``, the two rows migration 0045 inserts.

Everything that needs a country reads from here: time zones (``fw.core.clock``), currencies
(payroll, payslips), the default weekly off, the map areas (boundary checks), the import
templates' allowed values and request validation. Read the list through the functions below at
call time; never copy it into a module constant. Pure: no database or web imports.
"""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Country:
    code: str  # ISO 3166-1 alpha-2
    name: str
    short_name: str
    time_zone: str  # IANA
    currency: str  # ISO 4217
    default_weekly_off_day: str  # MONDAY .. SUNDAY
    # (min_lng, min_lat, max_lng, max_lat): the area a boundary must fall inside. None: no
    # boundary check for this country.
    map_bounds: tuple[float, float, float, float] | None
    # Shown next to amounts (step 3 of Settings › Countries). Seeded as the currency code.
    currency_symbol: str = ""
    active: bool = True

    @property
    def symbol(self) -> str:
        return self.currency_symbol or self.currency


SEED_COUNTRIES: tuple[Country, ...] = (
    Country(
        code="AE",
        name="United Arab Emirates",
        short_name="UAE",
        time_zone="Asia/Dubai",
        currency="AED",
        default_weekly_off_day="SUNDAY",
        map_bounds=(51.0, 22.4, 56.6, 26.4),
        currency_symbol="AED",
    ),
    Country(
        code="SA",
        name="Saudi Arabia",
        short_name="Saudi Arabia",
        time_zone="Asia/Riyadh",
        currency="SAR",
        default_weekly_off_day="FRIDAY",
        map_bounds=(34.4, 16.2, 55.8, 32.3),
        currency_symbol="SAR",
    ),
)

DEFAULT_COUNTRY = "AE"
"""Used where a record has no country (old rows, accommodations) and as the form default.
It can't be deactivated."""

WEEKDAYS: tuple[str, ...] = (
    "MONDAY",
    "TUESDAY",
    "WEDNESDAY",
    "THURSDAY",
    "FRIDAY",
    "SATURDAY",
    "SUNDAY",
)

# Every known country by code, active or not (an inactive one keeps its old records' time zone
# and currency); and the active ones in display order.
_BY_CODE: dict[str, Country] = {c.code: c for c in SEED_COUNTRIES}
_ACTIVE: tuple[Country, ...] = SEED_COUNTRIES


def set_countries(countries: Iterable[Country]) -> None:
    """Replace the list this process uses (from the ``countries`` table)."""
    global _BY_CODE, _ACTIVE
    rows = list(countries)
    if not rows:
        return
    _BY_CODE = {c.code: c for c in rows}
    _ACTIVE = tuple(c for c in rows if c.active)


def active_countries() -> tuple[Country, ...]:
    """The countries in use: pickers, daily jobs, allowed values for new records."""
    return _ACTIVE


def all_countries() -> tuple[Country, ...]:
    return tuple(_BY_CODE.values())


def country_codes() -> tuple[str, ...]:
    """The active countries' codes."""
    return tuple(c.code for c in _ACTIVE)


def normalize_country(code: str | None) -> str:
    return (code or "").strip().upper()


def get_country(code: str | None) -> Country | None:
    return _BY_CODE.get(normalize_country(code))


def is_country(code: str | None) -> bool:
    """A known, active country."""
    c = get_country(code)
    return bool(c and c.active)


def country_or_default(code: str | None) -> Country:
    return get_country(code) or _BY_CODE[DEFAULT_COUNTRY]


def time_zone_for(code: str | None) -> str:
    return country_or_default(code).time_zone


def currency_for(code: str | None) -> str:
    return country_or_default(code).currency


def currency_symbol_for(code: str | None) -> str:
    return country_or_default(code).symbol


def countries_differ(a: str | None, b: str | None) -> bool:
    """True when both countries are known and differ (a missing one never warns)."""
    na, nb = normalize_country(a), normalize_country(b)
    return bool(na and nb and na != nb)


def country_mismatch_message(employee_country: str | None, site_country: str | None) -> str:
    """The planners', wizard's and import's warning text (owner: a warning, never a block)."""
    e, s = normalize_country(employee_country), normalize_country(site_country)
    return (
        f"Country differs: the employee is {e}, the worksite is {s}. Their time zone, public "
        f"holidays, time rules and pay follow {e}."
    )


def validate_country_code(code: str) -> str:
    """For request schemas: the upper-case code, or ``ValueError`` naming the allowed ones."""
    norm = normalize_country(code)
    if not is_country(norm):
        raise ValueError(f"Unknown country '{code}'. Allowed: {', '.join(country_codes())}.")
    return norm
