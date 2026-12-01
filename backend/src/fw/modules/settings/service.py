from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import extract, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.errors import AppError
from fw.modules.settings.defaults import DEFAULT_COMPANY_SETTINGS, DEFAULTS_EFFECTIVE_FROM
from fw.modules.settings.models import CompanySettingValue, ConsentPolicy, PublicHoliday, TimeRule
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
    WorkerContext,
    missing_default_fields,
)
from fw.rules.time_rules import (
    resolve_time_schedule as domain_resolve_time_schedule,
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
            applies_to=r.applies_to,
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


async def load_default_times(session: AsyncSession, country: str) -> DefaultTimes:
    """The company default planned times for a country (``default_*`` settings, current value)."""

    async def get(key: str) -> Any:
        return await SettingsService.get_setting(session, key, country=country)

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
    """A company default rule (company-wide, all sites, no end date) must set all five planned
    points; narrower rules override only what they set and inherit the rest from it."""
    missing = missing_default_fields(rule)
    if missing:
        names = ", ".join(_FIELD_LABELS[f] for f in DEFAULT_RULE_FIELDS if f in missing)
        raise AppError(
            code="DEFAULT_RULE_INCOMPLETE",
            message=(
                "A company default rule (company-wide, all sites, no end date) must set all "
                f"five planned times. Missing: {names}."
            ),
            status_code=422,
        )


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
        scope_type: str | None = None,
        country: str | None = None,
        scoped_employee_ids: set[UUID] | None = None,
    ) -> list[TimeRule]:
        """List time rules, filtered by user reporting scope."""
        query = select(TimeRule).where(TimeRule.is_active.is_(True))

        if scope_type:
            query = query.where(TimeRule.scope_type == scope_type)
        if country:
            query = query.where(or_(TimeRule.country == country, TimeRule.country.is_(None)))

        # For Engineer scope: they can view COMPANY/DRIVERS and their scoped TEAM/EMPLOYEE rules
        if scoped_employee_ids is not None:
            query = query.where(
                or_(
                    TimeRule.scope_type.in_(["COMPANY", "DRIVERS"]),
                    TimeRule.scope_employee_id.in_(scoped_employee_ids),
                )
            )

        query = query.order_by(TimeRule.start_date.desc(), TimeRule.name.asc())
        res = await session.execute(query)
        return list(res.scalars().all())

    @staticmethod
    async def get_time_rule(session: AsyncSession, rule_id: UUID) -> TimeRule:
        query = select(TimeRule).where(TimeRule.id == rule_id)
        res = await session.execute(query)
        rule = res.scalar_one_or_none()
        if not rule:
            raise AppError(code="NOT_FOUND", message="Time rule not found.", status_code=404)
        return rule

    @staticmethod
    async def create_time_rule(
        session: AsyncSession,
        payload: TimeRuleCreate,
        user_id: UUID | None,
        user_role: str,
        scoped_employee_ids: set[UUID] | None,
    ) -> TimeRule:
        """Create a new time rule with scope enforcement."""
        scope_upper = payload.scope_type.upper()

        if user_role == "ENGINEER":
            if scope_upper in ("COMPANY", "DRIVERS"):
                raise AppError(
                    code="OUT_OF_SCOPE",
                    message="Engineers cannot create company or driver time rules.",
                    status_code=403,
                )
            if not payload.scope_employee_id or payload.scope_employee_id not in (
                scoped_employee_ids or set()
            ):
                raise AppError(
                    code="OUT_OF_SCOPE",
                    message="Target employee or manager is outside your reporting scope.",
                    status_code=403,
                )

        require_complete_default_rule(payload)

        rule = TimeRule(
            name=payload.name,
            country=payload.country,
            scope_type=scope_upper,
            scope_employee_id=payload.scope_employee_id,
            applies_to=payload.applies_to.upper(),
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
        session.add(rule)
        await session.flush()
        return rule

    @staticmethod
    async def update_time_rule(
        session: AsyncSession,
        rule_id: UUID,
        payload: TimeRuleUpdate,
        user_role: str,
        scoped_employee_ids: set[UUID] | None,
    ) -> TimeRule:
        """Update an existing time rule with optimistic locking and scope check."""
        rule = await SettingsService.get_time_rule(session, rule_id)

        if rule.version != payload.version:
            raise AppError(
                code="VERSION_CONFLICT",
                message="Time rule was modified concurrently. Refresh and retry.",
                status_code=409,
            )

        if user_role == "ENGINEER":
            if rule.scope_type in ("COMPANY", "DRIVERS"):
                raise AppError(
                    code="OUT_OF_SCOPE",
                    message="Engineers cannot edit company or driver time rules.",
                    status_code=403,
                )
            if rule.scope_employee_id not in (scoped_employee_ids or set()):
                raise AppError(
                    code="OUT_OF_SCOPE",
                    message="Time rule is outside your reporting scope.",
                    status_code=403,
                )
            if payload.scope_employee_id is not None and payload.scope_employee_id not in (
                scoped_employee_ids or set()
            ):
                raise AppError(
                    code="OUT_OF_SCOPE",
                    message="New target employee/manager is outside your reporting scope.",
                    status_code=403,
                )

        for attr in (
            "name",
            "country",
            "scope_type",
            "scope_employee_id",
            "applies_to",
            "start_date",
            "end_date",
            "accommodation_start",
            "first_site_start",
            "break_minutes",
            "last_site_end",
            "accommodation_end",
            "standard_hours_change_minutes",
            "notes",
            "is_active",
        ):
            val = getattr(payload, attr)
            if val is not None:
                setattr(rule, attr, val)

        if rule.is_active:
            require_complete_default_rule(rule)

        rule.version += 1
        await session.flush()
        return rule

    @staticmethod
    async def delete_time_rule(
        session: AsyncSession,
        rule_id: UUID,
        user_role: str,
        scoped_employee_ids: set[UUID] | None,
    ) -> TimeRule:
        rule = await SettingsService.get_time_rule(session, rule_id)
        if user_role == "ENGINEER":
            if rule.scope_type in ("COMPANY", "DRIVERS") or rule.scope_employee_id not in (
                scoped_employee_ids or set()
            ):
                raise AppError(
                    code="OUT_OF_SCOPE",
                    message="Cannot deactivate a rule outside your reporting scope.",
                    status_code=403,
                )
        rule.is_active = False
        await session.flush()
        return rule

    @staticmethod
    async def resolve_worker_schedule(
        session: AsyncSession,
        worker: WorkerContext,
        target_date: date,
        is_outdoor: bool | None = None,
    ) -> ResolvedTimeSchedule:
        """Resolve effective planned schedule using pure domain rule resolver."""
        query = select(TimeRule).where(
            TimeRule.is_active.is_(True),
            or_(TimeRule.country == worker.country, TimeRule.country.is_(None)),
        )
        res = await session.execute(query)
        orm_rules = list(res.scalars().all())

        rule_defs = [
            TimeRuleDefinition(
                id=r.id,
                name=r.name,
                country=r.country,
                scope_type=r.scope_type,
                scope_employee_id=r.scope_employee_id,
                applies_to=r.applies_to,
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
            for r in orm_rules
        ]

        return domain_resolve_time_schedule(
            rules=rule_defs,
            worker=worker,
            target_date=target_date,
            is_outdoor=is_outdoor,
        )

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
