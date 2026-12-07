"""The one list of countries the system supports (owner, 7 Dec 2026; DEC-73).

Everything that needs a country reads from here: time zones (``fw.core.clock``), currencies
(payroll, payslips), the default weekly off (seeded company settings), the map areas (boundary
checks), the import templates' allowed values, the web pickers (exported to
``web/src/features/countries/countries.generated.ts`` by ``tools/export_countries.py``) and the
database checks on ``employees``, ``worksites`` and ``public_holidays``.

Adding a country: add a ``Country`` below, run ``tools/export_countries.py``, and add a migration
that rewrites the three check constraints with ``country_check_sql()`` (doc 16, "Countries").
Pure: no database or web imports.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Country:
    code: str  # ISO 3166-1 alpha-2
    name: str
    short_name: str
    time_zone: str  # IANA
    currency: str  # ISO 4217
    default_weekly_off_day: str  # MONDAY .. SUNDAY
    # (min_lng, min_lat, max_lng, max_lat): the area a boundary must fall inside.
    map_bounds: tuple[float, float, float, float]


COUNTRIES: tuple[Country, ...] = (
    Country(
        code="AE",
        name="United Arab Emirates",
        short_name="UAE",
        time_zone="Asia/Dubai",
        currency="AED",
        default_weekly_off_day="SUNDAY",
        map_bounds=(51.0, 22.4, 56.6, 26.4),
    ),
    Country(
        code="SA",
        name="Saudi Arabia",
        short_name="Saudi Arabia",
        time_zone="Asia/Riyadh",
        currency="SAR",
        default_weekly_off_day="FRIDAY",
        map_bounds=(34.4, 16.2, 55.8, 32.3),
    ),
)

DEFAULT_COUNTRY = "AE"
"""Used where a record has no country (old rows, accommodations) and as the form default."""

COUNTRY_CODES: tuple[str, ...] = tuple(c.code for c in COUNTRIES)
_BY_CODE: dict[str, Country] = {c.code: c for c in COUNTRIES}


def normalize_country(code: str | None) -> str:
    return (code or "").strip().upper()


def get_country(code: str | None) -> Country | None:
    return _BY_CODE.get(normalize_country(code))


def is_country(code: str | None) -> bool:
    return normalize_country(code) in _BY_CODE


def country_or_default(code: str | None) -> Country:
    return get_country(code) or _BY_CODE[DEFAULT_COUNTRY]


def time_zone_for(code: str | None) -> str:
    return country_or_default(code).time_zone


def currency_for(code: str | None) -> str:
    return country_or_default(code).currency


def country_check_sql(column: str = "country") -> str:
    """The body of the database check constraints, e.g. ``country IN ('AE', 'SA')``."""
    return f"{column} IN ({', '.join(repr(c) for c in COUNTRY_CODES)})"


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
    if norm not in _BY_CODE:
        raise ValueError(f"Unknown country '{code}'. Allowed: {', '.join(COUNTRY_CODES)}.")
    return norm
