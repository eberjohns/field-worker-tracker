from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.config import get_settings
from fw.core.db import get_db
from fw.core.errors import AppError
from fw.core.events import ConsentPolicyPublished, HolidayChanged, event_bus
from fw.modules.audit import AuditService
from fw.modules.identity import (
    DefaultPasswordStatus,
    DefaultPasswordUpdate,
    User,
    get_current_user,
    get_default_password,
    hash_password,
    require_role,
    set_default_password,
    verify_password,
)
from fw.modules.lookups import LookupService
from fw.modules.org import default_password_max_days
from fw.modules.payroll.locks import locked_attendance_dates
from fw.modules.settings import (
    CompanySettingRead,
    CompanySettingUpdate,
    ConsentPolicyCreate,
    ConsentPolicyRead,
    CountriesService,
    CountryChange,
    CountryCreate,
    CountryRead,
    CountryUpdate,
    MapUsageIncrement,
    MapUsageService,
    MapUsageSummary,
    PublicHolidayCreate,
    PublicHolidayGroupUpdate,
    PublicHolidayRead,
    SettingsService,
    load_countries,
    reseed_countries,
)
from fw.rules.attendance.day_close import DAY_CLOSE_DELAY_KEY, parse_day_close_delay
from fw.rules.lookups import STAFF_GRADE_DESCRIPTION
from fw.rules.scheduling.leave import normalize_paid_leave_types
from fw.rules.settings_visibility import (
    INTERNAL_SETTING_KEYS,
    RETIRED_SETTING_KEYS,
    SECRET_SETTING_KEYS,
    can_read_setting,
    mask_setting_diff,
    shown_setting_value,
)

router = APIRouter(tags=["settings"])


# --- Google Maps usage (Batch 8, ADR-033) ---


@router.post("/map-usage", status_code=status.HTTP_204_NO_CONTENT)
async def record_map_usage(
    payload: MapUsageIncrement,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """The browser reports a Google map it created or a place search it sent."""
    await MapUsageService.record(session, get_settings().APP_ENV, payload.kind, payload.count)


@router.get("/map-usage", response_model=MapUsageSummary)
async def get_map_usage(
    months: int = Query(6, ge=1, le=24),
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> MapUsageSummary:
    """Map loads and place searches per month for this environment, with the soft limits."""
    return await MapUsageService.summary(session, get_settings().APP_ENV, months)


# --- Company Settings ---


@router.get("/settings", response_model=list[CompanySettingRead])
async def list_resolved_settings(
    country: str | None = None,
    as_of: date | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[CompanySettingRead]:
    settings = await SettingsService.list_settings_resolved(
        session=session, country=country, as_of=as_of
    )
    # Audit 2026-12-01 H2: pay/cost settings are Admin only. Retired keys (the old default
    # password, migration 0035) are never listed.
    return [
        _shown(s)
        for s in settings
        if s.setting_key not in RETIRED_SETTING_KEYS
        and s.setting_key not in INTERNAL_SETTING_KEYS
        and can_read_setting(s.setting_key, current_user.role)
    ]


def _shown(row: Any) -> CompanySettingRead:
    read = CompanySettingRead.model_validate(row)
    if read.setting_key in SECRET_SETTING_KEYS:
        read = read.model_copy(update={"value": shown_setting_value(read.setting_key, read.value)})
    return read


def _require_readable(key: str, user: User) -> None:
    if not can_read_setting(key, user.role):
        raise AppError(
            code="FORBIDDEN",
            message="Only administrators can see this setting.",
            status_code=403,
        )


@router.get("/settings/staff-grades", response_model=list[str])
async def list_staff_grades(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[str]:
    """Staff types for the budget-only checklist: the managed list (DEC-60).

    Deprecated: use ``GET /lookups/staff_grade_description``.
    """
    from fw.api.lookups import lookup_options

    return await lookup_options(session, STAFF_GRADE_DESCRIPTION)


# --- Company default password (owner, 7 Dec 2026) ---------------------------------------
# Declared before /settings/{key}. The password is never returned, logged or audited.


@router.get("/settings/default-password", response_model=DefaultPasswordStatus)
async def get_default_password_status(
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> DefaultPasswordStatus:
    row = await get_default_password(session)
    on_default = await session.scalar(
        select(func.count())
        .select_from(User)
        .where(User.awaiting_first_password.is_(True), User.is_active.is_(True))
    )
    return DefaultPasswordStatus(
        is_set=row is not None,
        set_at=row.set_at if row else None,
        accounts_on_default=int(on_default or 0),
        max_days=await default_password_max_days(session),
    )


@router.put("/settings/default-password", response_model=DefaultPasswordStatus)
async def put_default_password(
    payload: DefaultPasswordUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> DefaultPasswordStatus:
    """Set the company default password. Every account still on the default moves to the new
    one, and its expiry window restarts."""
    moved = await set_default_password(session, payload.password, actor_user_id=current_user.id)
    await AuditService.log_action(
        session=session,
        action="SET_DEFAULT_PASSWORD",
        entity_type="company_default_password",
        entity_id="1",
        diff={"accounts_moved": moved},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return await get_default_password_status(current_user, session)


@router.put("/settings/{key}", response_model=CompanySettingRead)
async def update_setting(
    key: str,
    payload: CompanySettingUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> CompanySettingRead:
    if key in RETIRED_SETTING_KEYS:
        raise AppError(
            code="SETTING_RETIRED",
            message=(
                "The company default password is no longer a company setting: the Admin sets it "
                "in Settings > Passwords, where only its hash is kept (DEC-74)."
            ),
            status_code=422,
        )
    if key in INTERNAL_SETTING_KEYS:
        raise AppError(
            code="SETTING_INTERNAL",
            message="This value is kept by the server itself and can't be set.",
            status_code=422,
        )
    value = payload.value
    if key == "paid_leave_types":  # DEC-78: only known leave types, each once
        try:
            value = normalize_paid_leave_types(value)
        except ValueError as exc:
            raise AppError(code="INVALID_SETTING_VALUE", message=str(exc), status_code=422) from exc
    if key == DAY_CLOSE_DELAY_KEY:  # whole minutes, 0 to 720 (owner, 11 Dec 2026)
        try:
            value = parse_day_close_delay(value)
        except ValueError as exc:
            raise AppError(code="INVALID_SETTING_VALUE", message=str(exc), status_code=422) from exc
    row = await SettingsService.set_setting(
        session=session,
        key=key,
        value=value,
        country=payload.country,
        effective_from=payload.effective_from,
        unit=payload.unit,
        created_by_user_id=current_user.id,
    )
    await AuditService.log_action(
        session=session,
        action="UPDATE_SETTING",
        entity_type="company_setting",
        entity_id=f"{key}:{payload.country or 'GLOBAL'}",
        diff=mask_setting_diff(
            {
                "key": key,
                "country": payload.country,
                "value": value,
                "effective_from": str(row.effective_from),
            }
        )
        or {},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return _shown(row)


@router.get("/settings/{key}/history", response_model=list[CompanySettingRead])
async def get_setting_history(
    key: str,
    country: str | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[CompanySettingRead]:
    _require_readable(key, current_user)
    rows = await SettingsService.get_setting_history(session=session, key=key, country=country)
    return [_shown(r) for r in rows]


# --- Public Holidays ---


@router.get("/public-holidays", response_model=list[PublicHolidayRead])
async def list_public_holidays(
    country: str | None = None,
    year: int | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[PublicHolidayRead]:
    holidays = await SettingsService.list_public_holidays(
        session=session, country=country, year=year
    )
    return [PublicHolidayRead.model_validate(h) for h in holidays]


async def _refuse_if_payroll_locked(session: AsyncSession, country: str, dates: list[date]) -> None:
    """A holiday date decides OT2: dates with attendance in an approved payroll can't change."""
    locked = await locked_attendance_dates(session, country, dates)
    if locked:
        raise AppError(
            code="HOLIDAY_PAYROLL_LOCKED",
            message=(
                "Payroll is approved for "
                f"{', '.join(d.isoformat() for d in sorted(locked))} and there is attendance on "
                "that date, so the holiday can't be added, moved or removed there."
            ),
            status_code=409,
        )


async def _publish_holiday_change(session: AsyncSession, country: str, dates: list[date]) -> None:
    """Tell the phones: re-send the DAY_PLAN of each date whose holiday status changed (O6)."""
    if not dates:
        return
    await session.flush()
    await event_bus.publish(
        HolidayChanged(country=country, dates=sorted(set(dates))), session=session
    )


def _holiday_diff(rows: list) -> dict:
    return {
        "dates": [str(h.holiday_date) for h in rows],
        "name": rows[0].name if rows else None,
        "country": rows[0].country if rows else None,
        "is_tentative": rows[0].is_tentative if rows else None,
    }


@router.post(
    "/public-holidays",
    response_model=list[PublicHolidayRead],
    status_code=status.HTTP_201_CREATED,
)
async def create_public_holiday(
    payload: PublicHolidayCreate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[PublicHolidayRead]:
    """Add a holiday: one day, or one row per day up to ``to_date`` (DEC-67: Admin only)."""
    dates = SettingsService.holiday_dates(payload.holiday_date, payload.to_date)
    await _refuse_if_payroll_locked(session, payload.country, dates)
    rows = await SettingsService.create_public_holiday(
        session=session, payload=payload, user_id=current_user.id
    )
    await AuditService.log_action(
        session=session,
        action="CREATE_PUBLIC_HOLIDAY",
        entity_type="public_holiday",
        entity_id=str(rows[0].id),
        diff=_holiday_diff(rows),
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await _publish_holiday_change(session, payload.country, dates)
    await session.commit()
    return [PublicHolidayRead.model_validate(h) for h in rows]


@router.put("/public-holidays/group", response_model=list[PublicHolidayRead])
async def update_public_holiday_group(
    payload: PublicHolidayGroupUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[PublicHolidayRead]:
    """Edit one holiday (its days, name and moon-sighting flag) in one step."""
    before = await SettingsService.get_public_holidays(session, payload.ids)
    old_names = {h.name for h in before}
    rows, added, removed = await SettingsService.update_public_holiday_group(
        session=session, payload=payload, user_id=current_user.id
    )
    await _refuse_if_payroll_locked(session, before[0].country, added + removed)
    await AuditService.log_action(
        session=session,
        action="UPDATE_PUBLIC_HOLIDAY",
        entity_type="public_holiday",
        entity_id=str(rows[0].id),
        diff={
            **_holiday_diff(rows),
            "added": [str(d) for d in added],
            "removed": [str(d) for d in removed],
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    # The day plan carries the holiday's name (contract 1.3.0): a rename re-sends every date.
    renamed = old_names != {h.name for h in rows}
    changed = added + removed + ([h.holiday_date for h in rows] if renamed else [])
    await _publish_holiday_change(session, rows[0].country, changed)
    await session.commit()
    return [PublicHolidayRead.model_validate(h) for h in rows]


@router.delete("/public-holidays", status_code=status.HTTP_204_NO_CONTENT)
async def delete_public_holiday_group(
    ids: list[UUID] = Query(..., description="The holiday rows to remove (one holiday's days)"),
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Remove one holiday shown as a range (all its days) in one step."""
    rows = await SettingsService.get_public_holidays(session, ids)
    for country in {h.country for h in rows}:
        await _refuse_if_payroll_locked(
            session, country, [h.holiday_date for h in rows if h.country == country]
        )
    diff = _holiday_diff(rows)
    for h in rows:
        await session.delete(h)
    await AuditService.log_action(
        session=session,
        action="DELETE_PUBLIC_HOLIDAY",
        entity_type="public_holiday",
        entity_id=str(rows[0].id),
        diff=diff,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    for country in {h.country for h in rows}:
        await _publish_holiday_change(
            session, country, [h.holiday_date for h in rows if h.country == country]
        )
    await session.commit()


@router.delete("/public-holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_public_holiday(
    holiday_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    (holiday,) = await SettingsService.get_public_holidays(session, [holiday_id])
    await _refuse_if_payroll_locked(session, holiday.country, [holiday.holiday_date])
    diff = _holiday_diff([holiday])
    await SettingsService.delete_public_holiday(session=session, holiday_id=holiday_id)
    await AuditService.log_action(
        session=session,
        action="DELETE_PUBLIC_HOLIDAY",
        entity_type="public_holiday",
        entity_id=str(holiday_id),
        diff=diff,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await _publish_holiday_change(session, holiday.country, [holiday.holiday_date])
    await session.commit()


# --- Consent Policies ---


@router.get("/consent-policies", response_model=list[ConsentPolicyRead])
async def list_consent_policies(
    language: str | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[ConsentPolicyRead]:
    policies = await SettingsService.list_consent_policies(session=session, language=language)
    return [ConsentPolicyRead.model_validate(p) for p in policies]


@router.post(
    "/consent-policies", response_model=ConsentPolicyRead, status_code=status.HTTP_201_CREATED
)
async def create_consent_policy(
    payload: ConsentPolicyCreate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> ConsentPolicyRead:
    policy = await SettingsService.create_consent_policy(
        session=session, payload=payload, user_id=current_user.id
    )
    await AuditService.log_action(
        session=session,
        action="PUBLISH_CONSENT_POLICY",
        entity_type="consent_policy",
        entity_id=str(policy.id),
        diff={
            "version": policy.version,
            "language": policy.language,
            "title": policy.title,
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    # MOB-3: phones learn the new version through SETTINGS and ask for acceptance.
    await event_bus.publish(
        ConsentPolicyPublished(version=policy.version, language=policy.language), session
    )
    await session.commit()
    return ConsentPolicyRead.model_validate(policy)


class ResetDatabaseRequest(BaseModel):
    confirmation_text: str
    admin_password: str


class ResetDatabaseStatus(BaseModel):
    allowed: bool
    environment: str


@router.get("/settings/reset-database", response_model=ResetDatabaseStatus)
async def reset_database_status(
    current_user: User = Depends(require_role("ADMIN")),
) -> ResetDatabaseStatus:
    """Whether Clear Database is offered here: never in production (owner, 9 Dec 2026, O8)."""
    env = get_settings().APP_ENV
    return ResetDatabaseStatus(allowed=env != "production", environment=env)


@router.post("/settings/reset-database", response_model=dict[str, str])
async def reset_database(
    payload: ResetDatabaseRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> dict[str, str]:
    """Reset database to clean bootstrap state. Retains only ADMIN001 and company settings.

    Refused in production (owner, 9 Dec 2026, O8; audit 2026-12-09 M3): 403 ``RESET_DISABLED``.
    Local and staging keep it. Production data comes back only from a backup (runbook 11)."""
    if get_settings().APP_ENV == "production":
        raise AppError(
            code="RESET_DISABLED",
            message=(
                "Clear Database is disabled in production. To start over, restore a backup "
                "(runbook 11)."
            ),
            status_code=403,
        )
    if payload.confirmation_text.strip() != "RESET":
        raise AppError(
            code="VALIDATION_ERROR",
            message="Confirmation text must be exactly 'RESET'.",
            status_code=400,
        )

    if not payload.admin_password or not verify_password(
        payload.admin_password, current_user.credential_hash
    ):
        raise AppError(
            code="INVALID_PASSWORD",
            message="Incorrect admin password. Database reset aborted.",
            status_code=403,
        )

    # ADMIN001 comes back with the password of the Admin who reset (just verified above), so
    # no known password is ever left on the only Admin.
    await reset_to_bootstrap_state(session, admin_credential_hash=current_user.credential_hash)

    await session.commit()
    await load_countries(session)
    return {
        "status": "success",
        "message": (
            "Database reset to clean bootstrap state. Only ADMIN001 is retained; "
            "default company settings re-seeded."
        ),
    }


async def reset_to_bootstrap_state(
    session: AsyncSession, admin_credential_hash: str | None = None
) -> None:
    """Clear every master and transactional table and re-create the bootstrap state: ADMIN001
    (a standalone Admin user, no employee row), the default company settings and managed lists.

    Used by ``POST /settings/reset-database`` (after its RESET and password checks) and by
    ``tools/reset_database.py``. The caller commits.
    """
    # 1. Bypass the append-only guards (mobile_event_logs, and audit_logs since migration 0040)
    # for this transaction, then unlink the audit entries from the users about to be deleted.
    # The entries themselves are kept.
    await session.execute(text("SET LOCAL fwt.bypass_immutability = 'on';"))
    await session.execute(text("UPDATE audit_logs SET actor_user_id = NULL;"))

    # 2. Clear transactional and master tables in strict foreign-key dependency order
    tables = [
        "job_cost_allocations",
        "payroll_records",
        "payroll_runs",
        "salary_revision_lines",
        "salary_revisions",
        "pending_visits",
        "attendance_manual_times",
        "attendance_approvals",
        "attendance_comments",
        "attendance_calculations",
        "attendance_records",
        "tracking_gaps",
        "site_visits",
        "employee_last_position",
        "mobile_event_logs",
        "consent_records",
        "sync_changes",
        "alerts",
        "reassignment_requests",
        "leave_requests",
        "scheduled_work",
        "standing_assignments",
        "import_rows",
        "import_batches",
        "time_rule_worksites",  # before worksites (FK restrict)
        "worksite_supervisors",
        "job_occurrences",
        "job_items",
        "worksites",
        "employee_salary",
        "employee_grade_history",
        "pending_profile_changes",
        "employee_attribute_history",
        "employee_documents",
        "employee_reporting_lines",
        "registered_devices",
        "user_sessions",
        "consent_policies",
        "time_rules",
        "company_setting_values",
        "public_holidays",
        "users",
        "employees",
        "accommodations",
        "groups",
        "zones",
        "lookup_values",
    ]
    for table in tables:
        await session.execute(text(f"DELETE FROM {table};"))

    now = datetime.now(UTC)
    # ``tools/reset_database.py`` (local and demo only, refused in production) has no signed-in
    # Admin: ADMIN001 gets the development password there.
    cred_hash = admin_credential_hash or hash_password("ChangeMe123!")
    await session.execute(
        text(
            """
            INSERT INTO users (
                id, employee_id, username, credential_hash, role,
                must_change_password, password_changed_at, is_active, version, created_at, updated_at
            ) VALUES (
                gen_random_uuid(), NULL, 'ADMIN001', :cred_hash, 'ADMIN',
                false, :now, true, 1, :now, :now
            )
        """
        ),
        {"cred_hash": cred_hash, "now": now},
    )

    # Countries back to the seed (Settings › Countries, DEC-96): the default settings below
    # exist only for the seed countries. The caller reloads the list after committing.
    await reseed_countries(session)
    # Re-seed the default company settings (migration 0003 values) so payroll works
    # straight after a reset; money settings have no hard-coded fallbacks (DEC-58).
    await SettingsService.seed_default_settings(session)
    # Managed lists (DEC-60): staff types back to the seed; the grade list is empty like the
    # revisions and returns with the next salary revision.
    await LookupService.reseed(session)


# --- Settings › Countries (owner brief, release 2; DEC-96) --------------------------------------


@router.get("/countries", response_model=list[CountryRead])
async def list_countries(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[CountryRead]:
    """Every country, active or not, in display order. Any signed-in user: the web's country
    pickers, time zones, currencies and map areas read it."""
    return [CountryRead.model_validate(r) for r in await CountriesService.list_countries(session)]


async def _finish_country_change(
    session: AsyncSession, change: CountryChange, user: User
) -> CountryRead:
    if change.action:
        await AuditService.log_action(
            session=session,
            action=change.action,
            entity_type="country",
            entity_id=change.row.code,
            diff=change.diff,
            actor_user_id=user.id,
            actor_role=user.role,
        )
        await session.commit()
        await load_countries(session)
    return CountryRead.model_validate(change.row)


@router.post("/countries", response_model=CountryRead, status_code=status.HTTP_201_CREATED)
async def create_country(
    payload: CountryCreate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> CountryRead:
    """Add a country. It starts with every company setting and the company and drivers time
    rules of ``copy_settings_from``; its own currency and weekly off replace the copied ones."""
    change = await CountriesService.create_country(
        session,
        payload.model_dump(exclude={"copy_settings_from"}),
        payload.copy_settings_from,
        actor_user_id=current_user.id,
    )
    return await _finish_country_change(session, change, current_user)


@router.patch("/countries/{code}", response_model=CountryRead)
async def update_country(
    code: str,
    payload: CountryUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> CountryRead:
    """Edit or (de)activate a country. 409 ``COUNTRY_IN_USE`` when the currency code or time
    zone would change for a country in use, or when deactivating one with active employees or
    worksites (or the default country)."""
    change = await CountriesService.update_country(
        session, code, payload.model_dump(exclude_unset=True)
    )
    return await _finish_country_change(session, change, current_user)
