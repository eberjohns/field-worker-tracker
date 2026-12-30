"""Time rules (DEC-71, owner 2 Dec 2026): levels, permissions, the payroll guard, the resolver.

Here rather than in ``fw.api.settings`` because permissions need the worksite scope (DEC-57) and
the payroll lock, which live in higher modules.

- **View:** everyone, for the sites and people in their scope. Company and Drivers rules are
  visible to all; a Worksites rule when one of its sites is in scope; an Employee rule when the
  person is.
- **Create, edit, end:** Company default, Company season and Drivers rules: Admin. Worksites
  rules: Admin, Engineer, Superintendent, for worksites in their scope. Employee rules: Admin,
  Engineer, Superintendent, for employees in their scope.
- A change takes effect from a chosen date; a date inside an approved payroll period is refused.
- Every change is audited and re-sends the affected DAY_PLANs to the phones' change log.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.db import get_db
from fw.core.errors import AppError
from fw.core.events import TimeRuleChanged, event_bus
from fw.modules.audit import AuditService
from fw.modules.identity import User, get_current_user
from fw.modules.jobs import Worksite
from fw.modules.org import Employee, OrgService, ScopeService
from fw.modules.payroll.locks import approved_payroll_period
from fw.modules.scheduling import ScheduledWork
from fw.modules.scheduling.scope import AccessScope
from fw.modules.settings import (
    MatchedRuleExplanationRead,
    SettingsService,
    TimeRule,
    TimeRuleCreate,
    TimeRuleRead,
    TimeRuleResolveResponse,
    TimeRuleUpdate,
    WinningFieldSourceRead,
    resolve_worker_day,
)
from fw.rules.time_rules import WorkerContext, rule_level

router = APIRouter(tags=["settings"])

EDITORS = ("ADMIN", "ENGINEER", "SUPERINTENDENT")
_TIME_FIELDS = (
    "accommodation_start",
    "first_site_start",
    "break_minutes",
    "last_site_end",
    "accommodation_end",
    "standard_hours_change_minutes",
)


async def _check_edit(
    session: AsyncSession,
    user: User,
    scope_type: str,
    scope_employee_id: UUID | None,
    worksite_ids: list[UUID],
) -> None:
    """Refuse a create, edit or end the user may not make (403)."""
    if user.role == "ADMIN":
        return
    if user.role not in EDITORS:
        raise AppError(
            code="FORBIDDEN",
            message="Only Admin, Engineers and Superintendents change time rules.",
            status_code=403,
        )
    if scope_type in ("COMPANY", "DRIVERS"):
        raise AppError(
            code="FORBIDDEN",
            message="Only Admin changes company default, season and driver rules.",
            status_code=403,
        )
    if scope_type == "WORKSITES":
        scope = await AccessScope.resolve(session, user)
        outside = [w for w in worksite_ids if not scope.can_view_worksite(w)]
        if outside:
            raise AppError(
                code="OUT_OF_SCOPE",
                message="One or more worksites are outside your scope.",
                status_code=403,
            )
    elif scope_type == "EMPLOYEE":
        scoped = await ScopeService.get_scoped_employee_ids(session, user)
        if scoped is not None and scope_employee_id not in scoped:
            raise AppError(
                code="OUT_OF_SCOPE",
                message="The employee is outside your scope.",
                status_code=403,
            )


async def _check_payroll(
    session: AsyncSession, country: str | None, day: date | None, until: date | None = None
) -> None:
    """Refuse a change to days ``day``..``until`` (open-ended when None) that reach into an
    approved payroll period."""
    if day is None:
        return
    period = await approved_payroll_period(session, country, day, until)
    if period is not None:
        raise AppError(
            code="PAYROLL_APPROVED",
            message=(
                f"Payroll for {period[0]:%d %b %Y} to {period[1]:%d %b %Y} is approved, and this "
                f"change would alter it. Make it take effect after {period[1]:%d %b %Y} (or end "
                "the rule instead of removing it)."
            ),
            status_code=409,
        )


async def _check_sites_exist(session: AsyncSession, worksite_ids: list[UUID]) -> None:
    if not worksite_ids:
        return
    found = set(
        (await session.execute(select(Worksite.id).where(Worksite.id.in_(worksite_ids))))
        .scalars()
        .all()
    )
    if missing := [w for w in worksite_ids if w not in found]:
        raise AppError(
            code="NOT_FOUND", message=f"Worksite {missing[0]} not found.", status_code=404
        )


def _footprint(rule: TimeRule) -> TimeRuleChanged:
    """Who and when a rule can apply to, as the sync event carries it."""
    return TimeRuleChanged(
        country=rule.country,
        scope_type=rule.scope_type,
        scope_employee_id=rule.scope_employee_id,
        worksite_ids=list(rule.worksite_ids),
        start_date=rule.start_date,
        end_date=rule.end_date,
    )


async def _publish(session: AsyncSession, *events: TimeRuleChanged) -> None:
    """Re-send the working DAY_PLANs the rule can touch (shared resolver)."""
    await session.flush()
    for event in events:
        await event_bus.publish(event, session=session)


def _snapshot(rule: TimeRule) -> dict[str, Any]:
    return {
        "name": rule.name,
        "level": str(rule_level(rule.scope_type, rule.end_date) or rule.scope_type),
        "scope_employee_id": str(rule.scope_employee_id) if rule.scope_employee_id else None,
        "worksite_ids": [str(w) for w in rule.worksite_ids],
        "start_date": str(rule.start_date),
        "end_date": str(rule.end_date) if rule.end_date else None,
        **{
            f: (
                getattr(rule, f).strftime("%H:%M")
                if hasattr(getattr(rule, f), "strftime")
                else getattr(rule, f)
            )
            for f in _TIME_FIELDS
        },
    }


async def _visible(session: AsyncSession, user: User, rules: list[TimeRule]) -> list[TimeRule]:
    if user.role == "ADMIN":
        return rules
    scope = await AccessScope.resolve(session, user)
    people = await ScopeService.get_scoped_employee_ids(session, user)
    out = []
    for r in rules:
        if r.scope_type in ("COMPANY", "DRIVERS"):
            out.append(r)
        elif r.scope_type == "WORKSITES":
            if any(scope.can_view_worksite(w) for w in r.worksite_ids):
                out.append(r)
        elif r.scope_type == "EMPLOYEE" and (people is None or r.scope_employee_id in people):
            out.append(r)
    return out


async def _read(session: AsyncSession, rules: list[TimeRule]) -> list[TimeRuleRead]:
    """The rules with their employee and worksite labels (two queries for the whole list)."""
    emp_ids = {r.scope_employee_id for r in rules if r.scope_employee_id}
    site_ids = {w for r in rules for w in r.worksite_ids}
    people: dict[UUID, str] = {}
    sites: dict[UUID, str] = {}
    if emp_ids:
        rows = await session.execute(
            select(Employee.id, Employee.tally_id, Employee.name).where(Employee.id.in_(emp_ids))
        )
        people = {i: f"{t} · {n}" for i, t, n in rows.all()}
    if site_ids:
        rows = await session.execute(
            select(Worksite.id, Worksite.job_number, Worksite.job_name).where(
                Worksite.id.in_(site_ids)
            )
        )
        sites = {i: f"{j} {n}" for i, j, n in rows.all()}
    out = []
    for r in rules:
        read = TimeRuleRead.model_validate(r)
        read.employee_label = people.get(r.scope_employee_id) if r.scope_employee_id else None
        read.worksite_labels = sorted(sites[w] for w in r.worksite_ids if w in sites)
        out.append(read)
    return out


@router.get("/time-rules", response_model=list[TimeRuleRead])
async def list_time_rules(
    level: str | None = Query(
        None, description="COMPANY_DEFAULT, COMPANY_SEASON, WORKSITES, DRIVERS or EMPLOYEE"
    ),
    scope_type: str | None = Query(None, description="Older filter: COMPANY, WORKSITES, ..."),
    country: str | None = None,
    worksite_id: UUID | None = Query(None, description="Worksites rules covering this site"),
    employee_id: UUID | None = Query(None, description="Employee rules for this person"),
    current_only: bool = Query(False, description="Leave out rules that have ended"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[TimeRuleRead]:
    """Active rules the user may see (DEC-71)."""
    rules = await SettingsService.list_time_rules(
        session,
        level=level or scope_type,
        country=country,
        worksite_id=worksite_id,
        employee_id=employee_id,
        include_ended=not current_only,
    )
    return await _read(session, await _visible(session, current_user, rules))


@router.post("/time-rules", response_model=TimeRuleRead, status_code=status.HTTP_201_CREATED)
async def create_time_rule(
    payload: TimeRuleCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> TimeRuleRead:
    scope = SettingsService.scope_for_level(payload.level, payload.scope_type, payload.end_date)
    await _check_edit(session, current_user, scope, payload.scope_employee_id, payload.worksite_ids)
    await _check_sites_exist(session, payload.worksite_ids if scope == "WORKSITES" else [])
    await _check_payroll(session, payload.country, payload.start_date, payload.end_date)
    rule = await SettingsService.create_time_rule(session, payload, current_user.id)
    await _publish(session, _footprint(rule))
    await AuditService.log_action(
        session=session,
        action="CREATE_TIME_RULE",
        entity_type="time_rule",
        entity_id=str(rule.id),
        diff=_snapshot(rule),
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return (await _read(session, [rule]))[0]


def _affected_days(rule: TimeRule, payload: TimeRuleUpdate) -> tuple[date | None, date | None]:
    """The days an edit changes, first and last (last None: open-ended; first None: nothing
    the plans depend on, e.g. only the name or notes)."""
    sent = payload.model_fields_set - {"version", "effective_from", "name", "notes"}
    if not sent:
        return None, None
    if payload.effective_from is not None and payload.effective_from > rule.start_date:
        return payload.effective_from, rule.end_date
    new_end = payload.end_date if "end_date" in sent else rule.end_date
    if sent == {"end_date"}:
        # Only the end moves: the days between the old and the new end.
        if rule.end_date is None or new_end is None:
            ends = [d for d in (rule.end_date, new_end) if d is not None]
            return (min(ends) + timedelta(days=1) if ends else None), None
        lo, hi = sorted((rule.end_date, new_end))
        return lo + timedelta(days=1), hi
    starts = [rule.start_date] + ([payload.start_date] if payload.start_date else [])
    ends = [rule.end_date, new_end]
    return min(starts), (None if None in ends else max(d for d in ends if d is not None))


@router.patch("/time-rules/{rule_id}", response_model=list[TimeRuleRead])
async def update_time_rule(
    rule_id: UUID,
    payload: TimeRuleUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[TimeRuleRead]:
    """Edit a rule; returns the edited rule and, when ``effective_from`` split it, the new
    version that carries the edit from that day."""
    rule = await SettingsService.get_time_rule(session, rule_id)
    if not rule.is_active or rule.scope_type == "TEAM":
        raise AppError(code="NOT_FOUND", message="Time rule not found.", status_code=404)
    await _check_edit(
        session, current_user, rule.scope_type, rule.scope_employee_id, rule.worksite_ids
    )
    new_sites = payload.worksite_ids if "worksite_ids" in payload.model_fields_set else None
    new_person = (
        payload.scope_employee_id if "scope_employee_id" in payload.model_fields_set else None
    )
    if new_sites is not None or new_person is not None:
        await _check_edit(
            session,
            current_user,
            rule.scope_type,
            new_person or rule.scope_employee_id,
            new_sites or [],
        )
        await _check_sites_exist(session, new_sites or [])
    if "is_active" in payload.model_fields_set and payload.is_active is False:
        await _check_payroll(session, rule.country, rule.start_date, rule.end_date)
    else:
        await _check_payroll(session, rule.country, *_affected_days(rule, payload))
    before = _footprint(rule)
    old = _snapshot(rule)
    rule, new_version = await SettingsService.update_time_rule(
        session, rule, payload, current_user.id
    )
    events = [before, _footprint(rule)]
    if new_version is not None:
        events.append(_footprint(new_version))
    await _publish(session, *events)
    await AuditService.log_action(
        session=session,
        action="UPDATE_TIME_RULE",
        entity_type="time_rule",
        entity_id=str(rule.id),
        diff={
            "before": old,
            "after": _snapshot(rule),
            "sent": payload.model_dump(mode="json", exclude_unset=True),
            "new_version_id": str(new_version.id) if new_version else None,
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    if new_version is not None:
        await AuditService.log_action(
            session=session,
            action="CREATE_TIME_RULE",
            entity_type="time_rule",
            entity_id=str(new_version.id),
            diff={**_snapshot(new_version), "version_of": str(rule.id)},
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    await session.commit()
    return await _read(session, [rule] + ([new_version] if new_version is not None else []))


@router.delete("/time-rules/{rule_id}", response_model=TimeRuleRead)
async def delete_time_rule(
    rule_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> TimeRuleRead:
    """Deactivate a rule (its whole range). A rule reaching into an approved payroll period
    can't be deactivated; end it instead (an end date)."""
    rule = await SettingsService.get_time_rule(session, rule_id)
    await _check_edit(
        session, current_user, rule.scope_type, rule.scope_employee_id, rule.worksite_ids
    )
    await _check_payroll(session, rule.country, rule.start_date, rule.end_date)
    before = _footprint(rule)
    rule = await SettingsService.deactivate_time_rule(session, rule)
    await _publish(session, before)
    await AuditService.log_action(
        session=session,
        action="DEACTIVATE_TIME_RULE",
        entity_type="time_rule",
        entity_id=str(rule.id),
        diff={"is_active": False, "rule": _snapshot(rule)},
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return TimeRuleRead.model_validate(rule)


@router.get("/time-rules/resolve", response_model=TimeRuleResolveResponse)
async def resolve_time_rules(
    employee_id: UUID = Query(...),
    date_val: date = Query(default_factory=lambda: datetime.now(UTC).date(), alias="date"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> TimeRuleResolveResponse:
    """The worker's planned day as attendance and the phone compute it (shared resolver), with
    the day's scheduled sites, the crew break, and which rule supplied each time."""
    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    employee = await OrgService.get_employee(
        session=session, employee_id=employee_id, scoped_ids=scoped_ids
    )
    site_ids = list(
        (
            await session.execute(
                select(ScheduledWork.worksite_id)
                .where(
                    ScheduledWork.employee_id == employee.id,
                    ScheduledWork.work_date == date_val,
                    ScheduledWork.status == "ACTIVE",
                )
                .order_by(ScheduledWork.sequence, ScheduledWork.id)
            )
        )
        .scalars()
        .all()
    )
    brk = (
        await session.execute(
            text(
                "SELECT break_minutes FROM employee_salary WHERE employee_id = :e "
                "AND effective_from <= :d ORDER BY effective_from DESC LIMIT 1"
            ),
            {"e": employee.id, "d": date_val},
        )
    ).scalar_one_or_none()
    resolved = await resolve_worker_day(
        session,
        WorkerContext(
            employee_id=employee.id,
            country=employee.country,
            is_driver=bool(employee.is_driver),
            has_accommodation=employee.accommodation_id is not None,
        ),
        date_val,
        site_ids,
        brk,
    )
    return TimeRuleResolveResponse(
        employee_id=employee.id,
        date=date_val,
        site_ids=resolved.site_ids,
        accommodation_start=resolved.accommodation_start,
        first_site_start=resolved.first_site_start,
        break_minutes=resolved.break_minutes,
        break_source=resolved.break_source,
        last_site_end=resolved.last_site_end,
        accommodation_end=resolved.accommodation_end,
        planned_total_minutes=resolved.planned_total_minutes,
        planned_worked_minutes=resolved.planned_worked_minutes,
        standard_hours_change_minutes=resolved.standard_hours_change_minutes,
        has_accommodation=resolved.has_accommodation,
        winning_rule_id=resolved.winning_rule_id,
        winning_rule_name=resolved.winning_rule_name,
        winning_sources={
            k: WinningFieldSourceRead(
                rule_id=v.rule_id,
                rule_name=v.rule_name,
                scope_type=v.scope_type,
                field_name=v.field_name,
                value=v.value,
                level=v.level,
                worksite_id=v.worksite_id,
            )
            for k, v in resolved.winning_sources.items()
        },
        matched_rules=[
            MatchedRuleExplanationRead(
                rule_id=m.rule_id,
                rule_name=m.rule_name,
                scope_type=m.scope_type,
                level=m.level,
                is_match=m.is_match,
                status=m.status,
                reasons=m.reasons,
            )
            for m in resolved.matched_rules
        ],
    )
