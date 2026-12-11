"""Handler for Employee Movement Report."""

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import local_clock, zone_city
from fw.core.progress import fetch_rows_in_parts, yield_every
from fw.modules.attendance.models import SiteVisit, TrackingGap
from fw.modules.jobs.models import Worksite
from fw.modules.org import CountryTimeline, row_country_on
from fw.modules.org.models import Accommodation, Employee
from fw.modules.reports.schemas import ReportFilterParams
from fw.modules.scheduling import AccessScope


async def fetch_employee_movement(
    session: AsyncSession,
    filters: ReportFilterParams,
    scope: AccessScope | None,
) -> list[dict[str, Any]]:
    """Reconstruct daily chronological movement trail for workers."""
    # Only the columns the trail shows (Batch 9 step 4): no ORM rows, and no Worksite load
    # (which would also load each site's job items).
    visit_stmt = select(
        SiteVisit.employee_id,
        SiteVisit.work_date,
        SiteVisit.worksite_id,
        SiteVisit.accommodation_id,
        SiteVisit.place_type,
        SiteVisit.entry_at,
        SiteVisit.exit_at,
        SiteVisit.duration_minutes,
        SiteVisit.exit_inferred,
    ).order_by(SiteVisit.work_date.asc(), SiteVisit.entry_at.asc())
    visit_conds = []
    # DEC-57 site-day rule: employee-days scheduled on my worksites (+ crew for Supt/Eng)
    visit_conds_scope = (
        scope.operations_clause(SiteVisit.employee_id, SiteVisit.work_date) if scope else None
    )
    if visit_conds_scope is not None:
        visit_conds.append(visit_conds_scope)
    if filters.employee_id:
        visit_conds.append(SiteVisit.employee_id == filters.employee_id)
    if filters.date_from:
        visit_conds.append(SiteVisit.work_date >= filters.date_from)
    if filters.date_to:
        visit_conds.append(SiteVisit.work_date <= filters.date_to)
    # The worker's country on each day: a later move doesn't change it (DEC-86).
    if filters.country:
        visit_conds.append(
            row_country_on(SiteVisit.employee_id, SiteVisit.work_date) == filters.country
        )

    if visit_conds:
        visit_stmt = visit_stmt.where(and_(*visit_conds))

    visits = await fetch_rows_in_parts(session, visit_stmt)

    # The gap's own start and end (was: when its row was written).
    gap_stmt = select(
        TrackingGap.employee_id,
        TrackingGap.work_date,
        TrackingGap.started_at,
        TrackingGap.ended_at,
        TrackingGap.duration_minutes,
    ).order_by(TrackingGap.work_date.asc())
    gap_conds = []
    # DEC-57 site-day rule: employee-days scheduled on my worksites (+ crew for Supt/Eng)
    gap_conds_scope = (
        scope.operations_clause(TrackingGap.employee_id, TrackingGap.work_date) if scope else None
    )
    if gap_conds_scope is not None:
        gap_conds.append(gap_conds_scope)
    if filters.employee_id:
        gap_conds.append(TrackingGap.employee_id == filters.employee_id)
    if filters.date_from:
        gap_conds.append(TrackingGap.work_date >= filters.date_from)
    if filters.date_to:
        gap_conds.append(TrackingGap.work_date <= filters.date_to)
    if filters.country:
        gap_conds.append(
            row_country_on(TrackingGap.employee_id, TrackingGap.work_date) == filters.country
        )

    if gap_conds:
        gap_stmt = gap_stmt.where(and_(*gap_conds))

    gaps = await fetch_rows_in_parts(session, gap_stmt)

    emp_ids = {v.employee_id for v in visits} | {g.employee_id for g in gaps}
    emp_map: dict[UUID, Any] = {}
    if emp_ids:
        eres = await session.execute(
            select(Employee.id, Employee.tally_id, Employee.name, Employee.country).where(
                Employee.id.in_(emp_ids)
            )
        )
        emp_map = {e.id: e for e in eres.all()}

    site_ids = {v.worksite_id for v in visits if v.worksite_id}
    site_map: dict[UUID, Any] = {}
    if site_ids:
        sres = await session.execute(
            select(Worksite.id, Worksite.job_number, Worksite.job_name).where(
                Worksite.id.in_(site_ids)
            )
        )
        site_map = {s.id: s for s in sres.all()}

    acc_ids = {v.accommodation_id for v in visits if v.accommodation_id}
    acc_map: dict[UUID, Any] = {}
    if acc_ids:
        ares = await session.execute(
            select(Accommodation.id, Accommodation.name).where(Accommodation.id.in_(acc_ids))
        )
        acc_map = {a.id: a for a in ares.all()}

    day_events: dict[tuple[UUID, date], list[dict[str, Any]]] = {}

    # Times in the employee's own country time (client feedback, 11 Dec 2026).
    timeline = await CountryTimeline.load(session, emp_ids)

    def country_of(emp_id: UUID, day: date) -> str | None:
        emp = emp_map.get(emp_id)
        return timeline.on(emp_id, emp.country, day) if emp else None

    for v_no, v in enumerate(visits):
        await yield_every(v_no)
        key = (v.employee_id, v.work_date)
        if key not in day_events:
            day_events[key] = []

        place_name = "Unknown"
        if v.place_type == "SITE" and v.worksite_id and v.worksite_id in site_map:
            ws = site_map[v.worksite_id]
            place_name = f"{ws.job_number} - {ws.job_name}"
        elif (
            v.place_type == "ACCOMMODATION" and v.accommodation_id and v.accommodation_id in acc_map
        ):
            place_name = acc_map[v.accommodation_id].name
        elif v.place_type == "ACCOMMODATION":
            place_name = "Accommodation"

        day_events[key].append(
            {
                "timestamp": v.entry_at,
                "segment_type": v.place_type,
                "location_name": place_name,
                "start_time": local_clock(
                    v.entry_at, country_of(v.employee_id, v.work_date), "%H:%M:%S"
                ),
                "end_time": local_clock(
                    v.exit_at, country_of(v.employee_id, v.work_date), "%H:%M:%S"
                )
                or "-",
                "duration_minutes": v.duration_minutes,
                "observation_type": "INFERRED" if v.exit_inferred else "OBSERVED",
                "unaccounted_minutes": 0,
            }
        )

    for g in gaps:
        key = (g.employee_id, g.work_date)
        if key not in day_events:
            day_events[key] = []
        day_events[key].append(
            {
                "timestamp": g.started_at,
                "segment_type": "TRACKING_GAP",
                "location_name": "Location Disabled / Gap",
                "start_time": local_clock(
                    g.started_at, country_of(g.employee_id, g.work_date), "%H:%M:%S"
                ),
                "end_time": local_clock(
                    g.ended_at, country_of(g.employee_id, g.work_date), "%H:%M:%S"
                )
                or "-",
                "duration_minutes": g.duration_minutes,
                "observation_type": "OBSERVED",
                "unaccounted_minutes": g.duration_minutes,
            }
        )

    rows: list[dict[str, Any]] = []
    for (emp_id, w_date), evts in sorted(day_events.items(), key=lambda x: (x[0][1], str(x[0][0]))):
        emp = emp_map.get(emp_id)
        evts.sort(key=lambda x: x["timestamp"])
        await yield_every(len(rows), 1000, 0)
        for seq, e in enumerate(evts, start=1):
            rows.append(
                {
                    "worker_id": emp.tally_id if emp else "",
                    "worker_name": emp.name if emp else "",
                    "work_date": w_date,
                    "time_zone": zone_city(country_of(emp_id, w_date)),
                    "seq": seq,
                    "segment_type": e["segment_type"],
                    "location_name": e["location_name"],
                    "start_time": e["start_time"],
                    "end_time": e["end_time"],
                    "duration_minutes": e["duration_minutes"],
                    "observation_type": e["observation_type"],
                    "unaccounted_minutes": e["unaccounted_minutes"],
                }
            )

    return rows
