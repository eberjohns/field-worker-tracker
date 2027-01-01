"""Live map streaming and position polling API endpoints."""

import asyncio
import json
from datetime import UTC, datetime, time, timedelta
from datetime import date as date_type
from typing import Any
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from geoalchemy2.functions import ST_AsGeoJSON
from pydantic import BaseModel
from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import get_country_timezone, site_countries, site_today
from fw.core.db import async_session_factory, get_db
from fw.core.errors import AppError
from fw.modules.events import (
    EventsService,
    LivePositionsResponse,
    MobileEventLog,
    StreamTicketResponse,
)
from fw.modules.events.live_publisher import (
    live_position_broadcaster,
    stream_ticket_manager,
)
from fw.modules.identity import User, get_current_user
from fw.modules.jobs import Worksite
from fw.modules.org import Accommodation, Employee, Group, Zone
from fw.modules.scheduling import AccessScope, unmaterialised_template_slots
from fw.modules.scheduling.models import ScheduledWork
from fw.modules.scheduling.scope import SITE_WORK_STATUSES

logger = structlog.get_logger(__name__)


def _site_days() -> dict[str, date_type]:
    """Each country's site date now (one server for every country, DEC-74; audit 2026-12-09 L2):
    they differ for an hour a day (UTC+4 and UTC+3)."""
    return {c: site_today(c) for c in site_countries()}


async def _operations_ids_today(session: AsyncSession, scope: AccessScope) -> set[UUID]:
    """The DEC-57 site-day rule on today, for each country's today."""
    ids: set[UUID] = set()
    for day in sorted(set(_site_days().values())):
        ids |= await scope.operations_ids_on(session, day) or set()
    return ids


async def _employee_country(session: AsyncSession, employee_id: UUID) -> str | None:
    """The worker's country (time zones fall back to the default country's when unknown)."""
    return await session.scalar(select(Employee.country).where(Employee.id == employee_id))


router = APIRouter(prefix="/live", tags=["live"])


@router.post("/stream-ticket", response_model=StreamTicketResponse)
async def generate_stream_ticket(
    current_user: User = Depends(get_current_user),
) -> StreamTicketResponse:
    """Generate a 30-second one-time ticket to authenticate an EventSource connection."""
    ticket = await stream_ticket_manager.create_ticket(
        user_id=current_user.id,
        role=current_user.role,
        employee_id=current_user.employee_id,
    )
    return StreamTicketResponse(ticket=ticket, expires_in_seconds=30)


@router.get("/stream")
async def live_position_stream(
    request: Request,
    ticket: str = Query(..., description="One-time 30s ticket from /live/stream-ticket"),
) -> StreamingResponse:
    """Server-Sent Events endpoint streaming real-time position updates and state changes."""
    ticket_data = await stream_ticket_manager.consume_ticket(ticket)
    if not ticket_data:
        raise AppError(
            code="INVALID_TICKET",
            message="Stream ticket is invalid or expired",
            status_code=401,
        )

    user_id = ticket_data["user_id"]
    role = ticket_data["role"]
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    # Determine reporting scope and audit log stream access
    scoped_ids: set[UUID] | None = None
    async with async_session_factory() as session:
        # Fetch user
        user = await session.get(User, user_id)
        if user and role != "ADMIN":
            # DEC-57 site-day rule for today; the set is fixed for the life of the stream.
            scope = await AccessScope.resolve(session, user)
            scoped_ids = await _operations_ids_today(session, scope)
        elif not user:
            scoped_ids = set()

        await EventsService.log_live_access(
            session=session,
            user_id=user_id,
            access_type="STREAM",
            filters={"role": role, "stream": True},
            client_ip=client_ip,
            user_agent=user_agent,
        )
        await session.commit()

    subscriber_id = f"{user_id}_{datetime.now(UTC).timestamp()}"
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    await live_position_broadcaster.register_subscriber(
        subscriber_id=subscriber_id,
        queue=queue,
        scoped_employee_ids=scoped_ids,
        is_admin=(role == "ADMIN"),
    )

    async def event_generator():
        try:
            # Initial connection acknowledgement
            yield f"event: ready\ndata: {json.dumps({'status': 'connected', 'as_of': datetime.now(UTC).isoformat()})}\n\n"

            while True:
                if await request.is_disconnected():
                    break
                try:
                    # Wait up to 20 seconds for an update, then send heartbeat
                    item = await asyncio.wait_for(queue.get(), timeout=20.0)
                    ev_type = item.get("type", "message")
                    data_str = json.dumps(item.get("data", {}))
                    yield f"event: {ev_type}\ndata: {data_str}\n\n"
                except TimeoutError:
                    # 20-second heartbeat per architecture specification
                    yield f": heartbeat {datetime.now(UTC).isoformat()}\n\n"
        finally:
            await live_position_broadcaster.unregister_subscriber(subscriber_id)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/positions", response_model=LivePositionsResponse)
async def get_live_positions(
    request: Request,
    supervisor_id: UUID | None = Query(None, description="Filter by supervisor"),
    group_id: UUID | None = Query(None, description="Filter by group"),
    state: str | None = Query(
        None, description="Filter by live state (ACTIVE, OFFLINE, NOT_SCHEDULED)"
    ),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> LivePositionsResponse:
    """Get last known verified positions of in-scope workers with calculated live state."""
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    # 1. Audit log polling view
    await EventsService.log_live_access(
        session=session,
        user_id=current_user.id,
        access_type="POLL",
        filters={
            "supervisor_id": str(supervisor_id) if supervisor_id else None,
            "group_id": str(group_id) if group_id else None,
            "state": state,
        },
        client_ip=client_ip,
        user_agent=user_agent,
    )

    # 2. Scope resolution
    scoped_ids: set[UUID] | None = None
    if current_user.role != "ADMIN":
        scope = await AccessScope.resolve(session, current_user)
        scoped_ids = await _operations_ids_today(session, scope)

    # 3. Today is each worker's country's site date (audit 2026-12-09 L2).
    now = datetime.now(UTC)
    site_days = _site_days()

    # 4. Fetch today's scheduled work
    sched_stmt = (
        select(
            ScheduledWork.employee_id,
            ScheduledWork.worksite_id,
            ScheduledWork.assigned_hours,
            Worksite.job_name.label("worksite_name"),
            Worksite.group_id,
            Group.name.label("group_name"),
            Zone.name.label("zone_name"),
        )
        .join(Employee, ScheduledWork.employee_id == Employee.id)
        .outerjoin(Worksite, ScheduledWork.worksite_id == Worksite.id)
        .outerjoin(Group, Worksite.group_id == Group.id)
        .outerjoin(Zone, Worksite.zone_id == Zone.id)
        .where(
            or_(
                *(
                    and_(Employee.country == country, ScheduledWork.work_date == day)
                    for country, day in site_days.items()
                )
            ),
            ScheduledWork.status == "ACTIVE",
        )
    )
    sched_rows = (await session.execute(sched_stmt)).all()

    scheduled_employee_ids: set[UUID] = set()
    today_assignments_by_emp: dict[UUID, list[dict[str, Any]]] = {}
    for emp_id, site_id, hours, site_name, g_id, g_name, z_name in sched_rows:
        scheduled_employee_ids.add(emp_id)
        if emp_id not in today_assignments_by_emp:
            today_assignments_by_emp[emp_id] = []
        today_assignments_by_emp[emp_id].append(
            {
                "worksite_id": str(site_id),
                "worksite_name": site_name or "Unknown Worksite",
                "assigned_hours": float(hours) if hours is not None else 0.0,
                "group_id": g_id,
                "group_name": g_name,
                "zone_name": z_name,
            }
        )

    # 4b. Workers planned today only by a Base Planner template (no scheduled work row yet) are
    # scheduled too, as on the phone (19 Nov meeting item 11).
    slots = []
    for day in sorted(set(site_days.values())):
        day_slots = await unmaterialised_template_slots(session, day)
        if len(set(site_days.values())) > 1 and day_slots:
            countries = dict(
                (
                    await session.execute(
                        select(Employee.id, Employee.country).where(
                            Employee.id.in_({sl.employee_id for sl in day_slots})
                        )
                    )
                ).all()
            )
            day_slots = [
                sl for sl in day_slots if site_days.get(countries.get(sl.employee_id) or "") == day
            ]
        slots.extend(day_slots)
    if slots:
        group_ids = {s.group_id for s in slots if s.group_id}
        zone_ids = {s.zone_id for s in slots if s.zone_id}
        group_names: dict[UUID, str] = {}
        zone_names: dict[UUID, str] = {}
        if group_ids:
            rows = await session.execute(
                select(Group.id, Group.name).where(Group.id.in_(group_ids))
            )
            group_names = {gid: gname for gid, gname in rows.all()}
        if zone_ids:
            rows = await session.execute(select(Zone.id, Zone.name).where(Zone.id.in_(zone_ids)))
            zone_names = {zid: zname for zid, zname in rows.all()}
        for slot in slots:
            scheduled_employee_ids.add(slot.employee_id)
            today_assignments_by_emp.setdefault(slot.employee_id, []).append(
                {
                    "worksite_id": str(slot.worksite_id),
                    "worksite_name": slot.worksite_name or "Unknown Worksite",
                    "assigned_hours": float(slot.assigned_hours),
                    "group_id": slot.group_id,
                    "group_name": group_names.get(slot.group_id) if slot.group_id else None,
                    "zone_name": zone_names.get(slot.zone_id) if slot.zone_id else None,
                }
            )

    # 5. Query live positions
    return await EventsService.get_live_positions(
        session=session,
        user=current_user,
        scoped_employee_ids=scoped_ids,
        scheduled_employee_ids=scheduled_employee_ids,
        today_assignments_by_emp=today_assignments_by_emp,
        supervisor_id=supervisor_id,
        group_id=group_id,
        state_filter=state,
        as_of=now,
    )


@router.get("/trail/{employee_id}")
async def get_worker_day_trail(
    employee_id: UUID,
    request: Request,
    date: str | None = Query(None, description="Date YYYY-MM-DD (defaults to today)"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict[str, Any]]:
    """Retrieve chronological event trail for a worker on a given date (for route drawing)."""
    country = await _employee_country(session, employee_id)
    target_date = datetime.strptime(date, "%Y-%m-%d").date() if date else site_today(country)

    # Scope check (site-day rule, DEC-57). An empty scope refuses too.
    if current_user.role != "ADMIN" and current_user.employee_id != employee_id:
        scope = await AccessScope.resolve(session, current_user)
        if await scope.operations_access(session, employee_id, target_date) is None:
            raise AppError(code="FORBIDDEN", message="Worker outside your scope", status_code=403)

    # Log trail view in live location access logs (audit of location views)
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    await EventsService.log_live_access(
        session=session,
        user_id=current_user.id,
        access_type="TRAIL",
        filters={"target_employee_id": str(employee_id), "date": str(target_date)},
        client_ip=client_ip,
        user_agent=user_agent,
    )

    # The located events of the worker's local day (their country's day, L2), selected in SQL
    # on that day's UTC bounds (audit 2026-12-01 M6; index employee_id, event_timestamp_utc).
    tz = get_country_timezone(country)
    start_utc = datetime.combine(target_date, time.min, tzinfo=tz).astimezone(UTC)
    end_utc = datetime.combine(target_date + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    stmt = (
        select(MobileEventLog)
        .where(
            MobileEventLog.employee_id == employee_id,
            MobileEventLog.latitude.is_not(None),
            MobileEventLog.longitude.is_not(None),
            MobileEventLog.event_timestamp_utc >= start_utc,
            MobileEventLog.event_timestamp_utc < end_utc,
        )
        .order_by(MobileEventLog.event_timestamp_utc.asc())
    )
    events = (await session.execute(stmt)).scalars().all()
    return [
        {
            "event_id": str(ev.event_id),
            "event_type": ev.event_type,
            "latitude": float(ev.latitude) if ev.latitude is not None else None,
            "longitude": float(ev.longitude) if ev.longitude is not None else None,
            "accuracy_meters": ev.accuracy_meters,
            "event_timestamp_utc": ev.event_timestamp_utc.isoformat(),
            "server_verdict": ev.server_verdict,
            "server_site_id": str(ev.server_site_id) if ev.server_site_id else None,
        }
        for ev in events
    ]


# --- Boundaries on the live map -------------------------------------------------------------


class LiveBoundary(BaseModel):
    id: UUID
    entity_type: str  # WORKSITE | ACCOMMODATION
    code: str
    name: str
    boundary_geojson: dict[str, Any]


class LiveBoundariesResponse(BaseModel):
    worksites: list[LiveBoundary]
    accommodations: list[LiveBoundary]


@router.get("/boundaries", response_model=LiveBoundariesResponse)
async def get_live_boundaries(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> LiveBoundariesResponse:
    """Every boundary the live map can show the caller (DEC-57).

    Admin: all active worksites and accommodations with a boundary. Others: their worksites,
    the worksites where workers they see today are scheduled, and those workers'
    accommodations. Only rows with a boundary are returned.
    """
    ws_stmt = select(
        Worksite.id, Worksite.job_number, Worksite.job_name, ST_AsGeoJSON(Worksite.boundary)
    ).where(Worksite.is_active.is_(True), Worksite.boundary.is_not(None))
    acc_stmt = select(
        Accommodation.id,
        Accommodation.accommodation_code,
        Accommodation.name,
        ST_AsGeoJSON(Accommodation.boundary),
    ).where(Accommodation.is_active.is_(True), Accommodation.boundary.is_not(None))

    if current_user.role != "ADMIN":
        scope = await AccessScope.resolve(session, current_user)
        today = site_today()
        people = await scope.operations_ids_on(session, today) or set()
        if current_user.employee_id is not None:
            people.add(current_user.employee_id)
        site_ids = set(scope.worksite_ids)
        if people:
            rows = await session.execute(
                select(ScheduledWork.worksite_id).where(
                    ScheduledWork.employee_id.in_(list(people)),
                    ScheduledWork.work_date == today,
                    ScheduledWork.status.in_(SITE_WORK_STATUSES),
                )
            )
            site_ids |= {r for r in rows.scalars().all() if r is not None}
        ws_stmt = ws_stmt.where(Worksite.id.in_(list(site_ids)) if site_ids else false())
        acc_stmt = acc_stmt.where(
            Accommodation.id.in_(
                select(Employee.accommodation_id).where(Employee.id.in_(list(people)))
            )
            if people
            else false()
        )

    def _rows(kind: str, rows: Any) -> list[LiveBoundary]:
        return [
            LiveBoundary(id=i, entity_type=kind, code=c, name=n, boundary_geojson=json.loads(g))
            for i, c, n, g in rows
            if g
        ]

    worksites = _rows(
        "WORKSITE", (await session.execute(ws_stmt.order_by(Worksite.job_number))).all()
    )
    accommodations = _rows(
        "ACCOMMODATION",
        (await session.execute(acc_stmt.order_by(Accommodation.accommodation_code))).all(),
    )
    return LiveBoundariesResponse(worksites=worksites, accommodations=accommodations)


# --- Days with a trail ----------------------------------------------------------------------


class TrailDaysResponse(BaseModel):
    month: str
    dates: list[date_type]


@router.get("/trail/{employee_id}/days", response_model=TrailDaysResponse)
async def get_worker_trail_days(
    employee_id: UUID,
    month: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> TrailDaysResponse:
    """The site-local dates in a month with recorded positions for one worker (to shade the
    trail date picker). Scoped like the trail: each date is kept only if the caller may open
    that day's trail (DEC-57 site-day rule)."""
    year, mon = int(month[:4]), int(month[5:])
    first = date_type(year, mon, 1)
    last = date_type(year + (mon == 12), mon % 12 + 1, 1) - timedelta(days=1)
    tz = get_country_timezone(await _employee_country(session, employee_id))
    start_utc = datetime.combine(first, time.min, tzinfo=tz).astimezone(UTC)
    end_utc = datetime.combine(last + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    local_day = func.date(func.timezone(str(tz), MobileEventLog.event_timestamp_utc))
    rows = await session.execute(
        select(local_day)
        .where(
            MobileEventLog.employee_id == employee_id,
            MobileEventLog.latitude.is_not(None),
            MobileEventLog.longitude.is_not(None),
            MobileEventLog.event_timestamp_utc >= start_utc,
            MobileEventLog.event_timestamp_utc < end_utc,
        )
        .distinct()
    )
    days = sorted(d for d in rows.scalars().all() if d is not None)

    if days and current_user.role != "ADMIN" and current_user.employee_id != employee_id:
        scope = await AccessScope.resolve(session, current_user)
        site_days = await scope.site_days(session, first, last)
        days = [d for d in days if scope.employee_day_access(employee_id, d, site_days)]
    return TrailDaysResponse(month=month, dates=days)
