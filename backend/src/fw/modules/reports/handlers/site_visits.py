"""Handler for Site Visit Report."""

from typing import Any
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import local_clock, zone_city
from fw.core.progress import fetch_rows_in_parts, yield_every
from fw.modules.attendance.models import SiteVisit
from fw.modules.jobs.models import Worksite
from fw.modules.org import CountryTimeline, row_country_on
from fw.modules.org.models import Employee
from fw.modules.reports.schemas import ReportFilterParams
from fw.modules.scheduling import AccessScope


async def fetch_site_visits(
    session: AsyncSession,
    filters: ReportFilterParams,
    scope: AccessScope | None,
) -> list[dict[str, Any]]:
    """Query verified site visits grouped by worker."""
    # Only the columns the report shows (Batch 9 step 4); no Worksite ORM load.
    stmt = (
        select(
            SiteVisit.employee_id,
            SiteVisit.work_date,
            SiteVisit.worksite_id,
            SiteVisit.entry_at,
            SiteVisit.exit_at,
            SiteVisit.duration_minutes,
            SiteVisit.exit_inferred,
            SiteVisit.counts_as_completed,
            SiteVisit.flags,
        )
        .where(SiteVisit.place_type == "SITE")
        .order_by(SiteVisit.work_date.desc(), SiteVisit.entry_at.desc())
    )

    conditions = []
    # DEC-57 site-day rule: employee-days scheduled on my worksites (+ crew for Supt/Eng)
    conditions_scope = (
        scope.operations_clause(SiteVisit.employee_id, SiteVisit.work_date) if scope else None
    )
    if conditions_scope is not None:
        conditions.append(conditions_scope)
    if filters.employee_id:
        conditions.append(SiteVisit.employee_id == filters.employee_id)
    if filters.worksite_id:
        conditions.append(SiteVisit.worksite_id == filters.worksite_id)
    if filters.date_from:
        conditions.append(SiteVisit.work_date >= filters.date_from)
    if filters.date_to:
        conditions.append(SiteVisit.work_date <= filters.date_to)
    if filters.country:
        # The worker's country on the visit's day: a later move doesn't change it (DEC-86).
        conditions.append(
            row_country_on(SiteVisit.employee_id, SiteVisit.work_date) == filters.country
        )

    if conditions:
        stmt = stmt.where(and_(*conditions))

    visits = await fetch_rows_in_parts(session, stmt)

    emp_ids = {v.employee_id for v in visits}
    emp_map: dict[UUID, Any] = {}
    if emp_ids:
        eres = await session.execute(
            select(Employee.id, Employee.tally_id, Employee.name, Employee.country).where(
                Employee.id.in_(emp_ids)
            )
        )
        emp_map = {e.id: e for e in eres.all()}
    timeline = await CountryTimeline.load(session, emp_ids)

    site_ids = {v.worksite_id for v in visits if v.worksite_id}
    site_map: dict[UUID, Any] = {}
    if site_ids:
        sres = await session.execute(
            select(Worksite.id, Worksite.job_number, Worksite.job_name).where(
                Worksite.id.in_(site_ids)
            )
        )
        site_map = {s.id: s for s in sres.all()}

    rows: list[dict[str, Any]] = []
    for v_no, v in enumerate(visits):
        await yield_every(v_no)
        emp = emp_map.get(v.employee_id)
        ws = site_map.get(v.worksite_id) if v.worksite_id else None
        # In the employee's own country time (client feedback, 11 Dec 2026).
        country = timeline.on(v.employee_id, emp.country, v.work_date) if emp else None

        rows.append(
            {
                "worker_id": emp.tally_id if emp else "",
                "worker_name": emp.name if emp else "",
                "work_date": v.work_date,
                "time_zone": zone_city(country),
                "worksite_code": ws.job_number if ws else "",
                "worksite_name": ws.job_name if ws else "Unknown Site",
                "job_item_name": "Scheduled Task",
                "scheduled_hours": 8.0,
                "entry_time": local_clock(v.entry_at, country, "%H:%M:%S"),
                "exit_time": local_clock(v.exit_at, country, "%H:%M:%S") or "-",
                "time_spent_minutes": v.duration_minutes,
                "exit_tag": "INFERRED" if v.exit_inferred else "OBSERVED",
                "counted_as_completed": "YES" if v.counts_as_completed else "NO",
                "flags": ", ".join(v.flags) if v.flags else "",
            }
        )

    rows.sort(key=lambda r: (r["worker_name"], str(r["work_date"])))
    return rows
