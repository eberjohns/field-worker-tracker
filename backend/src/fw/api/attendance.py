from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from fw.core.db import get_db
from fw.core.errors import AppError
from fw.modules.attendance.decision_window import decision_opens_at
from fw.modules.attendance.explanation import LimitsCache, reasons_for
from fw.modules.attendance.models import (
    AttendanceCalculation,
    AttendanceRecord,
)
from fw.modules.attendance.schemas import (
    AttendanceApprovalResponse,
    AttendanceCalculationSnapshot,
    AttendanceCommentCreateRequest,
    AttendanceCommentResponse,
    AttendanceDecisionRequest,
    AttendanceListResponse,
    AttendanceManualTimesRequest,
    AttendanceRecalculateRequest,
    AttendanceRecalculateResponse,
    AttendanceRecordResponse,
    AttendanceTimelineResponse,
    ExplanationReasonRead,
)
from fw.modules.attendance.service import AttendanceService
from fw.modules.events.models import MobileEventLog
from fw.modules.events.schemas import MobileEventResponse
from fw.modules.identity import User, get_current_user, require_role
from fw.modules.org import CountryTimeline
from fw.modules.org.models import Employee
from fw.modules.scheduling import AccessScope
from fw.rules.attendance.explanation import has_explanation
from fw.rules.countries import country_or_default, time_zone_for

router = APIRouter(tags=["attendance"])


def _to_calc_snapshot(calc: AttendanceCalculation | None) -> AttendanceCalculationSnapshot | None:
    if not calc:
        return None
    return AttendanceCalculationSnapshot(
        id=calc.id,
        version_no=calc.version_no,
        input_hash=calc.input_hash,
        calculated_at=calc.calculated_at,
        engine_version=calc.engine_version,
        reason=calc.reason,
        planned_accommodation_departure=calc.planned_accommodation_departure,
        planned_first_site_start=calc.planned_first_site_start,
        planned_break_minutes=calc.planned_break_minutes,
        planned_last_site_end=calc.planned_last_site_end,
        planned_accommodation_return=calc.planned_accommodation_return,
        planned_total_minutes=calc.planned_total_minutes,
        planned_worked_minutes=calc.planned_worked_minutes,
        standard_hours_minutes=calc.standard_hours_minutes,
        accommodation_departure_at=calc.accommodation_departure_at,
        first_site_entry_at=calc.first_site_entry_at,
        break_minutes_used=calc.break_minutes_used,
        break_source=calc.break_source,
        last_site_exit_at=calc.last_site_exit_at,
        accommodation_return_at=calc.accommodation_return_at,
        elapsed_site_minutes=calc.elapsed_site_minutes,
        shift_span_minutes=calc.shift_span_minutes,
        unaccounted_minutes=calc.unaccounted_minutes,
        worked_minutes=calc.worked_minutes,
        required_minutes=calc.required_minutes,
        variation_minutes=calc.variation_minutes,
        shortfall_minutes=calc.shortfall_minutes,
        grace_minutes=calc.grace_minutes,
        grace_applied=calc.grace_applied,
        satisfied=calc.satisfied,
        productive_minutes=calc.productive_minutes,
        transit_minutes=calc.transit_minutes,
        offsite_minutes=calc.offsite_minutes,
        idle_minutes=calc.idle_minutes,
        ot1_minutes=calc.ot1_minutes,
        ot2_minutes=calc.ot2_minutes,
        ot_threshold_minutes=calc.ot_threshold_minutes,
        day_type=calc.day_type,
        assigned_count=calc.assigned_count,
        completed_count=calc.completed_count,
        business_status=calc.business_status,
        flags=calc.flags or [],
        review_reasons=calc.review_reasons or [],
        visits_snapshot=cast(list[dict[str, Any]], calc.visits_snapshot or []),
        gaps_snapshot=cast(list[dict[str, Any]], calc.gaps_snapshot or []),
        inputs_snapshot=calc.inputs_snapshot or {},
        source_event_ids=calc.source_event_ids or [],
    )


async def _require_record_access(
    session: AsyncSession, current_user: User, record: AttendanceRecord
) -> AccessScope:
    """403 unless the caller may see this employee-day (site-day rule, DEC-57)."""
    scope = await AccessScope.resolve(session, current_user)
    if await scope.operations_access(session, record.employee_id, record.work_date) is None:
        raise AppError(code="OUT_OF_SCOPE", message="Record is out of scope", status_code=403)
    return scope


ROLE_NAMES = {
    "ADMIN": "Administrator",
    "ENGINEER": "Engineer",
    "SUPERINTENDENT": "Superintendent",
    "SUPERVISOR": "Supervisor",
    "WORKER": "Worker",
}


@dataclass(frozen=True)
class Person:
    """A user as shown next to their comment or decision: name, role, designation."""

    name: str
    role: str | None
    designation: str | None


def _person(user: User, employee: Employee | None) -> Person:
    role = user.role
    designation = (employee.staff_grade_description if employee else None) or ROLE_NAMES.get(
        role, role.title()
    )
    return Person(
        name=employee.name if employee else user.username, role=role, designation=designation
    )


async def _people(session: AsyncSession, user_ids: set[UUID]) -> dict[UUID, Person]:
    """Names and designations of the users who commented on or decided these days."""
    if not user_ids:
        return {}
    rows = await session.execute(
        select(User, Employee)
        .outerjoin(Employee, Employee.id == User.employee_id)
        .where(User.id.in_(user_ids))
    )
    return {user.id: _person(user, emp) for user, emp in rows.all()}


def _record_user_ids(records: list[AttendanceRecord]) -> set[UUID]:
    ids: set[UUID] = set()
    for rec in records:
        ids.update(c.author_user_id for c in rec.comments or [])
        ids.update(a.reviewer_user_id for a in rec.approvals or [])
    return ids


_UNKNOWN = Person(name="Unknown user", role=None, designation=None)


async def _fill_explanations(
    session: AsyncSession,
    rows: list[tuple[AttendanceRecordResponse, AttendanceRecord, Employee | None]],
    people: dict[UUID, Person],
) -> None:
    """Set ``explanation_needed`` and ``explanation_given`` on undecided days (owner, 2 Jan 2027)."""
    cache = LimitsCache()
    for item, rec, emp in rows:
        if rec.review_status not in ("PENDING_REVIEW", "REJECTED"):
            continue
        limits = await cache.get(session, item.employee_country)
        reasons = reasons_for(
            rec.work_date,
            rec.current_calculation,
            bool(emp and emp.is_driver),
            limits,
            item.employee_country,
        )
        item.explanation_needed = [
            ExplanationReasonRead(kind=r.kind, minutes=r.minutes, limit=r.limit, text=r.text)
            for r in reasons
        ]
        item.explanation_given = has_explanation(
            [
                (c.comment_type, people.get(c.author_user_id, _UNKNOWN).role)
                for c in rec.comments or []
            ]
        )


def _to_record_response(
    rec: AttendanceRecord,
    employee: Employee | None,
    supervisor_name: str | None = None,
    timeline: CountryTimeline | None = None,
    people: dict[UUID, Person] | None = None,
) -> AttendanceRecordResponse:
    """``timeline``: the workers' country moves, so a day before a move keeps its country's
    times (DEC-86); without it, the current country."""
    current = employee.country if employee else None
    day_country = timeline.on(rec.employee_id, current, rec.work_date) if timeline else current
    calc_snap = _to_calc_snapshot(rec.current_calculation)
    comments = [
        AttendanceCommentResponse(
            id=c.id,
            attendance_id=c.attendance_id,
            author_user_id=c.author_user_id,
            author_name=(people or {}).get(c.author_user_id, _UNKNOWN).name,
            author_role=(people or {}).get(c.author_user_id, _UNKNOWN).role,
            author_designation=(people or {}).get(c.author_user_id, _UNKNOWN).designation,
            comment_type=c.comment_type,
            comment_text=c.comment_text,
            scheduled_work_id=c.scheduled_work_id,
            created_at=c.created_at,
        )
        for c in (rec.comments or [])
    ]
    approvals = [
        AttendanceApprovalResponse(
            id=a.id,
            attendance_id=a.attendance_id,
            reviewer_user_id=a.reviewer_user_id,
            reviewer_name=(people or {}).get(a.reviewer_user_id, _UNKNOWN).name,
            reviewer_role=(people or {}).get(a.reviewer_user_id, _UNKNOWN).role,
            reviewer_designation=(people or {}).get(a.reviewer_user_id, _UNKNOWN).designation,
            decision=a.decision,
            comment=a.comment,
            calculation_id=a.calculation_id,
            created_at=a.created_at,
        )
        for a in (rec.approvals or [])
    ]
    return AttendanceRecordResponse(
        id=rec.id,
        employee_id=rec.employee_id,
        employee_name=employee.name if employee else "Unknown",
        tally_id=employee.tally_id if employee else "",
        employee_country=country_or_default(day_country).code,
        time_zone=time_zone_for(day_country),
        supervisor_name=supervisor_name,
        work_date=rec.work_date,
        business_status=rec.business_status,
        review_status=rec.review_status,
        locked=rec.locked,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
        current_calculation=calc_snap,
        comments=comments,
        approvals=approvals,
        decision_opens_at=decision_opens_at(rec.work_date, rec.current_calculation, day_country),
    )


@router.get("/attendance", response_model=AttendanceListResponse)
async def list_attendance(
    from_date: date | None = None,
    to_date: date | None = None,
    employee_id: UUID | None = None,
    supervisor_id: UUID | None = None,
    review_status: str | None = None,
    business_status: str | None = None,
    flag: str | None = None,
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceListResponse:
    """List attendance records with filtering and scope restrictions."""
    scope = await AccessScope.resolve(session, current_user)

    q = (
        select(AttendanceRecord, Employee)
        .join(Employee, Employee.id == AttendanceRecord.employee_id)
        .outerjoin(
            AttendanceCalculation,
            AttendanceCalculation.id == AttendanceRecord.current_calculation_id,
        )
        .options(
            selectinload(AttendanceRecord.current_calculation),
            selectinload(AttendanceRecord.comments),
            selectinload(AttendanceRecord.approvals),
        )
    )

    scope_clause = scope.operations_clause(AttendanceRecord.employee_id, AttendanceRecord.work_date)
    if scope_clause is not None:
        q = q.where(scope_clause)

    if employee_id:
        q = q.where(AttendanceRecord.employee_id == employee_id)
    if from_date:
        q = q.where(AttendanceRecord.work_date >= from_date)
    if to_date:
        q = q.where(AttendanceRecord.work_date <= to_date)
    if review_status:
        q = q.where(AttendanceRecord.review_status == review_status.upper())
    if business_status:
        q = q.where(AttendanceRecord.business_status == business_status.upper())
    if flag:
        q = q.where(AttendanceCalculation.flags.contains([flag.upper()]))

    # Total count
    count_q = select(func.count()).select_from(q.subquery())
    count_res = await session.execute(count_q)
    total = count_res.scalar_one()

    # Pagination & sort by work_date desc, employee_name asc
    q = (
        q.order_by(desc(AttendanceRecord.work_date), Employee.name.asc())
        .offset(offset)
        .limit(limit)
    )
    res = await session.execute(q)
    rows = res.all()

    timeline = await CountryTimeline.load(session, [rec.employee_id for rec, _ in rows])
    people = await _people(session, _record_user_ids([rec for rec, _ in rows]))
    items = [_to_record_response(rec, emp, timeline=timeline, people=people) for rec, emp in rows]
    await _fill_explanations(
        session, [(item, rec, emp) for item, (rec, emp) in zip(items, rows, strict=True)], people
    )
    for item in items:
        item.read_only = scope.is_read_only(item.employee_id)
    return AttendanceListResponse(items=items, total=total)


@router.get("/attendance/exceptions", response_model=AttendanceListResponse)
async def list_attendance_exceptions(
    from_date: date | None = None,
    to_date: date | None = None,
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceListResponse:
    """List attendance records requiring review (exceptions queue)."""
    return await list_attendance(
        from_date=from_date,
        to_date=to_date,
        review_status="PENDING_REVIEW",
        limit=limit,
        offset=offset,
        current_user=current_user,
        session=session,
    )


@router.get("/attendance/{attendance_id}", response_model=AttendanceRecordResponse)
async def get_attendance_detail(
    attendance_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceRecordResponse:
    """Get complete attendance record details, calculations, comments, and approvals."""
    q = (
        select(AttendanceRecord, Employee)
        .join(Employee, Employee.id == AttendanceRecord.employee_id)
        .where(AttendanceRecord.id == attendance_id)
        .options(
            selectinload(AttendanceRecord.current_calculation),
            selectinload(AttendanceRecord.comments),
            selectinload(AttendanceRecord.approvals),
        )
    )
    res = await session.execute(q)
    row = res.first()
    if not row:
        raise AppError(code="NOT_FOUND", message="Attendance record not found", status_code=404)

    record, employee = row
    scope = await _require_record_access(session, current_user, record)

    timeline = await CountryTimeline.load(session, [record.employee_id])
    people = await _people(session, _record_user_ids([record]))
    result = _to_record_response(record, employee, timeline=timeline, people=people)
    await _fill_explanations(session, [(result, record, employee)], people)
    result.read_only = scope.is_read_only(record.employee_id)
    return result


@router.get(
    "/attendance/{attendance_id}/calculations", response_model=list[AttendanceCalculationSnapshot]
)
async def list_attendance_calculations(
    attendance_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[AttendanceCalculationSnapshot]:
    """Get all calculation versions of an attendance record."""
    rec_q = select(AttendanceRecord).where(AttendanceRecord.id == attendance_id)
    rec_res = await session.execute(rec_q)
    record = rec_res.scalar_one_or_none()
    if not record:
        raise AppError(code="NOT_FOUND", message="Attendance record not found", status_code=404)

    await _require_record_access(session, current_user, record)

    calcs_q = (
        select(AttendanceCalculation)
        .where(AttendanceCalculation.attendance_record_id == attendance_id)
        .order_by(desc(AttendanceCalculation.version_no))
    )
    calcs_res = await session.execute(calcs_q)
    calcs = calcs_res.scalars().all()
    snapshots: list[AttendanceCalculationSnapshot] = []
    for c in calcs:
        s = _to_calc_snapshot(c)
        if s is not None:
            snapshots.append(s)
    return snapshots


@router.get("/attendance/{attendance_id}/timeline", response_model=AttendanceTimelineResponse)
async def get_attendance_timeline(
    attendance_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceTimelineResponse:
    """Get derived timeline with observed and inferred items."""
    rec_q = select(AttendanceRecord).where(AttendanceRecord.id == attendance_id)
    rec_res = await session.execute(rec_q)
    record = rec_res.scalar_one_or_none()
    if not record:
        raise AppError(code="NOT_FOUND", message="Attendance record not found", status_code=404)

    await _require_record_access(session, current_user, record)

    return await AttendanceService.get_timeline(session, attendance_id)


@router.post("/attendance/{attendance_id}/comments", response_model=AttendanceCommentResponse)
async def add_attendance_comment(
    attendance_id: UUID,
    request: AttendanceCommentCreateRequest,
    current_user: User = Depends(require_role("ADMIN", "ENGINEER", "SUPERINTENDENT", "SUPERVISOR")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceCommentResponse:
    """Add a supervisor or engineer comment on an attendance record."""
    rec_q = select(AttendanceRecord).where(AttendanceRecord.id == attendance_id)
    rec_res = await session.execute(rec_q)
    record = rec_res.scalar_one_or_none()
    if not record:
        raise AppError(code="NOT_FOUND", message="Attendance record not found", status_code=404)

    await _require_record_access(session, current_user, record)

    comment = await AttendanceService.add_comment(
        session=session,
        attendance_id=attendance_id,
        author_user_id=current_user.id,
        request=request,
    )

    me = (await _people(session, {current_user.id})).get(current_user.id, _UNKNOWN)
    return AttendanceCommentResponse(
        id=comment.id,
        attendance_id=comment.attendance_id,
        author_user_id=comment.author_user_id,
        author_name=me.name,
        author_role=me.role,
        author_designation=me.designation,
        comment_type=comment.comment_type,
        comment_text=comment.comment_text,
        scheduled_work_id=comment.scheduled_work_id,
        created_at=comment.created_at,
    )


@router.post("/attendance/{attendance_id}/decisions", response_model=AttendanceApprovalResponse)
async def record_attendance_decision(
    attendance_id: UUID,
    request: AttendanceDecisionRequest,
    current_user: User = Depends(require_role("ADMIN", "ENGINEER", "SUPERINTENDENT")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceApprovalResponse:
    """Record an Engineer or Admin approval/rejection decision on an attendance record."""
    rec_q = select(AttendanceRecord).where(AttendanceRecord.id == attendance_id)
    rec_res = await session.execute(rec_q)
    record = rec_res.scalar_one_or_none()
    if not record:
        raise AppError(code="NOT_FOUND", message="Attendance record not found", status_code=404)

    scope = await _require_record_access(session, current_user, record)
    if not scope.can_decide(record.employee_id):
        raise AppError(
            code="READ_ONLY_SCOPE",
            message="This worker is outside your crew chain: you can view and comment, but not decide (DEC-10).",
            status_code=403,
        )

    try:
        approval = await AttendanceService.record_decision(
            session=session,
            attendance_id=attendance_id,
            reviewer_user_id=current_user.id,
            request=request,
        )
    except ValueError as e:
        raise AppError(code="VALIDATION_ERROR", message=str(e), status_code=422) from e

    me = (await _people(session, {current_user.id})).get(current_user.id, _UNKNOWN)
    return AttendanceApprovalResponse(
        id=approval.id,
        attendance_id=approval.attendance_id,
        reviewer_user_id=approval.reviewer_user_id,
        reviewer_name=me.name,
        reviewer_role=me.role,
        reviewer_designation=me.designation,
        decision=approval.decision,
        comment=approval.comment,
        calculation_id=approval.calculation_id,
        created_at=approval.created_at,
    )


@router.post("/attendance/manual-times", response_model=AttendanceRecordResponse)
async def set_attendance_manual_times(
    request: AttendanceManualTimesRequest,
    current_user: User = Depends(require_role("ADMIN", "ENGINEER")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceRecordResponse:
    """Enter the times for a day the phone did not record (Admin; Engineer for their crew).

    A reason is required. The day gets a new calculation version flagged MANUAL_TIMES and goes
    to review; earlier versions are kept. Audited. Refused once payroll for the day is approved.
    """
    scope = await AccessScope.resolve(session, current_user)
    if await scope.operations_access(
        session, request.employee_id, request.work_date
    ) is None or not scope.can_decide(request.employee_id):
        raise AppError(
            code="OUT_OF_SCOPE",
            message="You can enter times only for workers in your crew chain (DEC-10).",
            status_code=403,
        )
    record = await AttendanceService.set_manual_times(
        session,
        employee_id=request.employee_id,
        work_date=request.work_date,
        first_site_entry=request.first_site_entry,
        last_site_exit=request.last_site_exit,
        accommodation_departure=request.accommodation_departure,
        accommodation_return=request.accommodation_return,
        reason=request.reason,
        actor=current_user,
    )
    await session.commit()

    q = (
        select(AttendanceRecord, Employee)
        .join(Employee, Employee.id == AttendanceRecord.employee_id)
        .where(AttendanceRecord.id == record.id)
        .options(
            selectinload(AttendanceRecord.current_calculation),
            selectinload(AttendanceRecord.comments),
            selectinload(AttendanceRecord.approvals),
        )
        .execution_options(populate_existing=True)
    )
    loaded, employee = (await session.execute(q)).one()
    timeline = await CountryTimeline.load(session, [loaded.employee_id])
    people = await _people(session, _record_user_ids([loaded]))
    result = _to_record_response(loaded, employee, timeline=timeline, people=people)
    await _fill_explanations(session, [(result, loaded, employee)], people)
    result.read_only = scope.is_read_only(loaded.employee_id)
    return result


@router.post("/attendance/recalculate", response_model=AttendanceRecalculateResponse)
async def recalculate_attendance(
    request: AttendanceRecalculateRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> AttendanceRecalculateResponse:
    """Admin manual trigger to recalculate attendance for an employee or date range."""
    count = 0
    cur_date = request.from_date

    # Determine employees to recompute
    if request.employee_id:
        emp_ids = [request.employee_id]
    else:
        emp_q = select(Employee.id).where(Employee.is_active.is_(True))
        emp_res = await session.execute(emp_q)
        emp_ids = list(emp_res.scalars().all())

    while cur_date <= request.to_date:
        for eid in emp_ids:
            res = await AttendanceService.recalculate_day(
                session=session,
                employee_id=eid,
                work_date=cur_date,
                reason=request.reason,
            )
            if res is not None:
                count += 1
        cur_date += timedelta(days=1)

    return AttendanceRecalculateResponse(
        recalculated_count=count,
        message=f"Recalculated {count} attendance records between {request.from_date} and {request.to_date}.",
    )


@router.get("/events", response_model=list[MobileEventResponse])
async def list_events(
    employee_id: UUID | None = None,
    event_date: date | None = None,
    event_type: str | None = None,
    flag: str | None = None,
    limit: int = Query(100, le=200),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[MobileEventResponse]:
    """Query verified raw event logs (read-only audit).

    Non-admins must name one employee and one date, and may see it only when that
    employee-day is in their operational scope (site-day rule, DEC-57).
    """
    scope = await AccessScope.resolve(session, current_user)
    if not scope.unrestricted:
        if employee_id is None or event_date is None:
            raise AppError(
                code="VALIDATION_ERROR",
                message="employee_id and event_date are required.",
                status_code=422,
            )
        if await scope.operations_access(session, employee_id, event_date) is None:
            raise AppError(
                code="OUT_OF_SCOPE", message="Worker day is out of scope", status_code=403
            )

    q = select(MobileEventLog).order_by(desc(MobileEventLog.event_timestamp_utc)).limit(limit)
    if employee_id:
        q = q.where(MobileEventLog.employee_id == employee_id)
    if event_type:
        q = q.where(MobileEventLog.event_type == event_type.upper())
    if flag:
        q = q.where(MobileEventLog.flags.contains([flag.upper()]))
    if event_date:
        start_utc = datetime.combine(event_date, time.min, tzinfo=UTC)
        end_utc = datetime.combine(event_date, time.max, tzinfo=UTC)
        q = q.where(
            MobileEventLog.event_timestamp_utc >= start_utc - timedelta(hours=4),
            MobileEventLog.event_timestamp_utc <= end_utc + timedelta(hours=4),
        )

    res = await session.execute(q)
    logs = res.scalars().all()

    return [
        MobileEventResponse(
            event_id=ev.event_id,
            employee_id=ev.employee_id,
            device_id=ev.device_id,
            event_type=ev.event_type,
            event_timestamp_utc=ev.event_timestamp_utc,
            location_captured_at_utc=ev.location_captured_at_utc,
            latitude=ev.latitude,
            longitude=ev.longitude,
            accuracy_meters=ev.accuracy_meters,
            is_mock_location=ev.is_mock_location,
            sequence_number=ev.sequence_number,
            server_received_at=ev.server_received_at,
            processing_status=ev.processing_status,
            server_site_id=ev.server_site_id,
            server_accommodation_id=ev.server_accommodation_id,
            server_verdict=ev.server_verdict,
            distance_to_polygon_m=ev.distance_to_polygon_m,
            flags=ev.flags or [],
        )
        for ev in logs
    ]
