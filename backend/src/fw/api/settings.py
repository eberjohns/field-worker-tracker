from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.config import get_settings
from fw.core.db import get_db
from fw.core.errors import AppError
from fw.core.events import HolidayChanged, TimeRuleChanged, event_bus
from fw.modules.audit import AuditService
from fw.modules.identity import (
    User,
    get_current_user,
    hash_password,
    require_role,
    verify_password,
)
from fw.modules.lookups import LookupService
from fw.modules.org import OrgService, ScopeService
from fw.modules.payroll.locks import locked_attendance_dates
from fw.modules.settings import (
    CompanySettingRead,
    CompanySettingUpdate,
    ConsentPolicyCreate,
    ConsentPolicyRead,
    MapUsageIncrement,
    MapUsageService,
    MapUsageSummary,
    MatchedRuleExplanationRead,
    PublicHolidayCreate,
    PublicHolidayGroupUpdate,
    PublicHolidayRead,
    SettingsService,
    TimeRule,
    TimeRuleCreate,
    TimeRuleRead,
    TimeRuleResolveResponse,
    TimeRuleUpdate,
    WinningFieldSourceRead,
    load_default_times,
)
from fw.rules.lookups import STAFF_GRADE_DESCRIPTION
from fw.rules.time_rules import WorkerContext, fill_default_times

router = APIRouter(tags=["settings"])


# --- Google Maps usage (Batch 8, ADR-033) ---


@router.post("/map-usage", status_code=status.HTTP_204_NO_CONTENT)
async def record_map_usage(
    payload: MapUsageIncrement,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> None:
    """The browser reports a Google map it created or a place search it sent."""
    await MapUsageService.record(session, get_settings().APP_ENV, payload.kind, payload.count)


@router.get("/map-usage", response_model=MapUsageSummary)
async def get_map_usage(
    months: int = Query(6, ge=1, le=24),
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db),
) -> MapUsageSummary:
    """Map loads and place searches per month for this environment, with the soft limits."""
    return await MapUsageService.summary(session, get_settings().APP_ENV, months)


# --- Company Settings ---


@router.get("/settings", response_model=list[CompanySettingRead])
async def list_resolved_settings(
    country: str | None = None,
    as_of: date | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[CompanySettingRead]:
    settings = await SettingsService.list_settings_resolved(
        session=session, country=country, as_of=as_of
    )
    return [CompanySettingRead.model_validate(s) for s in settings]


@router.get("/settings/staff-grades", response_model=list[str])
async def list_staff_grades(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[str]:
    """Staff types for the budget-only checklist: the managed list (DEC-60).

    Deprecated: use ``GET /lookups/staff_grade_description``.
    """
    from fw.api.lookups import lookup_options

    return await lookup_options(session, STAFF_GRADE_DESCRIPTION)


@router.put("/settings/{key}", response_model=CompanySettingRead)
async def update_setting(
    key: str,
    payload: CompanySettingUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db),
) -> CompanySettingRead:
    row = await SettingsService.set_setting(
        session=session,
        key=key,
        value=payload.value,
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
        diff={
            "key": key,
            "country": payload.country,
            "value": payload.value,
            "effective_from": str(row.effective_from),
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return CompanySettingRead.model_validate(row)


@router.get("/settings/{key}/history", response_model=list[CompanySettingRead])
async def get_setting_history(
    key: str,
    country: str | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[CompanySettingRead]:
    rows = await SettingsService.get_setting_history(session=session, key=key, country=country)
    return [CompanySettingRead.model_validate(r) for r in rows]


# --- Time Rules ---


@router.get("/time-rules", response_model=list[TimeRuleRead])
async def list_time_rules(
    scope_type: str | None = None,
    country: str | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[TimeRuleRead]:
    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    rules = await SettingsService.list_time_rules(
        session=session,
        scope_type=scope_type,
        country=country,
        scoped_employee_ids=scoped_ids,
    )
    return [TimeRuleRead.model_validate(r) for r in rules]


@router.post("/time-rules", response_model=TimeRuleRead, status_code=status.HTTP_201_CREATED)
async def create_time_rule(
    payload: TimeRuleCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TimeRuleRead:
    if current_user.role not in ("ADMIN", "ENGINEER"):
        raise AppError(
            code="FORBIDDEN",
            message="Only Admin or Engineers can create time rules.",
            status_code=403,
        )

    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    rule = await SettingsService.create_time_rule(
        session=session,
        payload=payload,
        user_id=current_user.id,
        user_role=current_user.role,
        scoped_employee_ids=scoped_ids,
    )
    await _publish_time_rule_change(session, _rule_footprint(rule))
    await AuditService.log_action(
        session=session,
        action="CREATE_TIME_RULE",
        entity_type="time_rule",
        entity_id=str(rule.id),
        diff={
            "name": rule.name,
            "scope_type": rule.scope_type,
            "scope_employee_id": str(rule.scope_employee_id) if rule.scope_employee_id else None,
            "start_date": str(rule.start_date),
            "applies_to": rule.applies_to,
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return TimeRuleRead.model_validate(rule)


@router.patch("/time-rules/{rule_id}", response_model=TimeRuleRead)
async def update_time_rule(
    rule_id: UUID,
    payload: TimeRuleUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TimeRuleRead:
    if current_user.role not in ("ADMIN", "ENGINEER"):
        raise AppError(
            code="FORBIDDEN",
            message="Only Admin or Engineers can edit time rules.",
            status_code=403,
        )

    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    existing = await SettingsService.get_time_rule(session, rule_id)
    before = _rule_footprint(existing) if existing.is_active else None
    rule = await SettingsService.update_time_rule(
        session=session,
        rule_id=rule_id,
        payload=payload,
        user_role=current_user.role,
        scoped_employee_ids=scoped_ids,
    )
    if before is not None:
        await _publish_time_rule_change(session, before)
    if rule.is_active:
        await _publish_time_rule_change(session, _rule_footprint(rule))
    await AuditService.log_action(
        session=session,
        action="UPDATE_TIME_RULE",
        entity_type="time_rule",
        entity_id=str(rule.id),
        diff=payload.model_dump(mode="json", exclude_unset=True),
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return TimeRuleRead.model_validate(rule)


@router.delete("/time-rules/{rule_id}", response_model=TimeRuleRead)
async def delete_time_rule(
    rule_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TimeRuleRead:
    if current_user.role not in ("ADMIN", "ENGINEER"):
        raise AppError(
            code="FORBIDDEN",
            message="Only Admin or Engineers can delete time rules.",
            status_code=403,
        )

    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    existing = await SettingsService.get_time_rule(session, rule_id)
    before = _rule_footprint(existing) if existing.is_active else None
    rule = await SettingsService.delete_time_rule(
        session=session,
        rule_id=rule_id,
        user_role=current_user.role,
        scoped_employee_ids=scoped_ids,
    )
    if before is not None:
        await _publish_time_rule_change(session, before)
    await AuditService.log_action(
        session=session,
        action="DEACTIVATE_TIME_RULE",
        entity_type="time_rule",
        entity_id=str(rule.id),
        diff={"is_active": False},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return TimeRuleRead.model_validate(rule)


@router.get("/time-rules/resolve", response_model=TimeRuleResolveResponse)
async def resolve_time_rules(
    employee_id: UUID = Query(...),
    date_val: date = Query(default_factory=lambda: datetime.now(UTC).date(), alias="date"),
    is_outdoor: bool | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> TimeRuleResolveResponse:
    """Resolve 5-point planned schedule and explain which rule won."""
    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    employee = await OrgService.get_employee(
        session=session, employee_id=employee_id, scoped_ids=scoped_ids
    )
    reporting_lines = await OrgService.list_reporting_lines(
        session=session, employee_id=employee_id
    )

    worker_ctx = WorkerContext(
        employee_id=employee.id,
        country=employee.country,
        is_driver=employee.is_driver,
        has_accommodation=employee.accommodation_id is not None,
        manager_links=[(rl.manager_id, rl.relationship) for rl in reporting_lines],
    )

    resolved = await SettingsService.resolve_worker_schedule(
        session=session,
        worker=worker_ctx,
        target_date=date_val,
        is_outdoor=is_outdoor,
    )
    # The same fill as attendance and the phone's day plan: points no rule sets come from the
    # company default settings, and say so.
    fill_default_times(resolved, await load_default_times(session, employee.country))

    winning_sources_read = {
        k: WinningFieldSourceRead(
            rule_id=v.rule_id,
            rule_name=v.rule_name,
            scope_type=v.scope_type,
            field_name=v.field_name,
            value=v.value,
        )
        for k, v in resolved.winning_sources.items()
    }

    matched_rules_read = [
        MatchedRuleExplanationRead(
            rule_id=m.rule_id,
            rule_name=m.rule_name,
            scope_type=m.scope_type,
            applies_to=m.applies_to,
            priority_score=m.priority_score,
            is_match=m.is_match,
            status=m.status,
            reasons=m.reasons,
        )
        for m in resolved.matched_rules
    ]

    return TimeRuleResolveResponse(
        employee_id=employee.id,
        date=date_val,
        is_outdoor=is_outdoor,
        accommodation_start=resolved.accommodation_start,
        first_site_start=resolved.first_site_start,
        break_minutes=resolved.break_minutes,
        last_site_end=resolved.last_site_end,
        accommodation_end=resolved.accommodation_end,
        planned_total_minutes=resolved.planned_total_minutes,
        planned_worked_minutes=resolved.planned_worked_minutes,
        standard_hours_change_minutes=resolved.standard_hours_change_minutes,
        has_accommodation=resolved.has_accommodation,
        winning_rule_id=resolved.winning_rule_id,
        winning_rule_name=resolved.winning_rule_name,
        winning_sources=winning_sources_read,
        matched_rules=matched_rules_read,
    )


# --- Public Holidays ---


@router.get("/public-holidays", response_model=list[PublicHolidayRead])
async def list_public_holidays(
    country: str | None = None,
    year: int | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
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


def _rule_footprint(rule: TimeRule) -> TimeRuleChanged:
    """Who and when a time rule can apply to, as the sync event carries it."""
    return TimeRuleChanged(
        country=rule.country,
        scope_type=rule.scope_type,
        scope_employee_id=rule.scope_employee_id,
        start_date=rule.start_date,
        end_date=rule.end_date,
    )


async def _publish_time_rule_change(session: AsyncSession, event: TimeRuleChanged) -> None:
    """Tell the phones: re-send the working DAY_PLANs the rule can touch (shared resolver)."""
    await session.flush()
    await event_bus.publish(event, session=session)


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
    session: AsyncSession = Depends(get_db),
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
    session: AsyncSession = Depends(get_db),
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
    session: AsyncSession = Depends(get_db),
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
    session: AsyncSession = Depends(get_db),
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
    session: AsyncSession = Depends(get_db),
) -> list[ConsentPolicyRead]:
    policies = await SettingsService.list_consent_policies(session=session, language=language)
    return [ConsentPolicyRead.model_validate(p) for p in policies]


@router.post(
    "/consent-policies", response_model=ConsentPolicyRead, status_code=status.HTTP_201_CREATED
)
async def create_consent_policy(
    payload: ConsentPolicyCreate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db),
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
    await session.commit()
    return ConsentPolicyRead.model_validate(policy)


class ResetDatabaseRequest(BaseModel):
    confirmation_text: str
    admin_password: str


@router.post("/settings/reset-database", response_model=dict[str, str])
async def reset_database(
    payload: ResetDatabaseRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Reset database to clean bootstrap state. Retains only ADMIN001 and company settings."""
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

    await reset_to_bootstrap_state(session)

    await session.commit()
    return {
        "status": "success",
        "message": (
            "Database reset to clean bootstrap state. Only ADMIN001 is retained; "
            "default company settings re-seeded."
        ),
    }


async def reset_to_bootstrap_state(session: AsyncSession) -> None:
    """Clear every master and transactional table and re-create the bootstrap state: ADMIN001
    (a standalone Admin user, no employee row), the default company settings and managed lists.

    Used by ``POST /settings/reset-database`` (after its RESET and password checks) and by
    ``tools/reset_database.py``. The caller commits.
    """
    # 1. Nullify user reference in audit logs and bypass event immutability for bootstrap reset
    await session.execute(text("UPDATE audit_logs SET actor_user_id = NULL;"))
    await session.execute(text("SET LOCAL fwt.bypass_immutability = 'on';"))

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
    default_pwd = "ChangeMe123!"
    cred_hash = hash_password(default_pwd)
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

    # Re-seed the default company settings (migration 0003 values) so payroll works
    # straight after a reset; money settings have no hard-coded fallbacks (DEC-58).
    await SettingsService.seed_default_settings(session)
    # Managed lists (DEC-60): staff types back to the seed; the grade list is empty like the
    # revisions and returns with the next salary revision.
    await LookupService.reseed(session)
    await SettingsService.set_setting(
        session,
        key="default_password",
        value=default_pwd,
        effective_from=date(2026, 1, 1),
    )
