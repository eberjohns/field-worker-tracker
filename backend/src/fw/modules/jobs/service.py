"""Business logic and database service for Worksites, Job Items, and Occurrences."""

import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from geoalchemy2.functions import (
    ST_X,
    ST_Y,
    ST_Area,
    ST_GeomFromGeoJSON,
    ST_IsValid,
    ST_PointOnSurface,
    ST_SetSRID,
)
from sqlalchemy import distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, lazyload, selectinload

from fw.core.clock import site_today
from fw.core.errors import AppError
from fw.core.events import AccommodationBoundaryChanged, WorksiteBoundaryChanged, event_bus
from fw.modules.audit import AuditService
from fw.modules.jobs.models import JobItem, JobOccurrence, Worksite, WorksiteSupervisor
from fw.modules.jobs.schemas import (
    BoundaryExportItem,
    BoundaryImportError,
    BoundaryImportItem,
    BoundaryImportResponse,
    BoundaryQueueItemResponse,
    BoundaryQueueResponse,
    JobItemChecks,
    JobItemChecksRequest,
    JobItemCreate,
    JobItemDestination,
    JobItemResponse,
    JobItemUpdate,
    JobItemValidationResponse,
    JobNumberCheck,
    JobOccurrenceResponse,
    JobOccurrenceUpdate,
    OccurrenceSummary,
    WorksiteCreate,
    WorksiteDetailResponse,
    WorksiteResponse,
    WorksiteSupervisorRead,
    WorksiteTimeRuleOption,
    WorksiteUpdate,
)
from fw.modules.lookups import LookupService
from fw.modules.org import Accommodation, Employee, Group, Zone
from fw.modules.settings import SettingsService, TimeRule, outside_locations_allowed
from fw.rules.geo_bounds import (
    OUTSIDE_MESSAGE,
    SWAPPED_MESSAGE,
    any_country_label,
    boundary_country_issue,
    boundary_issue_any_country,
)
from fw.rules.jobs import (
    InvalidJobNumberError,
    OccurrenceSlot,
    calculate_days_per_occurrence,
    calculate_expected_activities_per_year,
    calculate_expected_annual_hours,
    generate_occurrence_slots,
    is_job_outdoor,
    split_job_unit_days,
    validate_job_number,
)
from fw.rules.lookups import GRADE_CODE, STAFF_GRADE_DESCRIPTION

# Lookup list key -> job item field, so a wizard row error names the field (Batch 5.1 B).
_ITEM_FIELD_BY_LIST = {
    GRADE_CODE: "planned_grade_code",
    STAFF_GRADE_DESCRIPTION: "staff_grade_description",
}
_ITEM_FIELD_BY_CODE = {
    "DUPLICATE_SUB_ITEM": "sub_item_code",
    "VALUE_REQUIRED": "staff_grade_description",
    "INVALID_STAFF_GRADE_DESCRIPTION": "staff_grade_description",
    "UNKNOWN_GRADE_CODE": "planned_grade_code",
}


def _job_item_row_error(exc: AppError, index: int, sub_item_code: str) -> AppError:
    """Re-raise a job item error from the wizard so it points at its row (job_items[2].field)."""
    raw_field = exc.extra.get("field")
    field = _ITEM_FIELD_BY_LIST.get(str(raw_field)) or _ITEM_FIELD_BY_CODE.get(exc.code)
    if field is None and raw_field:
        field = str(raw_field)
    path = f"job_items[{index}].{field}" if field else f"job_items[{index}]"
    code = sub_item_code.strip() or "?"
    return AppError(
        exc.code,
        f"Job item {index + 1} ({code}): {exc.detail}",
        status_code=exc.status_code,
        extra={**exc.extra, "field": path, "row": index},
    )


logger = structlog.get_logger(__name__)


async def _required_staff_type(
    session: AsyncSession, raw: str | None, current: str | None = None
) -> str:
    """Staff type from the managed list (DEC-60); blank -> 422."""
    value = await LookupService.ensure_value(session, STAFF_GRADE_DESCRIPTION, raw, current=current)
    if not value:
        raise AppError("VALUE_REQUIRED", "Choose a Staff Grade Description.", status_code=422)
    return value


class JobsService:
    @staticmethod
    async def list_worksites(
        session: AsyncSession,
        scoped_ids: set[UUID] | None = None,
        q: str | None = None,
        group_id: UUID | None = None,
        zone_id: UUID | None = None,
        country: str | None = None,
        has_boundary: bool | None = None,
        is_active: bool | None = None,
        limit: int = 100,
        offset: int = 0,
        unassigned_only: bool = False,
    ) -> list[WorksiteResponse]:
        """List worksites matching search and filter criteria.

        ``scoped_ids`` comes from the caller's access scope (DEC-57); None = unrestricted.
        ``unassigned_only`` keeps worksites with no active supervisor assignment.
        """
        query = (
            select(
                Worksite,
                Group.name.label("group_name"),
                Zone.name.label("zone_name"),
            )
            .join(Group, Worksite.group_id == Group.id)
            .join(Zone, Worksite.zone_id == Zone.id)
            # The list shows neither job items nor supervisors (Batch 9 step 2).
            .options(lazyload(Worksite.items), lazyload(Worksite.supervisors))
        )

        if scoped_ids is not None:
            query = query.where(Worksite.id.in_(scoped_ids))
        if unassigned_only:
            query = query.where(~JobsService._has_active_supervisor())
        if is_active is not None:
            query = query.where(Worksite.is_active == is_active)
        if group_id:
            query = query.where(Worksite.group_id == group_id)
        if zone_id:
            query = query.where(Worksite.zone_id == zone_id)
        if country:
            query = query.where(Worksite.country == country.upper())
        if has_boundary is True:
            query = query.where(Worksite.boundary.is_not(None))
        elif has_boundary is False:
            query = query.where(Worksite.boundary.is_(None))

        if q:
            term = f"%{q.strip()}%"
            query = query.where(
                or_(
                    Worksite.job_number.ilike(term),
                    Worksite.job_name.ilike(term),
                )
            )

        query = query.order_by(Worksite.job_number).offset(offset).limit(limit)
        result = await session.execute(query)
        rows = result.all()

        responses: list[WorksiteResponse] = []
        for ws, g_name, z_name in rows:
            responses.append(
                WorksiteResponse(
                    id=ws.id,
                    job_number=ws.job_number,
                    job_name=ws.job_name,
                    renewal_reference=ws.renewal_reference,
                    group_id=ws.group_id,
                    group_name=g_name,
                    zone_id=ws.zone_id,
                    zone_name=z_name,
                    customer_type=ws.customer_type,
                    is_outdoor=ws.is_outdoor,
                    country=ws.country,
                    contract_group_ref=ws.contract_group_ref,
                    start_date=ws.start_date,
                    end_date=ws.end_date,
                    has_boundary=ws.boundary is not None,
                    rep_latitude=ws.rep_latitude,
                    rep_longitude=ws.rep_longitude,
                    budget_amount=ws.budget_amount,
                    is_active=ws.is_active,
                    version=ws.version,
                    created_at=ws.created_at,
                    updated_at=ws.updated_at,
                )
            )
        return responses

    @staticmethod
    async def get_worksite(
        session: AsyncSession,
        worksite_id: UUID,
    ) -> WorksiteDetailResponse:
        """Fetch worksite detail with items, group/zone names, and GeoJSON boundary."""
        query = (
            select(
                Worksite,
                Group.name.label("group_name"),
                Zone.name.label("zone_name"),
                func.ST_AsGeoJSON(Worksite.boundary).label("geojson_str"),
            )
            .join(Group, Worksite.group_id == Group.id)
            .join(Zone, Worksite.zone_id == Zone.id)
            .where(Worksite.id == worksite_id)
            .options(selectinload(Worksite.items))
        )
        result = await session.execute(query)
        row = result.first()
        if not row:
            raise AppError("WORKSITE_NOT_FOUND", "Worksite not found", status_code=404)

        ws, g_name, z_name, geojson_str = row
        boundary_dict = json.loads(geojson_str) if geojson_str else None

        item_responses: list[JobItemResponse] = []
        for item in ws.items:
            exp_activities = calculate_expected_activities_per_year(
                item.frequency_unit, item.occurrences_per_period, item.period_interval
            )
            exp_hours = calculate_expected_annual_hours(
                exp_activities, item.required_staff_count, item.hours_per_occurrence_per_staff
            )
            days_count = calculate_days_per_occurrence(item.hours_per_occurrence_per_staff)
            day_splits = split_job_unit_days(item.hours_per_occurrence_per_staff)

            item_responses.append(
                JobItemResponse(
                    id=item.id,
                    worksite_id=item.worksite_id,
                    sub_item_code=item.sub_item_code,
                    staff_grade_description=item.staff_grade_description,
                    planned_grade_code=item.planned_grade_code,
                    frequency_unit=item.frequency_unit,
                    occurrences_per_period=item.occurrences_per_period,
                    period_interval=item.period_interval,
                    weekday_pattern=item.weekday_pattern,
                    required_staff_count=item.required_staff_count,
                    hours_per_occurrence_per_staff=item.hours_per_occurrence_per_staff,
                    declared_activities_per_year=item.declared_activities_per_year,
                    declared_total_hours_per_year=item.declared_total_hours_per_year,
                    start_date=item.start_date,
                    end_date=item.end_date,
                    deployment_type=item.deployment_type,
                    break_override_minutes=item.break_override_minutes,
                    is_active=item.is_active,
                    version=item.version,
                    expected_activities_per_year=exp_activities,
                    expected_annual_hours=exp_hours,
                    days_per_occurrence=days_count,
                    job_unit_day_split=day_splits,
                    created_at=item.created_at,
                )
            )

        # Load active assigned supervisors
        sup_query = (
            select(
                WorksiteSupervisor,
                Employee.name.label("emp_name"),
                Employee.tally_id.label("emp_tally"),
            )
            .join(Employee, WorksiteSupervisor.supervisor_id == Employee.id)
            .where(
                WorksiteSupervisor.worksite_id == worksite_id,
                WorksiteSupervisor.is_active == True,  # noqa: E712
            )
            .order_by(Employee.name.asc())
        )
        sup_result = await session.execute(sup_query)
        supervisors = [
            WorksiteSupervisorRead(
                id=s.id,
                worksite_id=s.worksite_id,
                supervisor_id=s.supervisor_id,
                supervisor_name=name,
                supervisor_tally_id=tally,
                is_active=s.is_active,
                created_at=s.created_at,
            )
            for s, name, tally in sup_result.all()
        ]

        return WorksiteDetailResponse(
            id=ws.id,
            job_number=ws.job_number,
            job_name=ws.job_name,
            renewal_reference=ws.renewal_reference,
            group_id=ws.group_id,
            group_name=g_name,
            zone_id=ws.zone_id,
            zone_name=z_name,
            customer_type=ws.customer_type,
            is_outdoor=ws.is_outdoor,
            country=ws.country,
            contract_group_ref=ws.contract_group_ref,
            start_date=ws.start_date,
            end_date=ws.end_date,
            has_boundary=ws.boundary is not None,
            rep_latitude=ws.rep_latitude,
            rep_longitude=ws.rep_longitude,
            budget_amount=ws.budget_amount,
            is_active=ws.is_active,
            version=ws.version,
            created_at=ws.created_at,
            updated_at=ws.updated_at,
            boundary_geojson=boundary_dict,
            items=item_responses,
            job_items=item_responses,
            supervisors=supervisors,
        )

    @staticmethod
    def _has_active_supervisor() -> Any:
        """EXISTS clause: the worksite has at least one active supervisor assignment."""
        return (
            select(WorksiteSupervisor.id)
            .where(
                WorksiteSupervisor.worksite_id == Worksite.id,
                WorksiteSupervisor.is_active == True,  # noqa: E712
            )
            .exists()
        )

    @staticmethod
    async def count_unassigned_worksites(session: AsyncSession) -> int:
        """Active worksites with no active supervisor (DEC-57 Admin warning)."""
        stmt = select(func.count(Worksite.id)).where(
            Worksite.is_active == True,  # noqa: E712
            ~JobsService._has_active_supervisor(),
        )
        return int(await session.scalar(stmt) or 0)

    @staticmethod
    async def list_destinations(session: AsyncSession) -> list[JobItemDestination]:
        """All active job items on active worksites, for reassignment request destinations.

        Requests may move a crew to another supervisor's site, so this list is not scoped.
        It carries names and codes only: no budget or cost figures.
        """
        stmt = (
            select(JobItem, Worksite)
            .join(Worksite, JobItem.worksite_id == Worksite.id)
            .where(
                JobItem.is_active == True,  # noqa: E712
                Worksite.is_active == True,  # noqa: E712
            )
            .order_by(Worksite.job_number, JobItem.sub_item_code)
        )
        rows = (await session.execute(stmt)).all()
        return [
            JobItemDestination(
                job_item_id=item.id,
                worksite_id=ws.id,
                job_number=ws.job_number,
                job_name=ws.job_name,
                country=ws.country,
                sub_item_code=item.sub_item_code,
                staff_grade_description=item.staff_grade_description,
                deployment_type=item.deployment_type,
            )
            for item, ws in rows
        ]

    @staticmethod
    async def end_assignments_for_ineligible_supervisors(
        session: AsyncSession,
        employee_id: UUID | None = None,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
        reason: str = "Supervisor deactivated or no longer has the SUPERVISOR role",
    ) -> int:
        """Deactivate worksite assignments of supervisors who are inactive or not SUPERVISOR.

        Called when an employee's profile changes (one employee) and after an import commit
        (all employees). Rows are deactivated, never deleted (golden rule 5).
        """
        stmt = (
            select(WorksiteSupervisor)
            .join(Employee, WorksiteSupervisor.supervisor_id == Employee.id)
            .where(
                WorksiteSupervisor.is_active == True,  # noqa: E712
                or_(Employee.is_active == False, Employee.role != "SUPERVISOR"),  # noqa: E712
            )
        )
        if employee_id is not None:
            stmt = stmt.where(WorksiteSupervisor.supervisor_id == employee_id)
        rows = list((await session.execute(stmt)).scalars().all())
        for row in rows:
            row.is_active = False
            row.version += 1
            await AuditService.log_action(
                session=session,
                action="REMOVE_WORKSITE_SUPERVISOR",
                entity_type="worksite",
                entity_id=str(row.worksite_id),
                diff={"supervisor_id": str(row.supervisor_id), "automatic": True},
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                reason=reason,
            )
        if rows:
            await session.flush()
        return len(rows)

    @staticmethod
    async def list_worksite_supervisors(
        session: AsyncSession,
        worksite_id: UUID,
    ) -> list[WorksiteSupervisorRead]:
        """List active supervisors assigned to a worksite."""
        query = (
            select(
                WorksiteSupervisor,
                Employee.name.label("emp_name"),
                Employee.tally_id.label("emp_tally"),
            )
            .join(Employee, WorksiteSupervisor.supervisor_id == Employee.id)
            .where(
                WorksiteSupervisor.worksite_id == worksite_id,
                WorksiteSupervisor.is_active == True,  # noqa: E712
            )
            .order_by(Employee.name.asc())
        )
        res = await session.execute(query)
        return [
            WorksiteSupervisorRead(
                id=s.id,
                worksite_id=s.worksite_id,
                supervisor_id=s.supervisor_id,
                supervisor_name=name,
                supervisor_tally_id=tally,
                is_active=s.is_active,
                created_at=s.created_at,
            )
            for s, name, tally in res.all()
        ]

    @staticmethod
    async def assign_worksite_supervisor(
        session: AsyncSession,
        worksite_id: UUID,
        supervisor_id: UUID,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> WorksiteSupervisorRead:
        """Assign a supervisor to a worksite."""
        ws = await session.get(Worksite, worksite_id)
        if not ws:
            raise AppError("WORKSITE_NOT_FOUND", "Worksite not found", status_code=404)

        emp = await session.get(Employee, supervisor_id)
        if not emp:
            raise AppError("EMPLOYEE_NOT_FOUND", "Employee not found", status_code=404)
        if not ws.is_active:
            raise AppError("WORKSITE_INACTIVE", "Worksite is deactivated", status_code=422)
        if not emp.is_active:
            raise AppError(
                "EMPLOYEE_INACTIVE", f"Employee {emp.name} is deactivated", status_code=422
            )
        if emp.role != "SUPERVISOR":
            raise AppError(
                "INVALID_SUPERVISOR_ROLE",
                f"Employee {emp.name} has role {emp.role}; only SUPERVISOR can be assigned to worksites.",
                status_code=422,
            )

        # Check existing assignment
        stmt = select(WorksiteSupervisor).where(
            WorksiteSupervisor.worksite_id == worksite_id,
            WorksiteSupervisor.supervisor_id == supervisor_id,
        )
        existing = await session.scalar(stmt)
        if existing:
            if not existing.is_active:
                existing.is_active = True
                existing.version += 1
                existing.created_by_user_id = actor_user_id
                await session.flush()
            row = existing
        else:
            row = WorksiteSupervisor(
                worksite_id=worksite_id,
                supervisor_id=supervisor_id,
                is_active=True,
                created_by_user_id=actor_user_id,
            )
            session.add(row)
            await session.flush()

        await AuditService.log_action(
            session=session,
            action="ASSIGN_WORKSITE_SUPERVISOR",
            entity_type="worksite",
            entity_id=str(worksite_id),
            diff={"supervisor_id": str(supervisor_id), "supervisor_name": emp.name},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason="Supervisor assigned to worksite",
        )

        return WorksiteSupervisorRead(
            id=row.id,
            worksite_id=row.worksite_id,
            supervisor_id=row.supervisor_id,
            supervisor_name=emp.name,
            supervisor_tally_id=emp.tally_id,
            is_active=row.is_active,
            created_at=row.created_at,
        )

    @staticmethod
    async def remove_worksite_supervisor(
        session: AsyncSession,
        worksite_id: UUID,
        supervisor_id: UUID,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> bool:
        """Remove (deactivate) a supervisor from a worksite."""
        stmt = select(WorksiteSupervisor).where(
            WorksiteSupervisor.worksite_id == worksite_id,
            WorksiteSupervisor.supervisor_id == supervisor_id,
            WorksiteSupervisor.is_active == True,  # noqa: E712
        )
        existing = await session.scalar(stmt)
        if not existing:
            return False

        existing.is_active = False
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="REMOVE_WORKSITE_SUPERVISOR",
            entity_type="worksite",
            entity_id=str(worksite_id),
            diff={"supervisor_id": str(supervisor_id)},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason="Supervisor unassigned from worksite",
        )
        return True

    @staticmethod
    async def create_worksite(
        session: AsyncSession,
        payload: WorksiteCreate,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> WorksiteResponse:
        """Create a new worksite (BR-JB-01), with its supervisors and job items if given.

        Batch 5.1 B wizard: all in one transaction. ``get_db`` commits once at the end, so an error
        in any supervisor or item row leaves nothing saved; row errors name the row and field.
        """
        try:
            valid_number = validate_job_number(payload.job_number.strip().upper())
        except InvalidJobNumberError as exc:
            raise AppError(
                "INVALID_JOB_NUMBER", str(exc), status_code=422, extra={"field": "job_number"}
            ) from exc

        # Check uniqueness
        exists_stmt = select(Worksite.id).where(Worksite.job_number == valid_number)
        existing = await session.scalar(exists_stmt)
        if existing:
            raise AppError(
                "DUPLICATE_JOB_NUMBER",
                f"Worksite with job number {valid_number} already exists.",
                status_code=409,
            )

        # Verify group & zone exist
        group_exists = await session.scalar(select(Group.id).where(Group.id == payload.group_id))
        if not group_exists:
            raise AppError("GROUP_NOT_FOUND", "Referenced group does not exist.", status_code=400)
        zone_exists = await session.scalar(select(Zone.id).where(Zone.id == payload.zone_id))
        if not zone_exists:
            raise AppError("ZONE_NOT_FOUND", "Referenced zone does not exist.", status_code=400)

        # Inferred or explicit outdoor flag
        outdoor = is_job_outdoor(valid_number)

        ws = Worksite(
            job_number=valid_number,
            job_name=payload.job_name.strip(),
            renewal_reference=payload.renewal_reference.strip()
            if payload.renewal_reference
            else None,
            group_id=payload.group_id,
            zone_id=payload.zone_id,
            customer_type=payload.customer_type,
            is_outdoor=outdoor,
            country=payload.country.upper(),
            contract_group_ref=payload.contract_group_ref,
            salary_revision_code=payload.salary_revision_code,
            start_date=payload.start_date,
            end_date=payload.end_date,
            budget_amount=payload.budget_amount,
        )
        session.add(ws)
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="CREATE_WORKSITE",
            entity_type="worksite",
            entity_id=str(ws.id),
            diff={
                "job_number": ws.job_number,
                "job_name": ws.job_name,
                "country": ws.country,
                "salary_revision_code": ws.salary_revision_code,
                "job_items": len(payload.job_items),
                "supervisors": len(payload.supervisor_ids),
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        for supervisor_id in dict.fromkeys(payload.supervisor_ids):
            try:
                await JobsService.assign_worksite_supervisor(
                    session=session,
                    worksite_id=ws.id,
                    supervisor_id=supervisor_id,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
            except AppError as exc:
                raise AppError(
                    exc.code,
                    f"Supervisor: {exc.detail}",
                    status_code=exc.status_code,
                    extra={**exc.extra, "field": "supervisor_ids"},
                ) from exc

        for index, item in enumerate(payload.job_items):
            try:
                await JobsService.create_job_item(
                    session=session,
                    worksite_id=ws.id,
                    payload=item,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
            except AppError as exc:
                raise _job_item_row_error(exc, index, item.sub_item_code) from exc
            except ValueError as exc:
                raise _job_item_row_error(
                    AppError("INVALID_JOB_ITEM", str(exc), status_code=422),
                    index,
                    item.sub_item_code,
                ) from exc

        await JobsService.add_site_to_time_rules(
            session, ws, payload.time_rule_ids, actor_user_id, actor_role
        )
        return await JobsService.get_worksite(session, ws.id)

    @staticmethod
    async def worksite_time_rule_options(
        session: AsyncSession, job_number: str, country: str | None
    ) -> list[WorksiteTimeRuleOption]:
        """Active Worksites time rules (not ended before today) a new site in ``country`` can
        join, same job kind first (F1, owner 2 Dec 2026)."""
        kind = job_number.strip().upper()[2:3]
        today = site_today(country)
        stmt = select(TimeRule).where(
            TimeRule.is_active.is_(True),
            TimeRule.scope_type == "WORKSITES",
            or_(TimeRule.end_date.is_(None), TimeRule.end_date >= today),
        )
        if country:
            stmt = stmt.where(or_(TimeRule.country.is_(None), TimeRule.country == country))
        rules = (await session.execute(stmt.order_by(TimeRule.name))).scalars().all()
        site_ids = {w for r in rules for w in r.worksite_ids}
        numbers = dict(
            (
                await session.execute(
                    select(Worksite.id, Worksite.job_number).where(Worksite.id.in_(site_ids))
                )
            ).all()
        )
        options = []
        for r in rules:
            kinds = sorted({numbers[w][2] for w in r.worksite_ids if w in numbers})
            options.append(
                WorksiteTimeRuleOption(
                    id=r.id,
                    name=r.name,
                    country=r.country,
                    start_date=r.start_date,
                    end_date=r.end_date,
                    site_count=len(r.worksite_ids),
                    kinds=kinds,
                    same_kind=bool(kind) and kind in kinds,
                )
            )
        return sorted(options, key=lambda o: (not o.same_kind, o.name.lower()))

    @staticmethod
    async def add_site_to_time_rules(
        session: AsyncSession,
        ws: Worksite,
        rule_ids: list[UUID],
        actor_user_id: UUID | None,
        actor_role: str | None,
    ) -> None:
        """Add a newly created worksite to the chosen Worksites time rules (F1).

        The site is new, so it has no scheduled or attended days yet: no approved payroll or
        phone day plan can change. Each rule must be an active, not-ended Worksites rule of the
        site's country (or of every country).
        """
        if not rule_ids:
            return
        allowed = {
            o.id
            for o in await JobsService.worksite_time_rule_options(
                session, ws.job_number, ws.country
            )
        }
        for rule_id in dict.fromkeys(rule_ids):
            if rule_id not in allowed:
                raise AppError(
                    "INVALID_TIME_RULE",
                    "A chosen time rule is not an active Worksites rule for this country.",
                    status_code=422,
                    extra={"field": "time_rule_ids", "time_rule_id": str(rule_id)},
                )
            rule = (
                await session.execute(select(TimeRule).where(TimeRule.id == rule_id))
            ).scalar_one()
            before = [str(w) for w in rule.worksite_ids]
            rule.set_worksites([*rule.worksite_ids, ws.id])
            rule.version += 1
            await AuditService.log_action(
                session=session,
                action="UPDATE_TIME_RULE",
                entity_type="time_rule",
                entity_id=str(rule.id),
                diff={
                    "worksite_added": {"id": str(ws.id), "job_number": ws.job_number},
                    "sites_before": len(before),
                    "sites_after": len(rule.worksite_ids),
                },
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                reason="Added when the worksite was created (F1)",
            )
        await session.flush()

    @staticmethod
    async def check_job_number(session: AsyncSession, job_number: str) -> JobNumberCheck:
        """Format and uniqueness of a job number, for the wizard's live check (BR-JB-01)."""
        raw = job_number.strip().upper()
        try:
            valid_number = validate_job_number(raw)
        except InvalidJobNumberError as exc:
            return JobNumberCheck(job_number=raw, valid=False, message=str(exc))
        exists = (
            await session.scalar(select(Worksite.id).where(Worksite.job_number == valid_number))
        ) is not None
        kind = {"A": "Outdoor", "B": "Indoor", "C": "Water feature"}[valid_number[2]]
        return JobNumberCheck(
            job_number=valid_number,
            valid=not exists,
            exists=exists,
            message=f"Worksite with job number {valid_number} already exists." if exists else None,
            is_outdoor=is_job_outdoor(valid_number),
            kind=kind,
        )

    @staticmethod
    async def update_worksite(
        session: AsyncSession,
        worksite_id: UUID,
        payload: WorksiteUpdate,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> WorksiteResponse:
        """Update worksite metadata with optimistic locking."""
        ws = await session.get(Worksite, worksite_id)
        if not ws:
            raise AppError("WORKSITE_NOT_FOUND", "Worksite not found", status_code=404)

        if ws.version != payload.version:
            raise AppError(
                "VERSION_CONFLICT",
                "Worksite has been modified by another transaction.",
                status_code=409,
            )

        diff: dict[str, Any] = {}
        if payload.job_name is not None and payload.job_name.strip() != ws.job_name:
            diff["job_name"] = {"old": ws.job_name, "new": payload.job_name.strip()}
            ws.job_name = payload.job_name.strip()
        if payload.renewal_reference is not None:
            diff["renewal_reference"] = {
                "old": ws.renewal_reference,
                "new": payload.renewal_reference,
            }
            ws.renewal_reference = payload.renewal_reference
        if payload.customer_type is not None:
            diff["customer_type"] = {"old": ws.customer_type, "new": payload.customer_type}
            ws.customer_type = payload.customer_type
        # Group and zone can be changed in the worksite edit (owner decision 23 Nov 2026).
        if payload.group_id is not None and payload.group_id != ws.group_id:
            group = await session.get(Group, payload.group_id)
            if group is None or not group.is_active:
                raise AppError(
                    "GROUP_NOT_FOUND", "Customer group not found or deactivated.", status_code=422
                )
            diff["group_id"] = {"old": str(ws.group_id), "new": str(group.id)}
            ws.group_id = group.id
        if payload.zone_id is not None and payload.zone_id != ws.zone_id:
            zone = await session.get(Zone, payload.zone_id)
            if zone is None or not zone.is_active:
                raise AppError("ZONE_NOT_FOUND", "Zone not found or deactivated.", status_code=422)
            diff["zone_id"] = {"old": str(ws.zone_id), "new": str(zone.id)}
            ws.zone_id = zone.id
        if payload.contract_group_ref is not None:
            diff["contract_group_ref"] = {
                "old": ws.contract_group_ref,
                "new": payload.contract_group_ref,
            }
            ws.contract_group_ref = payload.contract_group_ref
        if payload.salary_revision_code is not None:
            new_rev = payload.salary_revision_code.strip() if payload.salary_revision_code else None
            if new_rev != ws.salary_revision_code:
                diff["salary_revision_code"] = {
                    "old": ws.salary_revision_code,
                    "new": new_rev,
                }
                ws.salary_revision_code = new_rev
        if payload.budget_amount is not None:
            diff["budget_amount"] = {
                "old": str(ws.budget_amount),
                "new": str(payload.budget_amount),
            }
            ws.budget_amount = payload.budget_amount
        if payload.start_date is not None:
            diff["start_date"] = {"old": str(ws.start_date), "new": str(payload.start_date)}
            ws.start_date = payload.start_date
        if payload.end_date is not None:
            diff["end_date"] = {"old": str(ws.end_date), "new": str(payload.end_date)}
            ws.end_date = payload.end_date
        if payload.is_active is not None and payload.is_active != ws.is_active:
            diff["is_active"] = {"old": ws.is_active, "new": payload.is_active}
            ws.is_active = payload.is_active

        ws.version += 1
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="UPDATE_WORKSITE",
            entity_type="worksite",
            entity_id=str(ws.id),
            diff=diff,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        return await JobsService.get_worksite(session, ws.id)

    @staticmethod
    def _extract_polygon_geojson(geojson_dict: dict[str, Any]) -> dict[str, Any]:
        """Extract Polygon geometry dict from Feature or raw Geometry."""
        geom_type = geojson_dict.get("type")
        if geom_type == "Feature":
            geometry = geojson_dict.get("geometry")
            if not isinstance(geometry, dict):
                raise AppError("INVALID_GEOJSON", "Feature has no geometry dict.", status_code=422)
            return geometry
        elif geom_type == "Polygon":
            return geojson_dict
        else:
            raise AppError(
                "INVALID_GEOMETRY_TYPE",
                f"Geometry type must be 'Polygon', got '{geom_type}'.",
                status_code=422,
            )

    @staticmethod
    def _reject_swapped(polygon: dict[str, Any], country: str | None) -> None:
        """422 ``SWAPPED_AXES`` when the points are latitude first (they would land far outside
        the country, for the UAE near Finland, and never show on the map)."""
        if boundary_country_issue(polygon, country) == "SWAPPED_AXES":
            raise AppError(
                "SWAPPED_AXES",
                SWAPPED_MESSAGE.format(country=country),
                status_code=422,
            )

    @staticmethod
    def _parse_polygon_input(raw: Any) -> dict[str, Any]:
        """Parse raw polygon input from GeoJSON dict, GeoJSON string, or WKT string."""
        if isinstance(raw, dict):
            return JobsService._extract_polygon_geojson(raw)
        if isinstance(raw, str):
            s = raw.strip()
            if s.startswith("{"):
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    return JobsService._extract_polygon_geojson(parsed)
            # Try WKT
            match = re.search(r"POLYGON\s*\(\(\s*(.*?)\s*\)\)", s, re.IGNORECASE | re.DOTALL)
            if match:
                pts_str = match.group(1).split(",")
                ring = []
                for p in pts_str:
                    parts = p.strip().split()
                    if len(parts) >= 2:
                        ring.append([float(parts[0]), float(parts[1])])
                if len(ring) < 3:
                    raise ValueError("WKT polygon requires at least 3 points.")
                if ring[0] != ring[-1]:
                    ring.append(ring[0])
                return {"type": "Polygon", "coordinates": [ring]}
        raise ValueError("Unrecognized polygon format. Expected GeoJSON or WKT POLYGON((...)).")

    @staticmethod
    def _polygon_geojson_to_wkt(geojson_dict: dict[str, Any] | None) -> str | None:
        """Convert a GeoJSON Polygon geometry dict to WKT string."""
        if not geojson_dict:
            return None
        coords = geojson_dict.get("coordinates")
        if not coords or not isinstance(coords, list) or len(coords) == 0:
            return None
        ring = coords[0]
        pts = ", ".join(f"{pt[0]} {pt[1]}" for pt in ring)
        return f"POLYGON(({pts}))"

    @staticmethod
    async def update_worksite_boundary(
        session: AsyncSession,
        worksite_id: UUID,
        geojson_dict: dict[str, Any],
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> WorksiteDetailResponse:
        """Set or update worksite polygon boundary with PostGIS validity checks."""
        ws = await session.get(Worksite, worksite_id)
        if not ws:
            raise AppError("WORKSITE_NOT_FOUND", "Worksite not found", status_code=404)

        polygon_geom = JobsService._extract_polygon_geojson(geojson_dict)
        coords = polygon_geom.get("coordinates")
        if not coords or not isinstance(coords, list) or len(coords) == 0:
            raise AppError(
                "EMPTY_COORDINATES", "Polygon coordinates cannot be empty.", status_code=422
            )

        JobsService._reject_swapped(polygon_geom, ws.country)

        exterior_ring = coords[0]
        if len(exterior_ring) < 4:
            raise AppError(
                "INVALID_RING",
                "A polygon ring must have at least 4 positions (closed ring).",
                status_code=422,
            )
        if exterior_ring[0] != exterior_ring[-1]:
            raise AppError(
                "OPEN_RING",
                "First and last positions of polygon ring must be identical.",
                status_code=422,
            )

        json_str = json.dumps(polygon_geom)
        geom_expr = ST_SetSRID(ST_GeomFromGeoJSON(json_str), 4326)

        # Validate geometry validity and non-zero area using PostGIS
        val_stmt = select(
            ST_IsValid(geom_expr).label("is_valid"),
            ST_Area(geom_expr).label("area"),
            ST_X(ST_PointOnSurface(geom_expr)).label("rep_x"),
            ST_Y(ST_PointOnSurface(geom_expr)).label("rep_y"),
        )
        val_res = await session.execute(val_stmt)
        val_row = val_res.first()
        if not val_row or not val_row.is_valid:
            raise AppError(
                "INVALID_POLYGON",
                "The boundary polygon is invalid or has self-intersecting lines.",
                status_code=422,
            )
        if val_row.area <= 0:
            raise AppError(
                "ZERO_AREA_POLYGON",
                "The boundary polygon must enclose a positive area.",
                status_code=422,
            )

        ws.boundary = geom_expr
        rep_lng_val = float(val_row.rep_x)
        rep_lat_val = float(val_row.rep_y)
        ws.rep_longitude = Decimal(str(round(val_row.rep_x, 6)))
        ws.rep_latitude = Decimal(str(round(val_row.rep_y, 6)))
        ws.version += 1
        await session.flush()

        logger.info(
            "site_boundary_updated",
            worksite_id=str(ws.id),
            job_number=ws.job_number,
            message="Site boundary updated; SITE_BOUNDARY sync changes will be emitted in Phase 07.",
        )

        await AuditService.log_action(
            session=session,
            action="UPDATE_BOUNDARY",
            entity_type="worksite",
            entity_id=str(ws.id),
            diff={
                "boundary_updated": True,
                "rep_lat": rep_lat_val,
                "rep_lng": rep_lng_val,
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        await event_bus.publish(WorksiteBoundaryChanged(worksite_id=ws.id), session=session)

        return await JobsService.get_worksite(session, ws.id)

    @staticmethod
    async def copy_boundary(
        session: AsyncSession,
        target_worksite_id: UUID,
        source_worksite_id: UUID,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> WorksiteDetailResponse:
        """Copy boundary polygon from source worksite to target worksite."""
        source_ws = await session.get(Worksite, source_worksite_id)
        if not source_ws or source_ws.boundary is None:
            raise AppError(
                "SOURCE_BOUNDARY_MISSING",
                "Source worksite has no boundary to copy.",
                status_code=400,
            )

        target_ws = await session.get(Worksite, target_worksite_id)
        if not target_ws:
            raise AppError(
                "TARGET_WORKSITE_NOT_FOUND", "Target worksite not found.", status_code=404
            )

        target_ws.boundary = source_ws.boundary
        target_ws.rep_latitude = source_ws.rep_latitude
        target_ws.rep_longitude = source_ws.rep_longitude
        target_ws.version += 1
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="COPY_BOUNDARY",
            entity_type="worksite",
            entity_id=str(target_ws.id),
            diff={
                "copied_from_source_id": str(source_ws.id),
                "source_job_number": source_ws.job_number,
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        await event_bus.publish(WorksiteBoundaryChanged(worksite_id=target_ws.id), session=session)

        return await JobsService.get_worksite(session, target_ws.id)

    @staticmethod
    async def copy_boundary_to_multiple(
        session: AsyncSession,
        source_worksite_id: UUID,
        target_worksite_ids: list[UUID],
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> list[WorksiteResponse]:
        """Copy boundary from source worksite to multiple target worksites."""
        source_ws = await session.get(Worksite, source_worksite_id)
        if not source_ws or source_ws.boundary is None:
            raise AppError(
                "SOURCE_BOUNDARY_MISSING",
                "Source worksite has no boundary to copy.",
                status_code=400,
            )

        updated: list[WorksiteResponse] = []
        for tid in target_worksite_ids:
            tws = await session.get(Worksite, tid)
            if tws:
                tws.boundary = source_ws.boundary
                tws.rep_latitude = source_ws.rep_latitude
                tws.rep_longitude = source_ws.rep_longitude
                tws.version += 1
                await session.flush()

                await AuditService.log_action(
                    session=session,
                    action="COPY_BOUNDARY",
                    entity_type="worksite",
                    entity_id=str(tws.id),
                    diff={"copied_from_source_id": str(source_ws.id)},
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                )
                await event_bus.publish(
                    WorksiteBoundaryChanged(worksite_id=tws.id), session=session
                )
                res = await JobsService.get_worksite(session, tws.id)
                updated.append(res)

        return updated

    @staticmethod
    async def update_accommodation_boundary(
        session: AsyncSession,
        accommodation_id: UUID,
        geojson_dict: dict[str, Any],
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> None:
        """Update boundary for an accommodation camp."""
        acc = await session.get(Accommodation, accommodation_id)
        if not acc:
            raise AppError("ACCOMMODATION_NOT_FOUND", "Accommodation not found.", status_code=404)

        polygon_geom = JobsService._extract_polygon_geojson(geojson_dict)
        # Accommodations carry no country: any covered country's area will do (one server for
        # every country, owner 7 Dec 2026).
        if boundary_issue_any_country(polygon_geom) == "SWAPPED_AXES":
            raise AppError(
                "SWAPPED_AXES",
                SWAPPED_MESSAGE.format(country=any_country_label()),
                status_code=422,
            )
        json_str = json.dumps(polygon_geom)
        geom_expr = ST_SetSRID(ST_GeomFromGeoJSON(json_str), 4326)

        val_stmt = select(
            ST_IsValid(geom_expr).label("is_valid"),
            ST_Area(geom_expr).label("area"),
            ST_X(ST_PointOnSurface(geom_expr)).label("rep_x"),
            ST_Y(ST_PointOnSurface(geom_expr)).label("rep_y"),
        )
        val_res = await session.execute(val_stmt)
        val_row = val_res.first()
        if not val_row or not val_row.is_valid or val_row.area <= 0:
            raise AppError("INVALID_POLYGON", "Invalid accommodation polygon.", status_code=422)

        acc.boundary = geom_expr
        acc_lng_val = float(val_row.rep_x)
        acc_lat_val = float(val_row.rep_y)
        acc.rep_longitude = Decimal(str(round(val_row.rep_x, 6)))
        acc.rep_latitude = Decimal(str(round(val_row.rep_y, 6)))
        acc.version += 1
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="UPDATE_ACCOMMODATION_BOUNDARY",
            entity_type="accommodation",
            entity_id=str(acc.id),
            diff={
                "rep_lat": acc_lat_val,
                "rep_lng": acc_lng_val,
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        await event_bus.publish(
            AccommodationBoundaryChanged(accommodation_id=acc.id), session=session
        )

    @staticmethod
    async def get_boundary_queue(
        session: AsyncSession,
        status: str = "ALL",
        entity_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> BoundaryQueueResponse:
        """Retrieve progress stats and queue items for worksites & accommodations (D6)."""
        # Worksites counts
        ws_total = await session.scalar(select(func.count(Worksite.id))) or 0
        ws_done = (
            await session.scalar(
                select(func.count(Worksite.id)).where(Worksite.boundary.is_not(None))
            )
            or 0
        )
        ws_unset = ws_total - ws_done

        # Accommodations counts
        acc_total = await session.scalar(select(func.count(Accommodation.id))) or 0
        acc_done = (
            await session.scalar(
                select(func.count(Accommodation.id)).where(Accommodation.boundary.is_not(None))
            )
            or 0
        )
        acc_unset = acc_total - acc_done

        total_count = ws_total + acc_total
        done_count = ws_done + acc_done
        unset_count = total_count - done_count

        items: list[BoundaryQueueItemResponse] = []

        # Worksites
        if not entity_type or entity_type == "WORKSITE":
            ws_query = (
                select(
                    Worksite,
                    Zone.name.label("zone_name"),
                    func.ST_AsGeoJSON(Worksite.boundary).label("geojson"),
                )
                .join(Zone, Worksite.zone_id == Zone.id)
                .where(Worksite.is_active.is_(True))
            )
            if status == "UNSET":
                ws_query = ws_query.where(Worksite.boundary.is_(None))
            elif status == "SET":
                ws_query = ws_query.where(Worksite.boundary.is_not(None))

            ws_query = ws_query.order_by(Worksite.job_number).offset(offset).limit(limit)
            ws_rows = (await session.execute(ws_query)).all()
            for ws, z_name, geojson_str in ws_rows:
                items.append(
                    BoundaryQueueItemResponse(
                        id=ws.id,
                        entity_type="WORKSITE",
                        code=ws.job_number,
                        name=ws.job_name,
                        zone_name=z_name,
                        country=ws.country,
                        has_boundary=ws.boundary is not None,
                        rep_latitude=ws.rep_latitude,
                        rep_longitude=ws.rep_longitude,
                        boundary_geojson=json.loads(geojson_str) if geojson_str else None,
                    )
                )

        # Accommodations
        if not entity_type or entity_type == "ACCOMMODATION":
            remaining_limit = limit - len(items) if not entity_type else limit
            if remaining_limit > 0:
                acc_query = select(
                    Accommodation,
                    func.ST_AsGeoJSON(Accommodation.boundary).label("geojson"),
                ).where(Accommodation.is_active.is_(True))

                if status == "UNSET":
                    acc_query = acc_query.where(Accommodation.boundary.is_(None))
                elif status == "SET":
                    acc_query = acc_query.where(Accommodation.boundary.is_not(None))

                acc_query = acc_query.order_by(Accommodation.accommodation_code).limit(
                    remaining_limit
                )
                acc_rows = (await session.execute(acc_query)).all()
                for acc, geojson_str in acc_rows:
                    items.append(
                        BoundaryQueueItemResponse(
                            id=acc.id,
                            entity_type="ACCOMMODATION",
                            code=acc.accommodation_code,
                            name=acc.name,
                            zone_name=acc.address,
                            country="AE",
                            has_boundary=acc.boundary is not None,
                            rep_latitude=acc.rep_latitude,
                            rep_longitude=acc.rep_longitude,
                            boundary_geojson=json.loads(geojson_str) if geojson_str else None,
                        )
                    )

        return BoundaryQueueResponse(
            total_count=total_count,
            done_count=done_count,
            unset_count=unset_count,
            worksites_total_count=ws_total,
            worksites_done_count=ws_done,
            worksites_unset_count=ws_unset,
            accommodations_total_count=acc_total,
            accommodations_done_count=acc_done,
            accommodations_unset_count=acc_unset,
            items=items,
        )

    @staticmethod
    async def export_boundaries(
        session: AsyncSession,
        entity_type: str | None = None,
        polygon_format: str = "WKT",
    ) -> list[BoundaryExportItem]:
        """Export boundaries for worksites and accommodations."""
        items: list[BoundaryExportItem] = []
        norm_type = (entity_type or "").upper() if entity_type else None

        if not norm_type or norm_type == "WORKSITE":
            ws_stmt = (
                select(
                    Worksite.job_number,
                    Worksite.job_name,
                    func.ST_AsGeoJSON(Worksite.boundary).label("geojson"),
                )
                .where(Worksite.is_active.is_(True))
                .order_by(Worksite.job_number)
            )
            ws_rows = (await session.execute(ws_stmt)).all()
            for job_num, job_name, geojson_str in ws_rows:
                geojson_dict = json.loads(geojson_str) if geojson_str else None
                poly_repr = (
                    JobsService._polygon_geojson_to_wkt(geojson_dict)
                    if polygon_format == "WKT"
                    else geojson_str
                )
                items.append(
                    BoundaryExportItem(
                        entity_type="WORKSITE",
                        code=job_num,
                        name=job_name,
                        has_boundary=geojson_dict is not None,
                        format=polygon_format if geojson_dict else "NONE",
                        polygon=poly_repr,
                    )
                )

        if not norm_type or norm_type == "ACCOMMODATION":
            acc_stmt = (
                select(
                    Accommodation.accommodation_code,
                    Accommodation.name,
                    func.ST_AsGeoJSON(Accommodation.boundary).label("geojson"),
                )
                .where(Accommodation.is_active.is_(True))
                .order_by(Accommodation.accommodation_code)
            )
            acc_rows = (await session.execute(acc_stmt)).all()
            for code, name, geojson_str in acc_rows:
                geojson_dict = json.loads(geojson_str) if geojson_str else None
                poly_repr = (
                    JobsService._polygon_geojson_to_wkt(geojson_dict)
                    if polygon_format == "WKT"
                    else geojson_str
                )
                items.append(
                    BoundaryExportItem(
                        entity_type="ACCOMMODATION",
                        code=code,
                        name=name,
                        has_boundary=geojson_dict is not None,
                        format=polygon_format if geojson_dict else "NONE",
                        polygon=poly_repr,
                    )
                )

        return items

    @staticmethod
    async def import_boundaries(
        session: AsyncSession,
        items: list[BoundaryImportItem],
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> BoundaryImportResponse:
        """Bulk import boundaries with graceful row-level error reporting."""
        allow_outside = await outside_locations_allowed(session)
        updated_count = 0
        skipped_count = 0
        errors: list[BoundaryImportError] = []
        warnings: list[BoundaryImportError] = []
        for idx, item in enumerate(items, start=1):
            entity_type = (item.entity_type or "").upper().strip()
            code = (item.code or "").strip()

            if not code:
                errors.append(
                    BoundaryImportError(
                        row=idx,
                        code=code,
                        entity_type=entity_type,
                        reason="Missing primary key code.",
                    )
                )
                skipped_count += 1
                continue

            try:
                geojson_dict = JobsService._parse_polygon_input(item.polygon)
            except Exception as e:
                errors.append(
                    BoundaryImportError(
                        row=idx,
                        code=code,
                        entity_type=entity_type,
                        reason=f"Invalid polygon geometry: {str(e)}",
                    )
                )
                skipped_count += 1
                continue

            if entity_type == "WORKSITE":
                ws_stmt = select(Worksite).where(Worksite.job_number == code)
                ws = (await session.execute(ws_stmt)).scalar_one_or_none()
                if not ws:
                    errors.append(
                        BoundaryImportError(
                            row=idx,
                            code=code,
                            entity_type="WORKSITE",
                            reason=f"Worksite job number '{code}' not found in system.",
                        )
                    )
                    skipped_count += 1
                    continue

                try:
                    await JobsService.update_worksite_boundary(
                        session=session,
                        worksite_id=ws.id,
                        geojson_dict=geojson_dict,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                    updated_count += 1
                    if (
                        not allow_outside
                        and boundary_country_issue(geojson_dict, ws.country) == "OUTSIDE_COUNTRY"
                    ):
                        warnings.append(
                            BoundaryImportError(
                                row=idx,
                                code=code,
                                entity_type="WORKSITE",
                                reason=OUTSIDE_MESSAGE.format(country=ws.country),
                            )
                        )
                except Exception as e:
                    errors.append(
                        BoundaryImportError(
                            row=idx,
                            code=code,
                            entity_type="WORKSITE",
                            reason=f"Validation failed: {str(e)}",
                        )
                    )
                    skipped_count += 1

            elif entity_type == "ACCOMMODATION":
                acc_stmt = select(Accommodation).where(Accommodation.accommodation_code == code)
                acc = (await session.execute(acc_stmt)).scalar_one_or_none()
                if not acc:
                    errors.append(
                        BoundaryImportError(
                            row=idx,
                            code=code,
                            entity_type="ACCOMMODATION",
                            reason=f"Accommodation code '{code}' not found in system.",
                        )
                    )
                    skipped_count += 1
                    continue

                try:
                    await JobsService.update_accommodation_boundary(
                        session=session,
                        accommodation_id=acc.id,
                        geojson_dict=geojson_dict,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                    updated_count += 1
                    issue = boundary_issue_any_country(geojson_dict)
                    if issue == "OUTSIDE_COUNTRY" and not allow_outside:
                        warnings.append(
                            BoundaryImportError(
                                row=idx,
                                code=code,
                                entity_type="ACCOMMODATION",
                                reason=OUTSIDE_MESSAGE.format(country=any_country_label()),
                            )
                        )
                except Exception as e:
                    errors.append(
                        BoundaryImportError(
                            row=idx,
                            code=code,
                            entity_type="ACCOMMODATION",
                            reason=f"Validation failed: {str(e)}",
                        )
                    )
                    skipped_count += 1
            else:
                errors.append(
                    BoundaryImportError(
                        row=idx,
                        code=code,
                        entity_type=entity_type,
                        reason=f"Invalid entity_type '{entity_type}'. Must be WORKSITE or ACCOMMODATION.",
                    )
                )
                skipped_count += 1

        return BoundaryImportResponse(
            total_rows=len(items),
            updated_count=updated_count,
            skipped_count=skipped_count,
            errors=errors,
            warnings=warnings,
        )

    @staticmethod
    async def create_job_item(
        session: AsyncSession,
        worksite_id: UUID,
        payload: JobItemCreate,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> JobItemResponse:
        """Create a new job item and trigger automatic occurrence generation."""
        ws = await session.get(Worksite, worksite_id)
        if not ws:
            raise AppError("WORKSITE_NOT_FOUND", "Worksite not found.", status_code=404)

        # Unique constraint per worksite
        sub_code = payload.sub_item_code.strip()
        existing = await session.scalar(
            select(JobItem.id).where(
                JobItem.worksite_id == worksite_id,
                JobItem.sub_item_code == sub_code,
            )
        )
        if existing:
            raise AppError(
                "DUPLICATE_SUB_ITEM",
                f"Job item '{sub_code}' already exists for worksite {ws.job_number}.",
                status_code=409,
            )

        sgd = await _required_staff_type(session, payload.staff_grade_description)
        grade = await LookupService.ensure_value(session, GRADE_CODE, payload.planned_grade_code)

        item = JobItem(
            worksite_id=worksite_id,
            sub_item_code=sub_code,
            staff_grade_description=sgd,
            planned_grade_code=grade or "",
            frequency_unit=payload.frequency_unit.strip().upper(),
            occurrences_per_period=payload.occurrences_per_period,
            period_interval=payload.period_interval,
            weekday_pattern=payload.weekday_pattern,
            required_staff_count=payload.required_staff_count,
            hours_per_occurrence_per_staff=payload.hours_per_occurrence_per_staff,
            declared_activities_per_year=payload.declared_activities_per_year,
            declared_total_hours_per_year=payload.declared_total_hours_per_year,
            start_date=payload.start_date,
            end_date=payload.end_date,
            deployment_type=payload.deployment_type.strip().upper(),
            break_override_minutes=payload.break_override_minutes,
        )
        session.add(item)
        await session.flush()

        # Automatic rolling horizon occurrence generation
        await JobsService.generate_job_occurrences(
            session=session,
            job_item_id=item.id,
            from_date=item.start_date,
            to_date=None,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        await AuditService.log_action(
            session=session,
            action="CREATE_JOB_ITEM",
            entity_type="job_item",
            entity_id=str(item.id),
            diff={"worksite_id": str(worksite_id), "sub_item_code": item.sub_item_code},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        exp_act = calculate_expected_activities_per_year(
            item.frequency_unit, item.occurrences_per_period, item.period_interval
        )
        exp_hrs = calculate_expected_annual_hours(
            exp_act, item.required_staff_count, item.hours_per_occurrence_per_staff
        )

        return JobItemResponse(
            id=item.id,
            worksite_id=item.worksite_id,
            sub_item_code=item.sub_item_code,
            staff_grade_description=item.staff_grade_description,
            planned_grade_code=item.planned_grade_code,
            frequency_unit=item.frequency_unit,
            occurrences_per_period=item.occurrences_per_period,
            period_interval=item.period_interval,
            weekday_pattern=item.weekday_pattern,
            required_staff_count=item.required_staff_count,
            hours_per_occurrence_per_staff=item.hours_per_occurrence_per_staff,
            declared_activities_per_year=item.declared_activities_per_year,
            declared_total_hours_per_year=item.declared_total_hours_per_year,
            start_date=item.start_date,
            end_date=item.end_date,
            deployment_type=item.deployment_type,
            break_override_minutes=item.break_override_minutes,
            is_active=item.is_active,
            version=item.version,
            expected_activities_per_year=exp_act,
            expected_annual_hours=exp_hrs,
            days_per_occurrence=calculate_days_per_occurrence(item.hours_per_occurrence_per_staff),
            job_unit_day_split=split_job_unit_days(item.hours_per_occurrence_per_staff),
            created_at=item.created_at,
        )

    @staticmethod
    async def update_job_item(
        session: AsyncSession,
        job_item_id: UUID,
        payload: JobItemUpdate,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> JobItemResponse:
        """Update job item with optimistic locking and occurrence regeneration."""
        item = await session.get(JobItem, job_item_id)
        if not item:
            raise AppError("JOB_ITEM_NOT_FOUND", "Job item not found.", status_code=404)

        if item.version != payload.version:
            raise AppError(
                "VERSION_CONFLICT", "Job item was modified concurrently.", status_code=409
            )

        diff: dict[str, Any] = {}
        regen_needed = False

        if payload.sub_item_code is not None:
            diff["sub_item_code"] = payload.sub_item_code
            item.sub_item_code = payload.sub_item_code.strip()
        if payload.deployment_type is not None:
            diff["deployment_type"] = payload.deployment_type
            item.deployment_type = payload.deployment_type.strip()
        if payload.staff_grade_description is not None:
            new_sgd = await _required_staff_type(
                session, payload.staff_grade_description, current=item.staff_grade_description
            )
            diff["staff_grade_description"] = new_sgd
            item.staff_grade_description = new_sgd
            regen_needed = True
        if payload.planned_grade_code is not None:
            new_grade = (
                await LookupService.ensure_value(
                    session, GRADE_CODE, payload.planned_grade_code, current=item.planned_grade_code
                )
                or ""
            )
            diff["planned_grade_code"] = new_grade
            item.planned_grade_code = new_grade
        if payload.frequency_unit is not None:
            diff["frequency_unit"] = payload.frequency_unit
            item.frequency_unit = payload.frequency_unit.strip().upper()
            regen_needed = True
        if payload.occurrences_per_period is not None:
            diff["occurrences_per_period"] = str(payload.occurrences_per_period)
            item.occurrences_per_period = payload.occurrences_per_period
            regen_needed = True
        if payload.period_interval is not None:
            diff["period_interval"] = payload.period_interval
            item.period_interval = payload.period_interval
            regen_needed = True
        if payload.weekday_pattern is not None:
            diff["weekday_pattern"] = payload.weekday_pattern
            item.weekday_pattern = payload.weekday_pattern
            regen_needed = True
        if payload.required_staff_count is not None:
            diff["required_staff_count"] = payload.required_staff_count
            item.required_staff_count = payload.required_staff_count
            regen_needed = True
        if payload.hours_per_occurrence_per_staff is not None:
            diff["hours_per_occurrence_per_staff"] = str(payload.hours_per_occurrence_per_staff)
            item.hours_per_occurrence_per_staff = payload.hours_per_occurrence_per_staff
            regen_needed = True
        if payload.break_override_minutes is not None:
            diff["break_override_minutes"] = payload.break_override_minutes
            item.break_override_minutes = payload.break_override_minutes
        if payload.is_active is not None:
            diff["is_active"] = payload.is_active
            item.is_active = payload.is_active

        item.version += 1
        await session.flush()

        if regen_needed:
            await JobsService.generate_job_occurrences(
                session=session,
                job_item_id=item.id,
                from_date=datetime.now(UTC).date(),
                to_date=None,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )

        await AuditService.log_action(
            session=session,
            action="UPDATE_JOB_ITEM",
            entity_type="job_item",
            entity_id=str(item.id),
            diff=diff,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        exp_act = calculate_expected_activities_per_year(
            item.frequency_unit, item.occurrences_per_period, item.period_interval
        )
        exp_hrs = calculate_expected_annual_hours(
            exp_act, item.required_staff_count, item.hours_per_occurrence_per_staff
        )

        return JobItemResponse(
            id=item.id,
            worksite_id=item.worksite_id,
            sub_item_code=item.sub_item_code,
            staff_grade_description=item.staff_grade_description,
            planned_grade_code=item.planned_grade_code,
            frequency_unit=item.frequency_unit,
            occurrences_per_period=item.occurrences_per_period,
            period_interval=item.period_interval,
            weekday_pattern=item.weekday_pattern,
            required_staff_count=item.required_staff_count,
            hours_per_occurrence_per_staff=item.hours_per_occurrence_per_staff,
            declared_activities_per_year=item.declared_activities_per_year,
            declared_total_hours_per_year=item.declared_total_hours_per_year,
            start_date=item.start_date,
            end_date=item.end_date,
            deployment_type=item.deployment_type,
            break_override_minutes=item.break_override_minutes,
            is_active=item.is_active,
            version=item.version,
            expected_activities_per_year=exp_act,
            expected_annual_hours=exp_hrs,
            days_per_occurrence=calculate_days_per_occurrence(item.hours_per_occurrence_per_staff),
            job_unit_day_split=split_job_unit_days(item.hours_per_occurrence_per_staff),
            created_at=item.created_at,
        )

    @staticmethod
    async def generate_job_occurrences(
        session: AsyncSession,
        job_item_id: UUID,
        from_date: date | None = None,
        to_date: date | None = None,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> list[JobOccurrenceResponse]:
        """Generate occurrences across rolling horizon idempotently (BR-JB-07, docs/04 Section 3)."""
        item = await session.get(JobItem, job_item_id)
        if not item:
            raise AppError("JOB_ITEM_NOT_FOUND", "Job item not found.", status_code=404)

        slots = await JobsService._planned_slots(session, item, from_date, to_date)
        # (generation continues below with the same slots the item checks count)
        return await JobsService._store_occurrence_slots(
            session, item, slots, actor_user_id=actor_user_id, actor_role=actor_role
        )

    @staticmethod
    async def _planned_slots(
        session: AsyncSession,
        item: JobItem,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[OccurrenceSlot]:
        """The occurrence slots of an item over the rolling horizon (BR-JB-07).

        ``item`` may be unsaved (wizard checks): only its fields are read.
        """
        # Budget-only staff types check
        budget_types = await SettingsService.get_setting(
            session=session,
            key="budget_only_staff_types",
            default=None,
        )
        if budget_types is None:
            budget_types = ["HSE Engineer", "Project Manager", "Irrigation Engineer"]
        elif not isinstance(budget_types, list):
            if isinstance(budget_types, str) and budget_types:
                budget_types = [x.strip() for x in budget_types.split(",") if x.strip()]
            else:
                budget_types = []

        # Horizon parameters
        horizon_months = await SettingsService.get_setting(
            session=session,
            key="occurrence_horizon_months",
            default=13,
        )
        if not isinstance(horizon_months, int):
            horizon_months = 13

        today = datetime.now(UTC).date()
        start = from_date or max(today, item.start_date)
        end = to_date or (start + timedelta(days=horizon_months * 31))
        if item.end_date:
            end = min(end, item.end_date)

        slots = generate_occurrence_slots(
            frequency_unit=item.frequency_unit,
            occurrences_per_period=item.occurrences_per_period,
            period_interval=item.period_interval,
            required_staff_count=item.required_staff_count,
            hours_per_occurrence_per_staff=item.hours_per_occurrence_per_staff,
            horizon_start=start,
            horizon_end=end,
            item_start_date=item.start_date,
            item_end_date=item.end_date,
            weekday_pattern=item.weekday_pattern,
            staff_grade_description=item.staff_grade_description,
            budget_only_types=budget_types,
        )
        return list(slots)

    @staticmethod
    async def _store_occurrence_slots(
        session: AsyncSession,
        item: JobItem,
        slots: list[OccurrenceSlot],
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> list[JobOccurrenceResponse]:
        """Create, update or remove occurrences so they match ``slots`` (idempotent)."""
        job_item_id = item.id
        # Existing occurrences for this item
        existing_stmt = select(JobOccurrence).where(
            JobOccurrence.job_item_id == job_item_id,
        )
        existing_rows = (await session.execute(existing_stmt)).scalars().all()
        existing_map = {(row.window_start, row.slot_index): row for row in existing_rows}

        # Clean up unassigned generated occurrences that are no longer in the generated schedule
        generated_keys = {(slot.window_start, slot.slot_index) for slot in slots}
        if slots:
            min_win = min(s.window_start for s in slots)
            max_win = max(s.window_end for s in slots)
            for row in existing_rows:
                if row.window_start >= min_win and row.window_end <= max_win:
                    if (
                        row.window_start,
                        row.slot_index,
                    ) not in generated_keys and row.status == "GENERATED":
                        await session.delete(row)
                        existing_map.pop((row.window_start, row.slot_index), None)

        results: list[JobOccurrence] = []
        for slot in slots:
            key = (slot.window_start, slot.slot_index)
            if key in existing_map:
                existing = existing_map[key]
                # If assigned or completed: keep, but flag needs_review if hours/staff changed
                if existing.status in ("ASSIGNED", "COMPLETED"):
                    if (
                        existing.required_staff_count != slot.required_staff_count
                        or existing.required_hours_per_staff != slot.required_hours_per_staff
                    ):
                        existing.needs_review = True
                    results.append(existing)
                else:
                    # Update snapshots
                    existing.due_date = slot.due_date
                    existing.required_staff_count = slot.required_staff_count
                    existing.required_hours_per_staff = slot.required_hours_per_staff
                    results.append(existing)
            else:
                occ = JobOccurrence(
                    job_item_id=job_item_id,
                    window_start=slot.window_start,
                    window_end=slot.window_end,
                    slot_index=slot.slot_index,
                    due_date=slot.due_date or slot.suggested_date,
                    status="GENERATED",
                    source="GENERATED",
                    required_staff_count=slot.required_staff_count,
                    required_hours_per_staff=slot.required_hours_per_staff,
                    needs_review=False,
                )
                session.add(occ)
                results.append(occ)

        await session.flush()
        return [
            JobOccurrenceResponse(
                id=r.id,
                job_item_id=r.job_item_id,
                sub_item_code=item.sub_item_code,
                staff_grade_description=item.staff_grade_description,
                planned_grade_code=item.planned_grade_code,
                window_start=r.window_start,
                window_end=r.window_end,
                slot_index=r.slot_index,
                due_date=r.due_date,
                status=r.status,
                source=r.source,
                required_staff_count=r.required_staff_count,
                required_hours_per_staff=r.required_hours_per_staff,
                needs_review=r.needs_review,
                created_at=r.created_at,
            )
            for r in results
        ]

    @staticmethod
    async def _eligible_workers_count(
        session: AsyncSession, country: str, staff_grade_description: str
    ) -> int:
        """Active employees in the country with the item's staff type (BR-JB-12)."""
        stmt = select(func.count(Employee.id)).where(
            Employee.is_active.is_(True),
            Employee.country == country,
            Employee.staff_grade_description.ilike(staff_grade_description),
        )
        return await session.scalar(stmt) or 0

    @staticmethod
    async def check_new_job_item(
        session: AsyncSession, payload: JobItemChecksRequest
    ) -> JobItemChecks:
        """The validation panel for an item that is not saved yet (wizard rows). Saves nothing.

        Expected occurrences are the slots creating the item would generate now.
        """
        data = payload.item
        draft = JobItem(
            sub_item_code=data.sub_item_code.strip(),
            staff_grade_description=data.staff_grade_description,
            planned_grade_code=data.planned_grade_code,
            frequency_unit=data.frequency_unit.strip().upper(),
            occurrences_per_period=data.occurrences_per_period,
            period_interval=data.period_interval,
            weekday_pattern=data.weekday_pattern,
            required_staff_count=data.required_staff_count,
            hours_per_occurrence_per_staff=data.hours_per_occurrence_per_staff,
            start_date=data.start_date,
            end_date=data.end_date,
            deployment_type=data.deployment_type.strip().upper(),
        )
        try:
            slots = await JobsService._planned_slots(session, draft, draft.start_date, None)
        except ValueError as exc:
            raise AppError("INVALID_JOB_ITEM", str(exc), status_code=422) from exc
        activities = calculate_expected_activities_per_year(
            draft.frequency_unit, draft.occurrences_per_period, draft.period_interval
        )
        return JobItemChecks(
            calculated_activities_per_year=activities,
            calculated_annual_hours=calculate_expected_annual_hours(
                activities, draft.required_staff_count, draft.hours_per_occurrence_per_staff
            ),
            expected_occurrences_count=len(slots),
            days_per_occurrence=calculate_days_per_occurrence(draft.hours_per_occurrence_per_staff),
            daily_hours_split=split_job_unit_days(draft.hours_per_occurrence_per_staff),
            eligible_workers_count=await JobsService._eligible_workers_count(
                session, payload.country.upper(), data.staff_grade_description
            ),
        )

    @staticmethod
    async def get_job_item_validation(
        session: AsyncSession,
        job_item_id: UUID,
    ) -> JobItemValidationResponse:
        """Calculate validation statistics for job item validation panel (BR-JB-06, BR-JB-12)."""
        item = await session.get(JobItem, job_item_id)
        if not item:
            raise AppError("JOB_ITEM_NOT_FOUND", "Job item not found.", status_code=404)

        calc_activities = calculate_expected_activities_per_year(
            item.frequency_unit, item.occurrences_per_period, item.period_interval
        )
        calc_annual_hours = calculate_expected_annual_hours(
            calc_activities, item.required_staff_count, item.hours_per_occurrence_per_staff
        )
        days_per_occ = calculate_days_per_occurrence(item.hours_per_occurrence_per_staff)
        daily_splits = split_job_unit_days(item.hours_per_occurrence_per_staff)

        # Count occurrences in next 12 months
        occ_count = (
            await session.scalar(
                select(func.count(JobOccurrence.id)).where(JobOccurrence.job_item_id == job_item_id)
            )
            or 0
        )

        ws = await session.get(Worksite, item.worksite_id)
        eligible_count = await JobsService._eligible_workers_count(
            session, ws.country if ws else "AE", item.staff_grade_description
        )

        note: str | None = None
        if (
            item.declared_activities_per_year
            and item.declared_activities_per_year != calc_activities
        ):
            note = (
                f"Declared activities ({item.declared_activities_per_year}) differs from calculated "
                f"({calc_activities}). Calculated value is used by the system."
            )

        return JobItemValidationResponse(
            job_item_id=item.id,
            sub_item_code=item.sub_item_code,
            staff_grade_description=item.staff_grade_description,
            declared_activities_per_year=item.declared_activities_per_year,
            calculated_activities_per_year=calc_activities,
            declared_total_hours_per_year=item.declared_total_hours_per_year,
            calculated_annual_hours=calc_annual_hours,
            expected_occurrences_count=occ_count,
            days_per_occurrence=days_per_occ,
            daily_hours_split=daily_splits,
            eligible_workers_count=eligible_count,
            difference_note=note,
        )

    @staticmethod
    async def list_occurrences(
        session: AsyncSession,
        job_item_id: UUID | None = None,
        worksite_id: UUID | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        status: str | None = None,
        limit: int | None = 500,
        offset: int = 0,
        overlap: bool = False,
        scoped_ids: set[UUID] | None = None,
    ) -> list[JobOccurrenceResponse]:
        """List occurrences with filtering and joined item descriptors.

        Dates: by default a window must lie inside the range; ``overlap`` includes every window
        that touches it. ``scoped_ids`` limits to those worksites (DEC-57; None = no limit).
        """
        query = (
            select(JobOccurrence)
            .options(joinedload(JobOccurrence.job_item))
            .join(JobItem, JobOccurrence.job_item_id == JobItem.id)
        )

        if job_item_id:
            query = query.where(JobOccurrence.job_item_id == job_item_id)
        if worksite_id:
            query = query.where(JobItem.worksite_id == worksite_id)
        if scoped_ids is not None:
            query = query.where(JobItem.worksite_id.in_(scoped_ids))
        if overlap:
            if from_date:
                query = query.where(JobOccurrence.window_end >= from_date)
            if to_date:
                query = query.where(JobOccurrence.window_start <= to_date)
        else:
            if from_date:
                query = query.where(JobOccurrence.window_start >= from_date)
            if to_date:
                query = query.where(JobOccurrence.window_end <= to_date)
        if status:
            query = query.where(JobOccurrence.status == status.upper())

        query = query.order_by(
            JobOccurrence.window_start, JobOccurrence.slot_index, JobOccurrence.id
        ).offset(offset)
        if limit is not None:
            query = query.limit(limit)
        rows = (await session.execute(query)).scalars().all()
        return [
            JobOccurrenceResponse(
                id=r.id,
                job_item_id=r.job_item_id,
                sub_item_code=r.job_item.sub_item_code if r.job_item else None,
                staff_grade_description=r.job_item.staff_grade_description if r.job_item else None,
                planned_grade_code=r.job_item.planned_grade_code if r.job_item else None,
                window_start=r.window_start,
                window_end=r.window_end,
                slot_index=r.slot_index,
                due_date=r.due_date,
                status=r.status,
                source=r.source,
                required_staff_count=r.required_staff_count,
                required_hours_per_staff=r.required_hours_per_staff,
                needs_review=r.needs_review,
                created_at=r.created_at,
            )
            for r in rows
        ]

    @staticmethod
    async def occurrence_summary(
        session: AsyncSession,
        job_item_id: UUID | None = None,
        worksite_id: UUID | None = None,
    ) -> OccurrenceSummary:
        """Totals over a worksite's or job item's whole schedule, in one aggregate query."""
        month = func.to_char(
            func.coalesce(JobOccurrence.due_date, JobOccurrence.window_start), "YYYY-MM"
        )
        query = select(
            func.count(JobOccurrence.id),
            func.coalesce(
                func.sum(
                    JobOccurrence.required_staff_count * JobOccurrence.required_hours_per_staff
                ),
                0,
            ),
            func.min(JobOccurrence.window_start),
            func.max(JobOccurrence.window_end),
            func.array_agg(distinct(month)),
            func.array_agg(distinct(JobItem.staff_grade_description)),
        ).join(JobItem, JobOccurrence.job_item_id == JobItem.id)
        if job_item_id:
            query = query.where(JobOccurrence.job_item_id == job_item_id)
        if worksite_id:
            query = query.where(JobItem.worksite_id == worksite_id)
        count, hours, first, last, months, roles = (await session.execute(query)).one()
        return OccurrenceSummary(
            total_count=count or 0,
            planned_hours=Decimal(hours or 0),
            first_window_start=first,
            last_window_end=last,
            months=sorted(m for m in (months or []) if m),
            roles=sorted(r for r in (roles or []) if r),
        )

    @staticmethod
    async def update_occurrence(
        session: AsyncSession,
        occurrence_id: UUID,
        payload: JobOccurrenceUpdate,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> JobOccurrenceResponse:
        """Update occurrence due date or status."""
        occ = await session.get(JobOccurrence, occurrence_id)
        if not occ:
            raise AppError("OCCURRENCE_NOT_FOUND", "Occurrence not found.", status_code=404)

        diff: dict[str, Any] = {}
        if payload.due_date is not None:
            diff["due_date"] = str(payload.due_date)
            occ.due_date = payload.due_date
        if payload.status is not None:
            diff["status"] = payload.status
            occ.status = payload.status.upper()

        await session.flush()
        await AuditService.log_action(
            session=session,
            action="UPDATE_OCCURRENCE",
            entity_type="job_occurrence",
            entity_id=str(occ.id),
            diff=diff,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        return JobOccurrenceResponse.model_validate(occ)

    @staticmethod
    async def item_value_counts(
        session: AsyncSession,
        column: str,
        active_only: bool,
        worksite_id: UUID | None = None,
    ) -> dict[str, int]:
        """Job items per distinct ``staff_grade_description`` or ``planned_grade_code``.

        ``active_only``: active items on active worksites (usage before deactivating a value);
        otherwise every item, optionally of one worksite (the job items filter)."""
        col = (
            JobItem.planned_grade_code
            if column == "grade_code"
            else JobItem.staff_grade_description
        )
        stmt = select(col, func.count(JobItem.id)).where(col.is_not(None), col != "")
        if active_only:
            stmt = stmt.join(Worksite, Worksite.id == JobItem.worksite_id).where(
                JobItem.is_active.is_(True), Worksite.is_active.is_(True)
            )
        if worksite_id is not None:
            stmt = stmt.where(JobItem.worksite_id == worksite_id)
        rows = (await session.execute(stmt.group_by(col))).all()
        return {str(v): int(n) for v, n in rows if v and str(v).strip()}

    @staticmethod
    async def get_unique_staff_grades(session: AsyncSession) -> list[str]:
        """Return distinct staff_grade_description values across active job items on active worksites."""
        stmt = (
            select(JobItem.staff_grade_description)
            .join(Worksite, Worksite.id == JobItem.worksite_id)
            .where(
                JobItem.is_active.is_(True),
                Worksite.is_active.is_(True),
                JobItem.staff_grade_description.isnot(None),
            )
            .distinct()
        )
        rows = (await session.execute(stmt)).scalars().all()
        return sorted({str(g).strip() for g in rows if g and str(g).strip()})
