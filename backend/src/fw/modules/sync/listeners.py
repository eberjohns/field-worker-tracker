import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid5

import structlog
from geoalchemy2.functions import ST_AsGeoJSON
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.events import (
    AccommodationBoundaryChanged,
    ConsentPolicyPublished,
    EmployeeCountryChanged,
    EmployeeProfileChanged,
    HolidayChanged,
    ScheduledWorkChanged,
    ScheduledWorkRemoved,
    TimeRuleChanged,
    WorksiteBoundaryChanged,
    event_bus,
)
from fw.modules.jobs import JobItem, Worksite
from fw.modules.org import Accommodation, Employee, EmployeeReportingLine, RegisteredDevice
from fw.modules.scheduling import (
    BaseRosterEntry,
    BaseRosterTemplate,
    LeaveApprovedEvent,
    ScheduledWork,
)
from fw.modules.sync.day_plans import (
    SYNC_WINDOW_DAYS,
    blueprint_entry_matches,
    in_sync_window,
    resolve_day_plans,
)
from fw.modules.sync.geo import compute_geofence_circle
from fw.modules.sync.schemas import (
    AccommodationPayload,
    DayPlanPayload,
    GeofenceCircle,
    JobItemSummary,
    JobPayload,
    ProfilePayload,
    ProfileSupervisor,
    ScheduleItemPayload,
)
from fw.modules.sync.service import (
    SyncService,
    _geometry_to_geojson,
)

logger = structlog.get_logger(__name__)


def _blueprint_item_id(entry_id: UUID, day: date) -> UUID:
    """The id of a template item sent for a day with no scheduled_work row (stable per day)."""
    return uuid5(UUID("00000000-0000-0000-0000-000000000001"), f"bp_{entry_id}_{day.isoformat()}")


async def _retract_blueprint_items(
    session: AsyncSession,
    employee_id: UUID,
    bp_rows: Sequence[Any],  # rows of (BaseRosterEntry, BaseRosterTemplate, JobItem, Worksite)
    day: date,
    today: date,
) -> None:
    """Tombstone the template items for ``day`` (a DELETE of an id the phone never had is a
    no-op, as the contract says)."""
    priority = 1 if (day - today).days <= 1 else 0
    for entry, tmpl, _ji, _ws in bp_rows:
        if blueprint_entry_matches(entry, tmpl, day):
            await SyncService.write_sync_change(
                session=session,
                employee_id=employee_id,
                entity_type="SCHEDULE_ITEM",
                entity_id=str(_blueprint_item_id(entry.id, day)),
                entity_version=2,
                op="DELETE",
                payload=None,
                priority=priority,
            )


async def handle_scheduled_work_removed(event: ScheduledWorkRemoved, session: AsyncSession) -> None:
    """Rows deleted from the plan: tell each phone to drop the schedule item (op DELETE)."""
    for employee_id, scheduled_work_id, version in event.items:
        await SyncService.write_sync_change(
            session=session,
            employee_id=employee_id,
            entity_type="SCHEDULE_ITEM",
            entity_id=str(scheduled_work_id),
            entity_version=version + 1,
            op="DELETE",
            payload=None,
            priority=0,
        )


async def handle_scheduled_work_changed(event: ScheduledWorkChanged, session: AsyncSession) -> None:
    """When schedule items change, record delta changes and update DayPlan."""
    now = datetime.now(UTC)
    today = now.date()
    window_end = today + timedelta(days=30)
    # Dates whose DAY_PLAN is re-sent, resolved once for all workers after the loop.
    plan_dates: dict[UUID, set[date]] = defaultdict(set)

    for emp_id in event.employee_ids:
        # Query active scheduled work for this worker in the window
        sw_query = (
            select(ScheduledWork, JobItem, Worksite)
            .join(JobItem, ScheduledWork.job_item_id == JobItem.id)
            .join(Worksite, ScheduledWork.worksite_id == Worksite.id)
            .where(
                ScheduledWork.employee_id == emp_id,
                ScheduledWork.work_date >= today,
                ScheduledWork.work_date <= window_end,
            )
        )
        all_rows = (await session.execute(sw_query)).all()
        covered_dates = {sw.work_date for sw, _, _ in all_rows}
        # Targeted (the roster materialiser): send only the rows that changed.
        targeted = event.scheduled_work_ids is not None
        wanted = set(event.scheduled_work_ids or [])
        rows = [r for r in all_rows if not targeted or r[0].id in wanted]
        changed_dates = {sw.work_date for sw, _, _ in rows}

        for sw, ji, ws in rows:
            is_urgent = (sw.work_date - today).days <= 1
            priority = 1 if is_urgent else 0

            # Job summary
            item_summary = JobItemSummary(
                staff_grade_description=ji.staff_grade_description,
                deployment_type=ji.deployment_type or "PERMANENT",
                required_staff_count=ji.required_staff_count or 1,
                hours_per_occurrence_per_staff=float(ji.hours_per_occurrence_per_staff or 9.0),
            )

            op = "DELETE" if sw.status == "CANCELLED" else "UPSERT"
            sch_payload = ScheduleItemPayload(
                scheduled_work_id=sw.id,
                work_date=sw.work_date.isoformat(),
                sequence=sw.sequence,
                assigned_hours=float(sw.assigned_hours or 0.0),
                status=sw.status,
                job_id=sw.worksite_id,
                job_item_id=sw.job_item_id,
                sub_item_code=ji.sub_item_code,
                occurrence_id=sw.occurrence_id,
                job_item_summary=item_summary,
                source=sw.source or "PLANNED",
                is_reassignment=bool(sw.reassignment_request_id is not None),
            )

            await SyncService.write_sync_change(
                session=session,
                employee_id=emp_id,
                entity_type="SCHEDULE_ITEM",
                entity_id=str(sw.id),
                entity_version=sw.version or 1,
                op=op,
                payload=sch_payload.model_dump(mode="json") if op == "UPSERT" else None,
                priority=priority,
            )

            # Also ensure JOB entity is synced
            boundary_geojson = _geometry_to_geojson(ws.boundary)
            circle = compute_geofence_circle(boundary_geojson, extra_radius_m=300.0)
            job_payload = JobPayload(
                job_id=ws.id,
                job_number=ws.job_number,
                job_name=ws.job_name,
                boundary=boundary_geojson,
                geofence_circle=GeofenceCircle(**circle) if circle else None,
                boundary_missing=(boundary_geojson is None),
            )
            await SyncService.write_sync_change(
                session=session,
                employee_id=emp_id,
                entity_type="JOB",
                entity_id=str(ws.id),
                entity_version=ws.version or 1,
                op="UPSERT",
                payload=job_payload.model_dump(mode="json"),
                priority=priority,
            )

            plan_dates[emp_id].add(sw.work_date)

        # Also merge Base Blueprint entries for dates without an operational shift
        bp_query = (
            select(BaseRosterEntry, BaseRosterTemplate, JobItem, Worksite)
            .join(BaseRosterTemplate, BaseRosterEntry.template_id == BaseRosterTemplate.id)
            .join(JobItem, BaseRosterTemplate.job_item_id == JobItem.id)
            .join(Worksite, JobItem.worksite_id == Worksite.id)
            .where(
                BaseRosterEntry.employee_id == emp_id,
                BaseRosterTemplate.is_active.is_(True),
                JobItem.is_active.is_(True),
                Worksite.is_active.is_(True),
            )
        )
        bp_rows = (await session.execute(bp_query)).all()

        cur_check = today
        while cur_check <= window_end:
            if cur_check in covered_dates:
                # A real row now holds this day: retract template items sent before it existed.
                if not targeted or cur_check in changed_dates:
                    await _retract_blueprint_items(session, emp_id, bp_rows, cur_check, today)
            elif not targeted:
                for entry, tmpl, ji, ws in bp_rows:
                    if blueprint_entry_matches(entry, tmpl, cur_check):
                        bp_item_id = _blueprint_item_id(entry.id, cur_check)
                        is_urgent = (cur_check - today).days <= 1
                        priority = 1 if is_urgent else 0

                        item_summary = JobItemSummary(
                            staff_grade_description=ji.staff_grade_description,
                            deployment_type=ji.deployment_type or "PERMANENT",
                            required_staff_count=ji.required_staff_count or 1,
                            hours_per_occurrence_per_staff=float(
                                ji.hours_per_occurrence_per_staff or 9.0
                            ),
                        )
                        sch_payload = ScheduleItemPayload(
                            scheduled_work_id=bp_item_id,
                            work_date=cur_check.isoformat(),
                            sequence=entry.sequence or 1,
                            assigned_hours=float(entry.assigned_hours or 0.0),
                            status="ACTIVE",
                            job_id=ws.id,
                            job_item_id=ji.id,
                            sub_item_code=ji.sub_item_code,
                            occurrence_id=None,
                            job_item_summary=item_summary,
                            source="PLANNED",
                            is_reassignment=False,
                        )
                        await SyncService.write_sync_change(
                            session=session,
                            employee_id=emp_id,
                            entity_type="SCHEDULE_ITEM",
                            entity_id=str(bp_item_id),
                            entity_version=1,
                            op="UPSERT",
                            payload=sch_payload.model_dump(mode="json"),
                            priority=priority,
                        )

                        boundary_geojson = _geometry_to_geojson(ws.boundary)
                        circle = compute_geofence_circle(boundary_geojson, extra_radius_m=300.0)
                        job_payload = JobPayload(
                            job_id=ws.id,
                            job_number=ws.job_number,
                            job_name=ws.job_name,
                            boundary=boundary_geojson,
                            geofence_circle=GeofenceCircle(**circle) if circle else None,
                            boundary_missing=(boundary_geojson is None),
                        )
                        await SyncService.write_sync_change(
                            session=session,
                            employee_id=emp_id,
                            entity_type="JOB",
                            entity_id=str(ws.id),
                            entity_version=ws.version or 1,
                            op="UPSERT",
                            payload=job_payload.model_dump(mode="json"),
                            priority=priority,
                        )

                        plan_dates[emp_id].add(cur_check)
            cur_check += timedelta(days=1)

    await _write_day_plans(session, plan_dates, today)


async def _write_day_plans(
    session: AsyncSession,
    plan_dates: dict[UUID, set[date]],
    today: date,
    *,
    working_only: bool = False,
) -> None:
    """Send each worker the DAY_PLAN of the given dates, resolved like the snapshot does
    (``working_only``: skip the days that resolve to anything but WORKING)."""
    wanted = {e: {d for d in ds if in_sync_window(d, today)} for e, ds in plan_dates.items()}
    wanted = {e: ds for e, ds in wanted.items() if ds}
    if not wanted:
        return
    employees = list(
        (await session.execute(select(Employee).where(Employee.id.in_(list(wanted)))))
        .scalars()
        .all()
    )
    plans = await resolve_day_plans(session, employees, {d for ds in wanted.values() for d in ds})
    for emp in employees:
        for d in sorted(wanted[emp.id]):
            if working_only and plans[(emp.id, d)].status != "WORKING":
                continue
            await SyncService.write_sync_change(
                session=session,
                employee_id=emp.id,
                entity_type="DAY_PLAN",
                entity_id=d.isoformat(),
                entity_version=1,
                op="UPSERT",
                payload=plans[(emp.id, d)].model_dump(mode="json"),
                priority=1 if (d - today).days <= 1 else 0,
            )


async def handle_employee_country_changed(
    event: EmployeeCountryChanged, session: AsyncSession
) -> None:
    """A worker moved to another country (DEC-86): re-send every DAY_PLAN of the sync window,
    resolved with the new country's holidays and time rules (the profile goes with
    EmployeeProfileChanged)."""
    if not event.employee_id:
        return
    today = datetime.now(UTC).date()
    days = {today + timedelta(days=i) for i in range(SYNC_WINDOW_DAYS + 1)}
    await _write_day_plans(session, {event.employee_id: days}, today)


async def handle_holiday_changed(event: HolidayChanged, session: AsyncSession) -> None:
    """A public holiday was added, moved or removed: re-send the DAY_PLAN of each changed date
    to every active worker of the country (owner, 30 Nov 2026, O6).

    Each date is resolved like the snapshot does (``fw.modules.sync.day_plans``): an added
    holiday gives SKIPPED / PUBLIC_HOLIDAY (approved leave still wins); a removed one gives the
    day back as WORKING, OFF or FREE, so nobody is marked off by a holiday that no longer exists.
    Dates outside the sync window (today .. today + 30) are left to the snapshot.
    """
    today = datetime.now(UTC).date()
    dates = {d for d in (event.dates or [event.holiday_date]) if isinstance(d, date)}
    dates = {d for d in dates if in_sync_window(d, today)}
    if not dates:
        return
    emp_ids = (
        (
            await session.execute(
                select(Employee.id).where(
                    Employee.country == event.country,
                    Employee.is_active.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    await _write_day_plans(session, {e: set(dates) for e in emp_ids}, today)


async def handle_time_rule_changed(event: TimeRuleChanged, session: AsyncSession) -> None:
    """A time rule changed: re-send the working DAY_PLANs it can touch (owner, 30 Nov 2026).

    Workers: the rule's scope (the employee; workers scheduled at one of a Worksites rule's
    sites; drivers; or everyone), in its country or all countries (DEC-71). Dates:
    the rule's range inside the sync window (today .. today + 30). Each plan is resolved like
    the snapshot (``fw.modules.sync.day_plans``); only working days are sent, because only they
    carry planned times. Leave, weekly off and holiday days do not depend on time rules.
    """
    today = datetime.now(UTC).date()
    start = event.start_date if isinstance(event.start_date, date) else today
    end = event.end_date if isinstance(event.end_date, date) else today + timedelta(days=30)
    dates = (
        {
            start + timedelta(days=n)
            for n in range((end - start).days + 1)
            if in_sync_window(start + timedelta(days=n), today)
        }
        if start <= end
        else set()
    )
    if not dates:
        return
    stmt = select(Employee.id).where(Employee.is_active.is_(True))
    if event.country:
        stmt = stmt.where(Employee.country == event.country)
    scope = (event.scope_type or "COMPANY").upper()
    if scope == "EMPLOYEE":
        if event.scope_employee_id is None:
            return
        stmt = stmt.where(Employee.id == event.scope_employee_id)
    elif scope == "WORKSITES":
        # Workers scheduled at one of the rule's sites on those dates, or with a Base Planner
        # entry there (the day plan falls back to the blueprint on dates without a row).
        sites = list(event.worksite_ids or [])
        if not sites:
            return
        stmt = stmt.where(
            or_(
                Employee.id.in_(
                    select(ScheduledWork.employee_id).where(
                        ScheduledWork.worksite_id.in_(sites),
                        ScheduledWork.work_date.in_(sorted(dates)),
                    )
                ),
                Employee.id.in_(
                    select(BaseRosterEntry.employee_id)
                    .join(BaseRosterTemplate, BaseRosterEntry.template_id == BaseRosterTemplate.id)
                    .join(JobItem, BaseRosterTemplate.job_item_id == JobItem.id)
                    .where(JobItem.worksite_id.in_(sites))
                ),
            )
        )
    elif scope == "DRIVERS":
        stmt = stmt.where(Employee.is_driver.is_(True))
    emp_ids = (await session.execute(stmt)).scalars().all()
    await _write_day_plans(session, {e: set(dates) for e in emp_ids}, today, working_only=True)


async def handle_worksite_boundary_changed(
    event: WorksiteBoundaryChanged, session: AsyncSession
) -> None:
    """Fan-out worksite boundary updates to all scheduled workers."""
    if not event.worksite_id:
        return

    now = datetime.now(UTC)
    today = now.date()
    window_end = today + timedelta(days=30)

    # Find worksite with boundary GeoJSON explicitly loaded
    ws_query = select(
        Worksite,
        ST_AsGeoJSON(Worksite.boundary).label("boundary_geojson"),
    ).where(Worksite.id == event.worksite_id)
    ws_res = await session.execute(ws_query)
    ws_row = ws_res.first()
    if not ws_row:
        return
    ws, boundary_json_str = ws_row
    boundary_geojson = json.loads(boundary_json_str) if boundary_json_str else None

    circle = compute_geofence_circle(boundary_geojson, extra_radius_m=300.0)
    job_payload = JobPayload(
        job_id=ws.id,
        job_number=ws.job_number,
        job_name=ws.job_name,
        boundary=boundary_geojson,
        geofence_circle=GeofenceCircle(**circle) if circle else None,
        boundary_missing=(boundary_geojson is None),
    )

    # Find affected workers scheduled at this site in the next 30 days
    workers_query = (
        select(ScheduledWork.employee_id)
        .where(
            ScheduledWork.worksite_id == event.worksite_id,
            ScheduledWork.work_date >= today,
            ScheduledWork.work_date <= window_end,
            ScheduledWork.status == "ACTIVE",
        )
        .distinct()
    )
    w_res = await session.execute(workers_query)
    employee_ids = list(w_res.scalars().all())

    for emp_id in employee_ids:
        await SyncService.write_sync_change(
            session=session,
            employee_id=emp_id,
            entity_type="JOB",
            entity_id=str(ws.id),
            entity_version=ws.version or 1,
            op="UPSERT",
            payload=job_payload.model_dump(mode="json"),
            priority=1,
        )


async def handle_leave_approved(event: LeaveApprovedEvent, session: AsyncSession) -> None:
    """When leave is approved, update DAY_PLAN for the worker."""
    cur = event.date_from
    today = datetime.now(UTC).date()
    while cur <= event.date_to:
        day_str = cur.isoformat()
        is_urgent = (cur - today).days <= 1
        day_payload = DayPlanPayload(
            work_date=day_str,
            status="LEAVE",
            marker=None,
            planned=None,
            standard_hours=8,
            alarm_time=None,
        )
        await SyncService.write_sync_change(
            session=session,
            employee_id=event.employee_id,
            entity_type="DAY_PLAN",
            entity_id=day_str,
            entity_version=1,
            op="UPSERT",
            payload=day_payload.model_dump(mode="json"),
            priority=1 if is_urgent else 0,
        )
        cur += timedelta(days=1)


async def handle_employee_profile_changed(
    event: EmployeeProfileChanged, session: AsyncSession
) -> None:
    """When a worker profile, accommodation, or supervisor changes, write sync changes."""
    if not event.employee_id:
        return

    employee = await session.get(Employee, event.employee_id)
    if not employee or not employee.is_active:
        return

    # Query supervisor
    rep_query = (
        select(Employee)
        .join(EmployeeReportingLine, EmployeeReportingLine.manager_id == Employee.id)
        .where(
            EmployeeReportingLine.employee_id == employee.id,
            EmployeeReportingLine.relationship == "SUPERVISOR",
            EmployeeReportingLine.is_active == True,  # noqa: E712
        )
    )
    rep_res = await session.execute(rep_query)
    supervisor_emp = rep_res.scalar_one_or_none()
    supervisor_payload = None
    if supervisor_emp:
        supervisor_payload = ProfileSupervisor(
            name=supervisor_emp.name,
            phone=supervisor_emp.phone,
        )

    profile_payload = ProfilePayload(
        employee_id=employee.id,
        tally_id=employee.tally_id,
        name=employee.name,
        phone=employee.phone,
        email=employee.email,
        role=employee.role or "WORKER",
        staff_grade_description=employee.staff_grade_description,
        weekly_off_day=employee.weekly_off_day or "FRIDAY",
        is_driver=employee.is_driver or False,
        supervisor=supervisor_payload,
        accommodation_id=employee.accommodation_id,
    )

    await SyncService.write_sync_change(
        session=session,
        employee_id=employee.id,
        entity_type="PROFILE",
        entity_id=str(employee.id),
        entity_version=employee.version or 1,
        op="UPSERT",
        payload=profile_payload.model_dump(mode="json"),
        priority=1,
    )

    # If accommodation is assigned, sync accommodation details and polygon
    if employee.accommodation_id:
        acc = await session.get(Accommodation, employee.accommodation_id)
        if acc:
            boundary_geojson = _geometry_to_geojson(acc.boundary)
            circle = compute_geofence_circle(boundary_geojson, extra_radius_m=300.0)
            acc_payload = AccommodationPayload(
                accommodation_id=acc.id,
                name=acc.name,
                address=acc.address,
                boundary=boundary_geojson,
                geofence_circle=GeofenceCircle(**circle) if circle else None,
            )
            await SyncService.write_sync_change(
                session=session,
                employee_id=employee.id,
                entity_type="ACCOMMODATION",
                entity_id=str(acc.id),
                entity_version=acc.version or 1,
                op="UPSERT",
                payload=acc_payload.model_dump(mode="json"),
                priority=1,
            )


async def handle_accommodation_boundary_changed(
    event: AccommodationBoundaryChanged, session: AsyncSession
) -> None:
    """When an accommodation camp boundary is updated, fan-out to all assigned workers."""
    if not event.accommodation_id:
        return

    query = select(
        Accommodation,
        ST_AsGeoJSON(Accommodation.boundary).label("boundary_geojson"),
    ).where(Accommodation.id == event.accommodation_id)
    res = await session.execute(query)
    row = res.first()
    if not row:
        return

    acc, boundary_json_str = row
    boundary_geojson = json.loads(boundary_json_str) if boundary_json_str else None
    circle = compute_geofence_circle(boundary_geojson, extra_radius_m=300.0)
    acc_payload = AccommodationPayload(
        accommodation_id=acc.id,
        name=acc.name,
        address=acc.address,
        boundary=boundary_geojson,
        geofence_circle=GeofenceCircle(**circle) if circle else None,
    )

    # Find all active workers living at this accommodation
    w_query = select(Employee.id).where(
        Employee.accommodation_id == event.accommodation_id,
        Employee.is_active == True,  # noqa: E712
    )
    res = await session.execute(w_query)
    employee_ids = list(res.scalars().all())

    for emp_id in employee_ids:
        await SyncService.write_sync_change(
            session=session,
            employee_id=emp_id,
            entity_type="ACCOMMODATION",
            entity_id=str(acc.id),
            entity_version=acc.version or 1,
            op="UPSERT",
            payload=acc_payload.model_dump(mode="json"),
            priority=1,
        )


_registered = False


async def handle_consent_policy_published(
    event: ConsentPolicyPublished, session: AsyncSession
) -> None:
    """Send the new SETTINGS (with ``location_policy_version``) to every worker with a bound
    phone, so the app shows the new notice and asks for acceptance (contract §5.1, MOB-3).
    Workers without a phone get it with their first snapshot."""
    employees = (
        (
            await session.execute(
                select(Employee)
                .join(RegisteredDevice, RegisteredDevice.employee_id == Employee.id)
                .where(Employee.is_active.is_(True), RegisteredDevice.is_active.is_(True))
            )
        )
        .scalars()
        .unique()
        .all()
    )
    by_country: dict[str, Any] = {}  # SETTINGS depend only on the worker's country
    for emp in employees:
        payload = by_country.get(emp.country)
        if payload is None:
            payload = await SyncService.build_settings_payload(session, emp)
            by_country[emp.country] = payload
        await SyncService.write_sync_change(
            session=session,
            employee_id=emp.id,
            entity_type="SETTINGS",
            entity_id="self",
            entity_version=payload.location_policy_version,
            op="UPSERT",
            payload=payload.model_dump(mode="json"),
            priority=1,
        )
    logger.info(
        "consent_policy_settings_sent",
        version=event.version,
        language=event.language,
        workers=len(employees),
    )


def register_sync_listeners() -> None:
    """Register all domain-event subscribers on the global event bus."""
    global _registered
    if _registered:
        return
    _registered = True
    event_bus.subscribe_sync(ScheduledWorkChanged, handle_scheduled_work_changed)
    event_bus.subscribe_sync(ScheduledWorkRemoved, handle_scheduled_work_removed)
    event_bus.subscribe_sync(HolidayChanged, handle_holiday_changed)
    event_bus.subscribe_sync(TimeRuleChanged, handle_time_rule_changed)
    event_bus.subscribe_sync(WorksiteBoundaryChanged, handle_worksite_boundary_changed)
    event_bus.subscribe_sync(LeaveApprovedEvent, handle_leave_approved)
    event_bus.subscribe_sync(EmployeeProfileChanged, handle_employee_profile_changed)
    event_bus.subscribe_sync(EmployeeCountryChanged, handle_employee_country_changed)
    event_bus.subscribe_sync(AccommodationBoundaryChanged, handle_accommodation_boundary_changed)
    event_bus.subscribe_sync(ConsentPolicyPublished, handle_consent_policy_published)
