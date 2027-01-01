"""Settings › Countries (owner brief, release 2; DEC-96).

The ``countries`` table is the list; ``fw.rules.countries`` holds the copy this process uses.
``load_countries`` refreshes it: the API at startup and after every change here, the worker at
every pass.

- Add: a new country copies every company setting and the company and drivers time rules of a
  chosen country, so payroll and attendance work for it at once. Its own currency and weekly off
  replace the copied ones.
- Edit: name, short name, currency symbol, weekly off, map area and order any time. The code
  never changes; the currency code and time zone only while no employee, worksite or payroll run
  uses the country (they would change past pay and past days).
- Deactivate: refused for the default country and while active employees or worksites use it.
  Its records keep it (foreign keys); it leaves the pickers and the daily jobs.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.errors import AppError
from fw.modules.settings.defaults import DEFAULTS_EFFECTIVE_FROM
from fw.modules.settings.models import CompanySettingValue, Country, TimeRule
from fw.rules.countries import (
    DEFAULT_COUNTRY,
    SEED_COUNTRIES,
    WEEKDAYS,
    set_countries,
)
from fw.rules.countries import (
    Country as CountryInfo,
)

# Time rules a new country copies: the company default and seasons, and the drivers' rules.
# Worksite and employee rules belong to the source country's sites and people.
COPIED_RULE_SCOPES = ("COMPANY", "DRIVERS")
_RULE_SKIP = {"id", "country", "created_at", "updated_at", "created_by_user_id", "version"}

# Settings whose value is the country's own field, not the source country's.
_OWN_VALUE_SETTINGS = ("currency", "default_weekly_off_day")


def to_info(row: Country) -> CountryInfo:
    bounds = row.map_bounds
    return CountryInfo(
        code=row.code,
        name=row.name,
        short_name=row.short_name,
        time_zone=row.time_zone,
        currency=row.currency_code,
        default_weekly_off_day=row.weekly_off_day,
        map_bounds=(
            (float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3]))
            if bounds
            else None
        ),
        currency_symbol=row.currency_symbol,
        active=row.is_active,
    )


async def load_countries(session: AsyncSession) -> None:
    """Refresh this process's list from the table (no-op while the table is empty)."""
    rows = (
        (await session.execute(select(Country).order_by(Country.sort_order, Country.code)))
        .scalars()
        .all()
    )
    set_countries(to_info(r) for r in rows)


async def reseed_countries(session: AsyncSession) -> None:
    """Settings › Reset database: back to the seed countries as migration 0045 made them. Runs
    after employees, worksites and holidays are deleted. The caller commits, then reloads."""
    seed_codes = [c.code for c in SEED_COUNTRIES]
    await session.execute(
        text("DELETE FROM countries WHERE NOT (code = ANY(:codes))"), {"codes": seed_codes}
    )
    now = datetime.now(UTC)
    for i, c in enumerate(SEED_COUNTRIES):
        row = await session.get(Country, c.code)
        values = {
            "name": c.name,
            "short_name": c.short_name,
            "currency_code": c.currency,
            "currency_symbol": c.symbol,
            "time_zone": c.time_zone,
            "weekly_off_day": c.default_weekly_off_day,
            "map_bounds": list(c.map_bounds) if c.map_bounds else None,
            "sort_order": i,
            "is_active": True,
            "updated_at": now,
        }
        if row is None:
            session.add(Country(code=c.code, created_at=now, **values))
        else:
            for k, v in values.items():
                setattr(row, k, v)
    await session.flush()


def _bad(field: str, message: str) -> AppError:
    return AppError(
        code="INVALID_COUNTRY", message=message, status_code=422, extra={"field": field}
    )


def _clean_text(value: Any, field: str, max_len: int) -> str:
    s = str(value or "").strip()
    if not s:
        raise _bad(field, f"{field.replace('_', ' ').capitalize()} is required.")
    if len(s) > max_len:
        raise _bad(
            field, f"{field.replace('_', ' ').capitalize()} is at most {max_len} characters."
        )
    return s


def _clean_time_zone(value: Any) -> str:
    tz = str(value or "").strip()
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise _bad(
            "time_zone", f"'{tz}' isn't a time zone. Use an IANA name such as Asia/Dubai."
        ) from exc
    return tz


def _clean_currency(value: Any) -> str:
    cur = str(value or "").strip().upper()
    if len(cur) != 3 or not cur.isalpha():
        raise _bad("currency_code", "The currency code is three letters, such as AED.")
    return cur


def _clean_weekday(value: Any) -> str:
    day = str(value or "").strip().upper()
    if day not in WEEKDAYS:
        raise _bad("weekly_off_day", f"The weekly off is one of {', '.join(WEEKDAYS)}.")
    return day


def _clean_bounds(value: Any) -> list[float] | None:
    if value in (None, [], ""):
        return None
    try:
        b = [float(v) for v in value]
    except (TypeError, ValueError) as exc:
        raise _bad("map_bounds", "The map area is four numbers.") from exc
    if len(b) != 4:
        raise _bad("map_bounds", "The map area is four numbers.")
    min_lng, min_lat, max_lng, max_lat = b
    if not (-180 <= min_lng < max_lng <= 180 and -90 <= min_lat < max_lat <= 90):
        raise _bad(
            "map_bounds",
            "The map area is west, south, east, north (longitude then latitude), west < east "
            "and south < north.",
        )
    return b


async def _get(session: AsyncSession, code: str) -> Country:
    row = await session.get(Country, (code or "").strip().upper())
    if row is None:
        raise AppError(code="NOT_FOUND", message=f"Country '{code}' not found.", status_code=404)
    return row


async def country_usage(session: AsyncSession, code: str) -> dict[str, int]:
    """How many active employees and worksites, and payroll runs, use the country. Plain SQL:
    settings sits below the modules that own those tables."""
    counts = (
        await session.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM employees WHERE country = :c AND is_active) AS employees, "
                "(SELECT count(*) FROM worksites WHERE country = :c AND is_active) AS worksites, "
                "(SELECT count(*) FROM employees WHERE country = :c) AS all_employees, "
                "(SELECT count(*) FROM worksites WHERE country = :c) AS all_worksites, "
                "(SELECT count(*) FROM payroll_runs WHERE country = :c) AS payroll_runs"
            ),
            {"c": code},
        )
    ).one()
    return dict(counts._mapping)


@dataclass
class CountryChange:
    """What the route audits (settings can't import audit; they share a layer), then commits
    and reloads the list with ``load_countries``."""

    row: Country
    action: str | None  # None: nothing changed
    diff: dict[str, Any]


class CountriesService:
    @staticmethod
    async def list_countries(session: AsyncSession) -> list[Country]:
        res = await session.execute(select(Country).order_by(Country.sort_order, Country.code))
        return list(res.scalars().all())

    @staticmethod
    async def create_country(
        session: AsyncSession,
        data: dict[str, Any],
        copy_from: str,
        actor_user_id: Any = None,
    ) -> CountryChange:
        code = str(data.get("code") or "").strip().upper()
        if len(code) != 2 or not code.isalpha():
            raise _bad("code", "The code is two letters (ISO 3166), such as QA.")
        if await session.get(Country, code) is not None:
            raise AppError(
                code="COUNTRY_EXISTS",
                message=f"Country {code} already exists.",
                status_code=409,
                extra={"field": "code"},
            )
        source = await _get(session, copy_from)
        next_order = (
            await session.execute(select(func.coalesce(func.max(Country.sort_order), -1)))
        ).scalar_one() + 1
        now = datetime.now(UTC)
        row = Country(
            code=code,
            name=_clean_text(data.get("name"), "name", 100),
            short_name=_clean_text(data.get("short_name") or data.get("name"), "short_name", 50),
            currency_code=_clean_currency(data.get("currency_code")),
            currency_symbol=_clean_text(
                data.get("currency_symbol") or data.get("currency_code"), "currency_symbol", 10
            ),
            time_zone=_clean_time_zone(data.get("time_zone")),
            weekly_off_day=_clean_weekday(data.get("weekly_off_day")),
            map_bounds=_clean_bounds(data.get("map_bounds")),
            sort_order=next_order,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.flush()

        # Every company setting of the source country, with the same dates.
        own = {"currency": row.currency_code, "default_weekly_off_day": row.weekly_off_day}
        settings = (
            (
                await session.execute(
                    select(CompanySettingValue).where(CompanySettingValue.country == source.code)
                )
            )
            .scalars()
            .all()
        )
        copied_settings = 0
        seen_own: set[str] = set()
        for s in settings:
            value = own.get(s.setting_key, s.value)
            if s.setting_key in own:
                seen_own.add(s.setting_key)
            session.add(
                CompanySettingValue(
                    setting_key=s.setting_key,
                    country=code,
                    value=value,
                    unit=s.unit,
                    effective_from=s.effective_from,
                    effective_to=s.effective_to,
                    created_by_user_id=actor_user_id,
                )
            )
            copied_settings += 1
        for key in _OWN_VALUE_SETTINGS:
            if key not in seen_own:
                session.add(
                    CompanySettingValue(
                        setting_key=key,
                        country=code,
                        value=own[key],
                        effective_from=DEFAULTS_EFFECTIVE_FROM,
                        created_by_user_id=actor_user_id,
                    )
                )

        # The company and drivers time rules.
        rules = (
            (
                await session.execute(
                    select(TimeRule).where(
                        TimeRule.country == source.code,
                        TimeRule.is_active.is_(True),
                        TimeRule.scope_type.in_(COPIED_RULE_SCOPES),
                        TimeRule.scope_employee_id.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for r in rules:
            values = {
                c.key: getattr(r, c.key)
                for c in TimeRule.__table__.columns
                if c.key not in _RULE_SKIP
            }
            session.add(
                TimeRule(**values, country=code, created_by_user_id=actor_user_id, version=1)
            )

        await session.flush()
        return CountryChange(
            row=row,
            action="COUNTRY_ADDED",
            diff={
                "name": row.name,
                "currency_code": row.currency_code,
                "time_zone": row.time_zone,
                "weekly_off_day": row.weekly_off_day,
                "copied_from": source.code,
                "settings_copied": copied_settings,
                "time_rules_copied": len(rules),
            },
        )

    @staticmethod
    async def update_country(
        session: AsyncSession,
        code: str,
        data: dict[str, Any],
    ) -> CountryChange:
        row = await _get(session, code)
        before = {k: getattr(row, k) for k in data if hasattr(row, k)}
        changes: dict[str, Any] = {}
        if "name" in data:
            changes["name"] = _clean_text(data["name"], "name", 100)
        if "short_name" in data:
            changes["short_name"] = _clean_text(data["short_name"], "short_name", 50)
        if "currency_symbol" in data:
            changes["currency_symbol"] = _clean_text(data["currency_symbol"], "currency_symbol", 10)
        if "weekly_off_day" in data:
            changes["weekly_off_day"] = _clean_weekday(data["weekly_off_day"])
        if "map_bounds" in data:
            changes["map_bounds"] = _clean_bounds(data["map_bounds"])
        if "sort_order" in data and data["sort_order"] is not None:
            changes["sort_order"] = int(data["sort_order"])
        locked = {}
        if "currency_code" in data:
            locked["currency_code"] = _clean_currency(data["currency_code"])
        if "time_zone" in data:
            locked["time_zone"] = _clean_time_zone(data["time_zone"])
        locked = {k: v for k, v in locked.items() if getattr(row, k) != v}
        if locked:
            usage = await country_usage(session, row.code)
            if usage["all_employees"] or usage["all_worksites"] or usage["payroll_runs"]:
                raise AppError(
                    code="COUNTRY_IN_USE",
                    message=(
                        f"{row.name}'s {' and '.join(k.replace('_', ' ') for k in locked)} can't "
                        "change: employees, worksites or payroll runs already use it, and their "
                        "past pay and days would change. Add a new country instead."
                    ),
                    status_code=409,
                    extra={"fields": sorted(locked), **usage},
                )
            changes.update(locked)
        if "is_active" in data and data["is_active"] is not None:
            active = bool(data["is_active"])
            if not active and row.is_active:
                if row.code == DEFAULT_COUNTRY:
                    raise AppError(
                        code="COUNTRY_IN_USE",
                        message=f"{row.name} is the default country and can't be deactivated.",
                        status_code=409,
                    )
                usage = await country_usage(session, row.code)
                if usage["employees"] or usage["worksites"]:
                    raise AppError(
                        code="COUNTRY_IN_USE",
                        message=(
                            f"{row.name} has {usage['employees']} active employees and "
                            f"{usage['worksites']} active worksites. Move or deactivate them "
                            "first."
                        ),
                        status_code=409,
                        extra=usage,
                    )
            changes["is_active"] = active
        changes = {k: v for k, v in changes.items() if getattr(row, k) != v}
        if not changes:
            return CountryChange(row=row, action=None, diff={})
        for k, v in changes.items():
            setattr(row, k, v)
        row.updated_at = datetime.now(UTC)
        action = "COUNTRY_UPDATED"
        if set(changes) == {"is_active"}:
            action = "COUNTRY_REACTIVATED" if changes["is_active"] else "COUNTRY_DEACTIVATED"
        await session.flush()
        return CountryChange(
            row=row,
            action=action,
            diff={k: {"old": before.get(k), "new": v} for k, v in changes.items()},
        )
