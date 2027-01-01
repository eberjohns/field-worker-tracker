from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import extract, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.errors import AppError
from fw.modules.settings.defaults import DEFAULT_COMPANY_SETTINGS, DEFAULTS_EFFECTIVE_FROM
from fw.modules.settings.models import (
    CompanySettingValue,
    ConsentPolicy,
    PublicHoliday,
    TimeRule,
    TimeRuleWorksite,
)
from fw.modules.settings.schemas import (
    ConsentPolicyCreate,
    PublicHolidayCreate,
    PublicHolidayGroupUpdate,
    TimeRuleCreate,
    TimeRuleUpdate,
)
from fw.rules.time_rules import (
    DEFAULT_RULE_FIELDS,
    DefaultTimes,
    ResolvedTimeSchedule,
    TimeRuleDefinition,
    TimeRuleLevel,
    WorkerContext,
    missing_default_fields,
    resolve_day_schedule,
    rule_level,
)

MAX_HOLIDAY_RANGE_DAYS = 14


def time_rule_definitions(rows: Sequence[TimeRule]) -> list[TimeRuleDefinition]:
    """Time rule rows as the pure resolver's definitions (``fw.rules.time_rules``)."""
    return [
        TimeRuleDefinition(
            id=r.id,
            name=r.name,
            country=r.country,
            scope_type=r.scope_type,
            scope_employee_id=r.scope_employee_id,
            worksite_ids=frozenset(r.worksite_ids),
            start_date=r.start_date,
            end_date=r.end_date,
            accommodation_start=r.accommodation_start,
            first_site_start=r.first_site_start,
            break_minutes=r.break_minutes,
            last_site_end=r.last_site_end,
            accommodation_end=r.accommodation_end,
            standard_hours_change_minutes=r.standard_hours_change_minutes,
            notes=r.notes,
            is_active=r.is_active,
        )
        for r in rows
    ]


async def country_time_rules(session: AsyncSession, country: str) -> list[TimeRule]:
    """The active rules that can apply in ``country`` (its own and the all-country ones)."""
    stmt = select(TimeRule).where(
        TimeRule.is_active.is_(True),
        or_(TimeRule.country == country, TimeRule.country.is_(None)),
    )
    return list((await session.execute(stmt)).scalars().all())


async def resolve_worker_day(
    session: AsyncSession,
    worker: WorkerContext,
    day: date,
    site_ids: Sequence[UUID],
    salary_break_minutes: int | None = None,
) -> ResolvedTimeSchedule:
    """The shared resolver (DEC-71) with the worker's country rules and the company defaults in
    force on ``day``. Attendance, the planners and the Settings check call this; the phone's
    DAY_PLAN batch loads the same inputs once per country and calls the pure resolver."""
    rules = time_rule_definitions(await country_time_rules(session, worker.country))
    defaults = await load_default_times(session, worker.country, as_of=day)
    return resolve_day_schedule(rules, worker, day, site_ids, defaults, salary_break_minutes)


def _setting_time(value: Any, default: time) -> time:
    if isinstance(value, time):
        return value
    if isinstance(value, str):
        try:
            parts = value.strip().split(":")
            return time(int(parts[0]), int(parts[1]))
        except Exception:
            pass
    return default


async def load_default_times(
    session: AsyncSession, country: str, as_of: date | None = None
) -> DefaultTimes:
    """The company default planned times for a country (``default_*`` settings) in force on
    ``as_of`` (default today)."""

    async def get(key: str) -> Any:
        return await SettingsService.get_setting(session, key, country=country, as_of=as_of)

    raw_break = await get("default_break_minutes") or 30
    try:
        break_minutes = int(raw_break)
    except Exception:
        break_minutes = 30
    return DefaultTimes(
        accommodation_start=_setting_time(
            await get("default_accommodation_start") or "05:00", time(5, 0)
        ),
        first_site_start=_setting_time(
            await get("default_first_site_start") or "06:00", time(6, 0)
        ),
        break_minutes=break_minutes,
        last_site_end=_setting_time(await get("default_last_site_end") or "15:30", time(15, 30)),
        accommodation_end=_setting_time(
            await get("default_accommodation_end") or "17:00", time(17, 0)
        ),
    )


_FIELD_LABELS = {
    "accommodation_start": "accommodation start",
    "first_site_start": "first site start",
    "break_minutes": "break",
    "last_site_end": "last site end",
    "accommodation_end": "accommodation end",
}


def require_complete_default_rule(rule: Any) -> None:
    """The company default rule (a Company rule with no end date) must set all five planned
    points; the other levels override only what they set and inherit the rest (DEC-71)."""
    missing = missing_default_fields(rule)
    if missing:
        names = ", ".join(_FIELD_LABELS[f] for f in DEFAULT_RULE_FIELDS if f in missing)
        raise AppError(
            code="DEFAULT_RULE_INCOMPLETE",
            message=(
                "The company default rule (a Company rule with no end date) must set all five "
                f"planned times. Missing: {names}."
            ),
            status_code=422,
        )


TESTING_LOCATIONS_KEY = "allow_outside_locations_for_testing"
"""Company setting (global, off by default; client feedback 22 Dec 2026, owner 3 Jan 2027):
a place outside every country's map area is fine, for testing from elsewhere. My Location on
the boundary editor works anywhere and boundaries outside the country get no warning. Swapped
longitude and latitude are still refused."""


async def outside_locations_allowed(session: AsyncSession) -> bool:
    value = await SettingsService.get_setting(session, TESTING_LOCATIONS_KEY, None, None, False)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes")


class SettingsService:
    @staticmethod
    async def get_setting(
        session: AsyncSession,
        key: str,
        country: str | None = None,
        as_of: date | None = None,
        default: Any = None,
    ) -> Any:
        """Resolve effective-dated company setting value for (key, country, date)."""
        target_date = as_of or datetime.now(UTC).date()

        query = (
            select(CompanySettingValue)
            .where(
                CompanySettingValue.setting_key == key,
                CompanySettingValue.effective_from <= target_date,
                or_(
                    CompanySettingValue.effective_to.is_(None),
                    CompanySettingValue.effective_to >= target_date,
                ),
            )
            .order_by(
                CompanySettingValue.country.desc().nulls_last(),
                CompanySettingValue.effective_from.desc(),
            )
        )
        if country:
            query = query.where(
                or_(
                    CompanySettingValue.country == country,
                    CompanySettingValue.country.is_(None),
                )
            )
        else:
            query = query.where(CompanySettingValue.country.is_(None))

        res = await session.execute(query)
        setting = res.scalars().first()
        if setting:
            return setting.value
        return default

    @staticmethod
    async def seed_default_settings(session: AsyncSession) -> int:
        """Insert the default company settings (migration 0003 values, effective 1 Jan 2026).

        Called after "Reset database", which deletes every setting row, so payroll and the
        other modules work straight away without reimporting Company_Settings.
        """
        for key, country, value, unit in DEFAULT_COMPANY_SETTINGS:
            session.add(
                CompanySettingValue(
                    setting_key=key,
                    country=country,
                    value=value,
                    unit=unit,
                    effective_from=DEFAULTS_EFFECTIVE_FROM,
                )
            )
        await session.flush()
        return len(DEFAULT_COMPANY_SETTINGS)

    @staticmethod
    async def set_setting(
        session: AsyncSession,
        key: str,
        value: Any,
        country: str | None = None,
        effective_from: date | None = None,
        unit: str | None = None,
        created_by_user_id: UUID | None = None,
    ) -> CompanySettingValue:
        """Insert an effective-dated value; the timeline of (key, country) stays non-overlapping.

        - A value on a date that already has one replaces it (same row).
        - The row covering the new date is closed the day before it.
        - A back-dated value (an import of the 2026-01-01 defaults after a later change, say)
          ends the day before the next later value instead of staying open beside it.
        """
        eff_from = effective_from or datetime.now(UTC).date()

        query = select(CompanySettingValue).where(CompanySettingValue.setting_key == key)
        if country is not None:
            query = query.where(CompanySettingValue.country == country)
        else:
            query = query.where(CompanySettingValue.country.is_(None))
        rows = list((await session.execute(query)).scalars().all())

        same_day = next((r for r in rows if r.effective_from == eff_from), None)
        if same_day is not None:
            same_day.value = value
            if unit is not None:
                same_day.unit = unit
            await session.flush()
            return same_day

        for prev in rows:
            if prev.effective_from < eff_from and (
                prev.effective_to is None or prev.effective_to >= eff_from
            ):
                prev.effective_to = eff_from - timedelta(days=1)
        later = [r.effective_from for r in rows if r.effective_from > eff_from]
        eff_to = min(later) - timedelta(days=1) if later else None

        row = CompanySettingValue(
            setting_key=key,
            country=country,
            value=value,
            unit=unit,
            effective_from=eff_from,
            effective_to=eff_to,
            created_by_user_id=created_by_user_id,
        )
        session.add(row)
        await session.flush()
        return row

    @staticmethod
    async def list_settings_resolved(
        session: AsyncSession,
        country: str | None = None,
        as_of: date | None = None,
    ) -> list[CompanySettingValue]:
        """List all resolved settings in effect as of the given date."""
        target_date = as_of or datetime.now(UTC).date()

        query = select(CompanySettingValue).where(
            CompanySettingValue.effective_from <= target_date,
            or_(
                CompanySettingValue.effective_to.is_(None),
                CompanySettingValue.effective_to >= target_date,
            ),
        )
        if country:
            query = query.where(
                or_(
                    CompanySettingValue.country == country,
                    CompanySettingValue.country.is_(None),
                )
            )

        res = await session.execute(query)
        all_matches = list(res.scalars().all())

        # Disambiguate by (setting_key): country-specific wins over NULL country
        resolved_map: dict[str, CompanySettingValue] = {}
        # Sort so country-specific rows processed last and override NULL-country rows
        all_matches.sort(
            key=lambda r: (
                1 if r.country else 0,
                r.effective_from.toordinal(),
            )
        )
        for r in all_matches:
            resolved_map[r.setting_key] = r

        return list(resolved_map.values())

    @staticmethod
    async def get_setting_history(
        session: AsyncSession,
        key: str,
        country: str | None = None,
    ) -> list[CompanySettingValue]:
        """Fetch chronological audit history of a setting."""
        query = select(CompanySettingValue).where(CompanySettingValue.setting_key == key)
        if country:
            query = query.where(
                or_(
                    CompanySettingValue.country == country,
                    CompanySettingValue.country.is_(None),
                )
            )
        query = query.order_by(CompanySettingValue.effective_from.desc())
        res = await session.execute(query)
        return list(res.scalars().all())

    # --- Time Rules ---

    @staticmethod
    async def list_time_rules(
        session: AsyncSession,
        level: str | None = None,
        country: str | None = None,
        worksite_id: UUID | None = None,
        employee_id: UUID | None = None,
        include_ended: bool = True,
    ) -> list[TimeRule]:
        """Active time rules, optionally of one level, one worksite (WORKSITES rules covering
        it) or one employee (EMPLOYEE rules for them). Visibility is the caller's job."""
        query = select(TimeRule).where(TimeRule.is_active.is_(True))
        lv = (level or "").upper()
        if lv == TimeRuleLevel.COMPANY_DEFAULT:
            query = query.where(TimeRule.scope_type == "COMPANY", TimeRule.end_date.is_(None))
        elif lv == TimeRuleLevel.COMPANY_SEASON:
            query = query.where(TimeRule.scope_type == "COMPANY", TimeRule.end_date.is_not(None))
        elif lv in ("WORKSITES", "DRIVERS", "EMPLOYEE"):
            query = query.where(TimeRule.scope_type == lv)
        if country:
            query = query.where(or_(TimeRule.country == country, TimeRule.country.is_(None)))
        if worksite_id is not None:
            query = query.where(
                TimeRule.scope_type == "WORKSITES",
                TimeRule.id.in_(
                    select(TimeRuleWorksite.time_rule_id).where(
                        TimeRuleWorksite.worksite_id == worksite_id
                    )
                ),
            )
        if employee_id is not None:
            query = query.where(
                TimeRule.scope_type == "EMPLOYEE", TimeRule.scope_employee_id == employee_id
            )
        if not include_ended:
            query = query.where(
                or_(TimeRule.end_date.is_(None), TimeRule.end_date >= datetime.now(UTC).date())
            )
        query = query.order_by(TimeRule.start_date.desc(), TimeRule.name.asc())
        return list((await session.execute(query)).scalars().all())

    @staticmethod
    async def get_time_rule(session: AsyncSession, rule_id: UUID) -> TimeRule:
        query = select(TimeRule).where(TimeRule.id == rule_id)
        res = await session.execute(query)
        rule = res.scalar_one_or_none()
        if not rule:
            raise AppError(code="NOT_FOUND", message="Time rule not found.", status_code=404)
        return rule

    @staticmethod
    def scope_for_level(level: str | None, scope_type: str | None, end_date: date | None) -> str:
        """The stored scope type for a new rule; refuses TEAM and checks default vs season."""
        lv = (level or "").upper()
        if not lv:
            st = (scope_type or "").upper()
            if st == "TEAM":
                raise AppError(
                    code="TEAM_RULES_REMOVED",
                    message=(
                        "Crew (TEAM) rules no longer exist. Add an Employee rule for each person, "
                        "or a Worksites rule for their sites."
                    ),
                    status_code=422,
                )
            found = rule_level(st, end_date)
            if found is None:
                raise AppError(
                    code="INVALID_LEVEL",
                    message=f"Unknown rule level '{scope_type}'.",
                    status_code=422,
                )
            lv = str(found)
        if lv == TimeRuleLevel.COMPANY_DEFAULT:
            if end_date is not None:
                raise AppError(
                    code="INVALID_LEVEL",
                    message="The company default has no end date. Give a season an end date.",
                    status_code=422,
                )
            return "COMPANY"
        if lv == TimeRuleLevel.COMPANY_SEASON:
            if end_date is None:
                raise AppError(
                    code="SEASON_NEEDS_END_DATE",
                    message="A company season needs an end date.",
                    status_code=422,
                )
            return "COMPANY"
        if lv in ("WORKSITES", "DRIVERS", "EMPLOYEE"):
            return lv
        if lv == "TEAM":
            return SettingsService.scope_for_level(None, "TEAM", end_date)
        raise AppError(
            code="INVALID_LEVEL", message=f"Unknown rule level '{level}'.", status_code=422
        )

    @staticmethod
    def check_targets(
        scope_type: str, scope_employee_id: UUID | None, worksite_ids: list[UUID]
    ) -> None:
        if scope_type == "EMPLOYEE" and scope_employee_id is None:
            raise AppError(
                code="EMPLOYEE_REQUIRED", message="Choose the employee.", status_code=422
            )
        if scope_type == "WORKSITES" and not worksite_ids:
            raise AppError(
                code="WORKSITES_REQUIRED", message="Choose at least one worksite.", status_code=422
            )

    @staticmethod
    async def create_time_rule(
        session: AsyncSession, payload: TimeRuleCreate, user_id: UUID | None
    ) -> TimeRule:
        """Create a rule. Permissions and the payroll guard are checked by the API."""
        scope = SettingsService.scope_for_level(payload.level, payload.scope_type, payload.end_date)
        if payload.end_date is not None and payload.end_date < payload.start_date:
            raise AppError(
                code="INVALID_RANGE",
                message="The end date is before the start date.",
                status_code=422,
            )
        SettingsService.check_targets(scope, payload.scope_employee_id, payload.worksite_ids)
        rule = TimeRule(
            name=payload.name,
            country=payload.country,
            scope_type=scope,
            scope_employee_id=payload.scope_employee_id if scope == "EMPLOYEE" else None,
            start_date=payload.start_date,
            end_date=payload.end_date,
            accommodation_start=payload.accommodation_start,
            first_site_start=payload.first_site_start,
            break_minutes=payload.break_minutes,
            last_site_end=payload.last_site_end,
            accommodation_end=payload.accommodation_end,
            standard_hours_change_minutes=payload.standard_hours_change_minutes,
            notes=payload.notes,
            created_by_user_id=user_id,
        )
        rule.worksite_links = []
        if scope == "WORKSITES":
            rule.set_worksites(payload.worksite_ids)
        require_complete_default_rule(rule)
        session.add(rule)
        await session.flush()
        return rule

    _EDITABLE = (
        "name",
        "country",
        "scope_employee_id",
        "start_date",
        "end_date",
        "accommodation_start",
        "first_site_start",
        "break_minutes",
        "last_site_end",
        "accommodation_end",
        "standard_hours_change_minutes",
        "notes",
    )

    @staticmethod
    async def update_time_rule(
        session: AsyncSession, rule: TimeRule, payload: TimeRuleUpdate, user_id: UUID | None
    ) -> tuple[TimeRule, TimeRule | None]:
        """Apply an edit (only the fields sent; ``null`` clears). With ``effective_from`` after
        the rule's start, the rule ends the day before and a new version carries the edit from
        that day. Returns (the edited or ended rule, the new version or None)."""
        if rule.version != payload.version:
            raise AppError(
                code="VERSION_CONFLICT",
                message="Time rule was modified concurrently. Refresh and retry.",
                status_code=409,
            )
        sent = payload.model_fields_set - {"version", "effective_from"}
        changes = {k: getattr(payload, k) for k in sent if k in SettingsService._EDITABLE}
        new_sites = payload.worksite_ids if "worksite_ids" in sent else None
        if "name" in changes and not changes["name"]:
            raise AppError(code="NAME_REQUIRED", message="The rule needs a name.", status_code=422)

        split_on = payload.effective_from
        target = rule
        new_version: TimeRule | None = None
        if (
            split_on is not None
            and split_on > rule.start_date
            and (changes or new_sites is not None)
        ):
            if rule.end_date is not None and split_on > rule.end_date:
                raise AppError(
                    code="INVALID_RANGE",
                    message="The change date is after the rule ends.",
                    status_code=422,
                )
            new_version = TimeRule(
                name=rule.name,
                country=rule.country,
                scope_type=rule.scope_type,
                scope_employee_id=rule.scope_employee_id,
                start_date=split_on,
                end_date=rule.end_date,
                accommodation_start=rule.accommodation_start,
                first_site_start=rule.first_site_start,
                break_minutes=rule.break_minutes,
                last_site_end=rule.last_site_end,
                accommodation_end=rule.accommodation_end,
                standard_hours_change_minutes=rule.standard_hours_change_minutes,
                notes=rule.notes,
                created_by_user_id=user_id,
            )
            new_version.worksite_links = []
            new_version.set_worksites(rule.worksite_ids)
            changes.pop("start_date", None)
            target = new_version
        for k, v in changes.items():
            setattr(target, k, v)
        if new_sites is not None and target.scope_type == "WORKSITES":
            target.set_worksites(new_sites)
        if target.end_date is not None and target.end_date < target.start_date:
            raise AppError(
                code="INVALID_RANGE",
                message="The end date is before the start date.",
                status_code=422,
            )
        SettingsService.check_targets(
            target.scope_type, target.scope_employee_id, target.worksite_ids
        )
        if "is_active" in payload.model_fields_set and payload.is_active is not None:
            rule.is_active = payload.is_active
        if target.is_active:
            require_complete_default_rule(target)
        if new_version is not None and split_on is not None:
            # The old version ends the day before; an old company default becomes history (it
            # already has all five times).
            rule.end_date = split_on - timedelta(days=1)
            session.add(new_version)
        rule.version += 1
        await session.flush()
        return rule, new_version

    @staticmethod
    async def deactivate_time_rule(session: AsyncSession, rule: TimeRule) -> TimeRule:
        rule.is_active = False
        rule.version += 1
        await session.flush()
        return rule

    # --- Public Holidays ---

    @staticmethod
    async def list_public_holidays(
        session: AsyncSession,
        country: str | None = None,
        year: int | None = None,
    ) -> list[PublicHoliday]:
        query = select(PublicHoliday)
        if country:
            query = query.where(PublicHoliday.country == country.upper())
        if year:
            query = query.where(extract("year", PublicHoliday.holiday_date) == year)
        query = query.order_by(PublicHoliday.holiday_date.asc())
        res = await session.execute(query)
        return list(res.scalars().all())

    @staticmethod
    def holiday_dates(from_date: date, to_date: date | None) -> list[date]:
        """The dates of a holiday range (one day when ``to_date`` is empty); at most 14."""
        last = to_date or from_date
        if last < from_date:
            raise AppError(
                code="VALIDATION_ERROR",
                message="The last day is before the first.",
                status_code=422,
            )
        if (last - from_date).days + 1 > MAX_HOLIDAY_RANGE_DAYS:
            raise AppError(
                code="VALIDATION_ERROR",
                message=f"A holiday can span at most {MAX_HOLIDAY_RANGE_DAYS} days.",
                status_code=422,
            )
        return [from_date + timedelta(days=i) for i in range((last - from_date).days + 1)]

    @staticmethod
    async def create_public_holiday(
        session: AsyncSession,
        payload: PublicHolidayCreate,
        user_id: UUID | None = None,
    ) -> list[PublicHoliday]:
        """One row per date of the range (a single day without ``to_date``)."""
        country = payload.country.upper()
        dates = SettingsService.holiday_dates(payload.holiday_date, payload.to_date)
        taken = (
            (
                await session.execute(
                    select(PublicHoliday.holiday_date).where(
                        PublicHoliday.country == country, PublicHoliday.holiday_date.in_(dates)
                    )
                )
            )
            .scalars()
            .all()
        )
        if taken:
            raise AppError(
                code="DUPLICATE_HOLIDAY",
                message=(
                    "A public holiday already exists on "
                    f"{', '.join(str(d) for d in sorted(taken))} for {country}."
                ),
                status_code=409,
            )
        name = payload.name.strip()
        if not name:
            raise AppError(code="VALIDATION_ERROR", message="A name is required.", status_code=422)
        rows = [
            PublicHoliday(
                holiday_date=d,
                name=name,
                country=country,
                is_tentative=payload.is_tentative,
                created_by_user_id=user_id,
            )
            for d in dates
        ]
        session.add_all(rows)
        await session.flush()
        return rows

    @staticmethod
    async def update_public_holiday_group(
        session: AsyncSession, payload: PublicHolidayGroupUpdate, user_id: UUID | None = None
    ) -> tuple[list[PublicHoliday], list[date], list[date]]:
        """Make the group's rows one per date of the new range, with the new name and flag.

        Returns (rows now in the group, dates added, dates removed); the caller checks the
        payroll lock on the added and removed dates before committing.
        """
        if not payload.ids:
            raise AppError(code="VALIDATION_ERROR", message="No holiday given.", status_code=422)
        existing = list(
            (await session.execute(select(PublicHoliday).where(PublicHoliday.id.in_(payload.ids))))
            .scalars()
            .all()
        )
        if len(existing) != len(set(payload.ids)):
            raise AppError(code="NOT_FOUND", message="Public holiday not found.", status_code=404)
        countries = {h.country for h in existing}
        if len(countries) != 1:
            raise AppError(
                code="VALIDATION_ERROR",
                message="A holiday belongs to one country.",
                status_code=422,
            )
        country = countries.pop()
        name = payload.name.strip()
        if not name:
            raise AppError(code="VALIDATION_ERROR", message="A name is required.", status_code=422)
        new_dates = SettingsService.holiday_dates(payload.from_date, payload.to_date)
        old_by_date = {h.holiday_date: h for h in existing}
        added = [d for d in new_dates if d not in old_by_date]
        removed = [d for d in old_by_date if d not in new_dates]
        if added:
            clash = (
                (
                    await session.execute(
                        select(PublicHoliday.holiday_date).where(
                            PublicHoliday.country == country,
                            PublicHoliday.holiday_date.in_(added),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if clash:
                raise AppError(
                    code="DUPLICATE_HOLIDAY",
                    message=(
                        "Another public holiday already exists on "
                        f"{', '.join(str(d) for d in sorted(clash))}."
                    ),
                    status_code=409,
                )
        for d in removed:
            await session.delete(old_by_date[d])
        kept = [old_by_date[d] for d in new_dates if d in old_by_date]
        for h in kept:
            h.name = name
            h.is_tentative = payload.is_tentative
        new_rows = [
            PublicHoliday(
                holiday_date=d,
                name=name,
                country=country,
                is_tentative=payload.is_tentative,
                created_by_user_id=user_id,
            )
            for d in added
        ]
        session.add_all(new_rows)
        await session.flush()
        return sorted(kept + new_rows, key=lambda h: h.holiday_date), added, removed

    @staticmethod
    async def get_public_holidays(
        session: AsyncSession, holiday_ids: list[UUID]
    ) -> list[PublicHoliday]:
        rows = list(
            (await session.execute(select(PublicHoliday).where(PublicHoliday.id.in_(holiday_ids))))
            .scalars()
            .all()
        )
        if not rows or len(rows) != len(set(holiday_ids)):
            raise AppError(code="NOT_FOUND", message="Public holiday not found.", status_code=404)
        return rows

    @staticmethod
    async def delete_public_holiday(session: AsyncSession, holiday_id: UUID) -> None:
        query = select(PublicHoliday).where(PublicHoliday.id == holiday_id)
        res = await session.execute(query)
        holiday = res.scalar_one_or_none()
        if not holiday:
            raise AppError(code="NOT_FOUND", message="Public holiday not found.", status_code=404)
        await session.delete(holiday)
        await session.flush()

    # --- Consent Policies ---

    @staticmethod
    async def list_consent_policies(
        session: AsyncSession,
        language: str | None = None,
    ) -> list[ConsentPolicy]:
        query = select(ConsentPolicy)
        if language:
            query = query.where(ConsentPolicy.language == language)
        query = query.order_by(ConsentPolicy.version.desc(), ConsentPolicy.published_at.desc())
        res = await session.execute(query)
        return list(res.scalars().all())

    @staticmethod
    async def create_consent_policy(
        session: AsyncSession,
        payload: ConsentPolicyCreate,
        user_id: UUID | None = None,
    ) -> ConsentPolicy:
        query = select(ConsentPolicy).where(
            ConsentPolicy.version == payload.version,
            ConsentPolicy.language == payload.language,
        )
        res = await session.execute(query)
        if res.scalar_one_or_none():
            raise AppError(
                code="DUPLICATE_POLICY",
                message=f"Consent policy version {payload.version} ({payload.language}) already exists.",
                status_code=409,
            )

        policy = ConsentPolicy(
            version=payload.version,
            language=payload.language,
            title=payload.title,
            body=payload.body,
            published_by_user_id=user_id,
        )
        session.add(policy)
        await session.flush()
        return policy
