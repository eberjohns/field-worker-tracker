import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

import xlsxwriter
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.api.password_reset import reset_to_default_response
from fw.core.clock import site_today
from fw.core.countries import CountryCode
from fw.core.db import get_db
from fw.core.errors import AppError
from fw.core.events import EmployeeProfileChanged, event_bus
from fw.modules.archive.dsar import generate_employee_dsar_excel
from fw.modules.audit import AuditService
from fw.modules.identity import (
    ResetPasswordResponse,
    User,
    UserSession,
    get_current_user,
    get_default_password,
    require_role,
    verify_password,
)
from fw.modules.notifications import NotificationService
from fw.modules.org import (
    COUNTRY_ATTRIBUTE,
    Employee,
    EmployeeAttributeHistoryRead,
    EmployeeBulkUpdateRequest,
    EmployeeCreate,
    EmployeeCreatedRead,
    EmployeeDeactivateRequest,
    EmployeeDeactivationImpactResponse,
    EmployeeDocumentCreate,
    EmployeeDocumentRead,
    EmployeeProfileDetailsUpdate,
    EmployeeRead,
    EmployeeUpdate,
    EntityLifecycleResponse,
    GradeChangeRequest,
    HierarchyTreeNode,
    HierarchyViolationItem,
    OrgService,
    PendingProfileChangeRead,
    ReactivateRequest,
    RegisteredDeviceRead,
    ReportingLineCreate,
    ReportingLineRead,
    ScopeService,
    TallyIdChangeRequest,
    TallyIdCheckResponse,
    account_for,
    create_account_on_default,
)
from fw.modules.payroll import (
    EmployeeSalaryCreate,
    PayrollSalaryService,
    check_country_correction,
    correct_country,
)
from fw.modules.payroll.service import COUNTRY_MOVE_SALARY_SOURCE
from fw.modules.scheduling import AccessScope, SchedulingService
from fw.modules.sync import MobileConsentWithdrawRequest, SyncService

router = APIRouter(prefix="/employees", tags=["employees"])


class CountryMoveSalary(BaseModel):
    """The salary in the new country's currency, from the move date (the Salary tab's fields)."""

    standard_hours: Decimal = Field(default=Decimal("8.0"), ge=Decimal("1.0"), le=Decimal("24.0"))
    basic_salary: Decimal = Field(..., ge=Decimal("0.00"))
    special_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    fixed_ot_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    bonus: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    telephone_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    housing_transport_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    break_minutes: int | None = None


class CountryMoveRequest(BaseModel):
    """Move a worker to another country from the 1st of a month, with their salary there."""

    country: CountryCode
    effective_from: date = Field(
        description="The 1st of a month: today's month only when today is the 1st."
    )
    reason: str = Field(min_length=1, max_length=255)
    salary: CountryMoveSalary


class CountryMoveResponse(BaseModel):
    employee: EmployeeRead
    status: Literal["APPLIED", "PENDING"]
    country: str
    effective_from: date
    pending_change_id: UUID | None = None
    salary_id: UUID


class CountryCorrectionRequest(BaseModel):
    """Correct a country entered by mistake (DEC-87): the worker was always in ``country``."""

    country: CountryCode
    reason: str = Field(min_length=1, max_length=255)
    salary_confirmed: bool = Field(
        default=False,
        description=(
            "The Admin checked that the worker's salary amounts are right in the new country's "
            "currency. Required when the worker has salary rows."
        ),
    )


class CorrectionBlockerRead(BaseModel):
    code: Literal[
        "ATTENDANCE_DAYS",
        "PHONE_EVENTS",
        "PAYROLL_APPROVED",
        "COUNTRY_MOVED",
        "COUNTRY_MOVE_PENDING",
    ]
    message: str


class DraftToRerunRead(BaseModel):
    """A draft payroll run to re-run: the worker LEAVES it (old country) or JOINS it (new)."""

    model_config = ConfigDict(from_attributes=True)

    run_id: UUID
    country: str
    period_start: date
    period_end: date
    run_no: int
    change: Literal["LEAVES", "JOINS"]


class CountryCorrectionCheckResponse(BaseModel):
    allowed: bool
    current_country: str
    message: str | None = Field(default=None, description="Why it isn't allowed.")
    blockers: list[CorrectionBlockerRead]
    salary_rows: int
    drafts_to_rerun: list[DraftToRerunRead]


class CountryCorrectionResponse(BaseModel):
    employee: EmployeeRead
    previous_country: str
    country: str
    currency: str = Field(description="The currency the salary amounts are now read in.")
    salary_rows: int
    drafts_to_rerun: list[DraftToRerunRead]


@router.get("", response_model=list[EmployeeRead])
async def list_employees(
    role: str | None = None,
    sgd: str | None = None,
    grade_code: str | None = None,
    manager_id: UUID | None = None,
    accommodation_id: UUID | None = None,
    has_accommodation: bool | None = None,
    country: str | None = None,
    is_active: bool | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[EmployeeRead]:
    # DEC-57: crew + workers on my worksites (read-only); one scope service for every route.
    scope = await AccessScope.resolve(session, current_user)
    scoped_ids = await scope.directory_ids(session)

    effective_is_active = is_active if current_user.role == "ADMIN" else True
    employees = await OrgService.list_employees(
        session=session,
        scoped_ids=scoped_ids,
        role=role,
        sgd=sgd,
        grade_code=grade_code,
        manager_id=manager_id,
        accommodation_id=accommodation_id,
        has_accommodation=has_accommodation,
        country=country,
        is_active=effective_is_active,
        q=q,
        limit=limit,
        offset=offset,
    )
    result = [EmployeeRead.model_validate(e) for e in employees]
    for item in result:
        item.read_only = scope.is_read_only(item.id)
    return result


@router.get("/export")
async def export_employees_directory(
    role: str | None = None,
    country: str | None = None,
    is_active: bool | None = None,
    current_user: User = Depends(require_role("ADMIN", "ENGINEER")),
    session: AsyncSession = Depends(get_db, scope="function"),
):
    """Export filtered employee directory as an Excel spreadsheet."""
    # DEC-57: crew + workers on my worksites (read-only); one scope service for every route.
    scope = await AccessScope.resolve(session, current_user)
    scoped_ids = await scope.directory_ids(session)

    effective_is_active = is_active if current_user.role == "ADMIN" else True
    employees = await OrgService.list_employees(
        session=session,
        scoped_ids=scoped_ids,
        role=role,
        country=country,
        is_active=effective_is_active,
        limit=5000,
        offset=0,
    )

    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {"in_memory": True})
    sheet = workbook.add_worksheet("Employees")
    hdr = workbook.add_format(
        {"bold": True, "bg_color": "#1E293B", "font_color": "#FFFFFF", "border": 1}
    )
    cell = workbook.add_format({"border": 1})
    headers = [
        "Tally ID",
        "Name",
        "Role",
        "Country",
        "Staff Grade Description",
        "Weekly Off",
        "Phone",
        "Email",
        "Consent Status",
        "Status",
    ]
    for i, h in enumerate(headers):
        sheet.write(0, i, h, hdr)
        sheet.set_column(i, i, max(len(h) + 4, 15))

    for row_idx, e in enumerate(employees, start=1):
        sheet.write(row_idx, 0, e.tally_id, cell)
        sheet.write(row_idx, 1, e.name, cell)
        sheet.write(row_idx, 2, e.role, cell)
        sheet.write(row_idx, 3, e.country, cell)
        sheet.write(row_idx, 4, e.staff_grade_description or "", cell)
        sheet.write(row_idx, 5, e.weekly_off_day or "Sunday", cell)
        sheet.write(row_idx, 6, e.phone or "", cell)
        sheet.write(row_idx, 7, e.email or "", cell)
        sheet.write(row_idx, 8, e.consent_status, cell)
        sheet.write(row_idx, 9, "ACTIVE" if e.is_active else "INACTIVE", cell)

    workbook.close()
    filename = f"Employees_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}.xlsx"
    await AuditService.log_export(
        session,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        export="employee_directory",
        details={
            "filters": {"role": role, "country": country, "is_active": effective_is_active},
            "rows": len(employees),
            "file_name": filename,
        },
    )
    return StreamingResponse(
        io.BytesIO(output.getvalue()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{employee_id}/export-dsar")
async def export_employee_dsar(
    employee_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
):
    """Export complete Subject Access Request (DSAR) multi-sheet Excel file for an employee."""
    if current_user.role != "ADMIN" and current_user.employee_id != employee_id:
        scoped = await ScopeService.get_scoped_employee_ids(session, current_user)
        # An empty scope must refuse too (it used to let anyone through).
        if scoped is not None and employee_id not in scoped:
            raise AppError(
                code="FORBIDDEN",
                message="Cannot export data for employee outside your scope.",
                status_code=403,
            )

    # DEC-47: pay is for Admins only, so another role's export of someone else leaves it out
    # (audit PRIV-1). Exception (owner, 15 Dec 2026): a person's export of their own record
    # includes their own pay, whatever their role.
    own_record = current_user.employee_id == employee_id
    include_pay = current_user.role == "ADMIN" or own_record
    excel_bytes = await generate_employee_dsar_excel(session, employee_id, include_pay=include_pay)
    emp = await session.get(Employee, employee_id)
    tally = emp.tally_id if emp else str(employee_id)[:8]
    filename = f"DSAR_{tally}_{datetime.now(UTC).strftime('%Y%m%d')}.xlsx"
    await AuditService.log_export(
        session,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        export="employee_dsar",
        entity_type="Employee",
        entity_id=str(employee_id),
        details={
            "tally_id": tally,
            "includes_pay": include_pay,
            "own_record": own_record,
            "file_name": filename,
        },
    )
    return StreamingResponse(
        io.BytesIO(excel_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{employee_id}/withdraw-consent")
async def admin_withdraw_consent(
    employee_id: UUID,
    request: MobileConsentWithdrawRequest | None = None,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
):
    """Administrator records worker consent withdrawal."""
    reason = (
        request.reason
        if request and request.reason
        else "Withdrawn by Administrator on behalf of worker"
    )
    await SyncService.withdraw_consent(session=session, employee_id=employee_id, reason=reason)
    return {"status": "CONSENT_WITHDRAWN", "employee_id": str(employee_id)}


@router.post("/{employee_id}/reset-password", response_model=ResetPasswordResponse)
async def reset_employee_password(
    employee_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> ResetPasswordResponse:
    """Admin puts the employee's account back on the company default password (owner,
    7 Dec 2026). It must be changed at the next sign-in. Creates the account if there is none."""
    employee = await session.get(Employee, employee_id)
    if not employee:
        raise AppError(code="NOT_FOUND", message="Employee not found.", status_code=404)
    if (employee.role or "").upper() == "ADMIN":
        raise AppError(
            code="VALIDATION_ERROR",
            message="The Admin account is reset on the server (runbook 11).",
            status_code=422,
        )
    user = await account_for(session, employee)
    created = user is None
    if user is None:
        user = await create_account_on_default(session, employee)
    return await reset_to_default_response(
        session, user, current_user, entity=("employee", str(employee.id)), created=created
    )


@router.post("", response_model=EmployeeCreatedRead, status_code=201)
async def create_employee(
    request: EmployeeCreate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EmployeeCreatedRead:
    """Creates the employee and its account, on the company default password (owner,
    7 Dec 2026): the person signs in with it and must change it."""
    employee, user = await OrgService.create_employee(
        session=session,
        data=request,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    default_set = await get_default_password(session) is not None
    await session.commit()
    return EmployeeCreatedRead.model_validate(
        {
            **EmployeeRead.model_validate(employee).model_dump(),
            "username": user.username,
            "default_password_set": default_set,
        }
    )


@router.get("/hierarchy", response_model=list[HierarchyTreeNode])
async def get_hierarchy(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[HierarchyTreeNode]:
    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    return await OrgService.get_hierarchy_tree(session=session, scoped_ids=scoped_ids)


@router.post("/bulk-update")
async def bulk_update_employees(
    request: EmployeeBulkUpdateRequest,
    current_user: User = Depends(require_role("ADMIN", "ENGINEER")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> dict[str, int]:
    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    updated_count = await OrgService.bulk_update(
        session=session,
        request=request,
        scoped_ids=scoped_ids,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    if request.changes.break_override_minutes is not None:
        eff_from = request.effective_from or site_today()
        sup_query = select(Employee).where(
            Employee.id.in_(request.employee_ids),
            Employee.role == "SUPERVISOR",
        )
        supervisors = (await session.execute(sup_query)).scalars().all()
        for sup in supervisors:
            await PayrollSalaryService.propagate_crew_break_to_supervisor_crew(
                session=session,
                supervisor_id=sup.id,
                break_minutes=request.changes.break_override_minutes,
                effective_from=eff_from,
                actor_user_id=current_user.id,
                actor_role=current_user.role,
            )
    return {"updated_count": updated_count}


@router.get("/hierarchy-violations", response_model=list[HierarchyViolationItem])
async def get_hierarchy_violations(
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[HierarchyViolationItem]:
    """Admin-only audit endpoint listing reporting lines that violate the fixed crew structure."""
    return await OrgService.get_hierarchy_violations(session=session)


@router.get("/hierarchy-violations/export")
async def export_hierarchy_violations(
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Admin-only export of hierarchy violations to Excel (.xlsx)."""
    violations = await OrgService.get_hierarchy_violations(session=session)
    excel_bytes = OrgService.export_hierarchy_violations_excel(violations)
    await AuditService.log_export(
        session,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        export="hierarchy_violations",
        details={"rows": len(violations), "file_name": "hierarchy_violations.xlsx"},
    )
    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=hierarchy_violations.xlsx"},
    )


@router.post("/hierarchy-violations/{line_id}/deactivate")
async def deactivate_hierarchy_violation_line(
    line_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> dict[str, str]:
    """Deactivate a non-conforming reporting line."""
    await OrgService.remove_reporting_line(
        session=session,
        reporting_line_id=line_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return {"message": "Reporting line deactivated successfully."}


@router.post("/hierarchy-violations/{line_id}/move-to-supervisor")
async def move_hierarchy_violation_to_supervisor(
    line_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> dict[str, str]:
    """Move a worker's direct supt/eng link to their supervisor, then deactivate the worker link."""
    await OrgService.move_reporting_line_to_supervisor(
        session=session,
        reporting_line_id=line_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return {"message": "Reporting line moved to supervisor and direct link deactivated."}


@router.get("/check-tally-id", response_model=TallyIdCheckResponse)
async def check_tally_id(
    tally_id: str = Query(..., min_length=1),
    exclude_employee_id: UUID | None = Query(None),
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> TallyIdCheckResponse:
    """Check whether a Tally ID is available and whether it was previously held by another employee."""
    return await OrgService.check_tally_id(
        session=session,
        tally_id=tally_id,
        exclude_employee_id=exclude_employee_id,
    )


@router.get("/{employee_id}", response_model=EmployeeRead)
async def get_employee(
    employee_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EmployeeRead:
    scope = await AccessScope.resolve(session, current_user)
    if not scope.unrestricted and await scope.directory_access(session, employee_id) is None:
        raise AppError(code="OUT_OF_SCOPE", message="Employee is out of scope.", status_code=403)
    employee = await OrgService.get_employee(session, employee_id)
    if not employee.is_active and current_user.role != "ADMIN":
        raise AppError(code="NOT_FOUND", message="Employee not found.", status_code=404)
    result = EmployeeRead.model_validate(employee)
    result.read_only = scope.is_read_only(employee.id)
    return result


@router.post("/{employee_id}/change-tally-id", response_model=EmployeeRead)
async def change_employee_tally_id(
    employee_id: UUID,
    request: TallyIdChangeRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EmployeeRead:
    """Admin updates an employee's Tally ID (e.g. temporary probation ID -> permanent ID) and login username."""
    employee = await OrgService.change_tally_id(
        session=session,
        employee_id=employee_id,
        request=request,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.commit()
    return EmployeeRead.model_validate(employee)


@router.get("/{employee_id}/deactivation-impact", response_model=EmployeeDeactivationImpactResponse)
async def get_employee_deactivation_impact(
    employee_id: UUID,
    last_working_day: date | None = Query(None),
    effective_date: date | None = Query(None, deprecated=True),
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EmployeeDeactivationImpactResponse:
    """Preview scheduling and reporting-line impact before deactivating an employee (Admin only).

    ``last_working_day`` defaults to today (DEC-90); the deprecated ``effective_date`` is the
    first day not worked."""
    employee = await session.get(Employee, employee_id)
    if not employee:
        raise AppError(code="NOT_FOUND", message="Employee not found.", status_code=404)

    last_day = _last_working_day(last_working_day, effective_date)
    eff = last_day + timedelta(days=1)
    sched_impact = await SchedulingService(session).get_employee_deactivation_impact(
        employee_id=employee.id,
        effective_date=eff,
    )
    direct_reports = await OrgService.count_active_direct_reports(session, employee.id)

    return EmployeeDeactivationImpactResponse(
        employee_id=employee.id,
        employee_name=employee.name,
        tally_id=employee.tally_id,
        role=employee.role,
        effective_date=eff,
        last_working_day=last_day,
        future_active_shifts=sched_impact["future_active_shifts"],
        base_roster_slots=sched_impact["base_roster_slots"],
        active_standing_assignments=sched_impact["active_standing_assignments"],
        pending_leave_requests=sched_impact["pending_leave_requests"],
        pending_reassignment_requests=sched_impact["pending_reassignment_requests"],
        active_direct_reports=direct_reports,
    )


def _last_working_day(last_working_day: date | None, effective_date: date | None) -> date:
    """The employee's last working day (DEC-90): as given, else the day before the deprecated
    ``effective_date`` (the first day not worked, sent by a page loaded before DEC-90), else
    today."""
    if last_working_day is not None:
        return last_working_day
    if effective_date is not None:
        return effective_date - timedelta(days=1)
    return site_today()


@router.post("/{employee_id}/deactivate", response_model=EntityLifecycleResponse)
async def deactivate_employee(
    employee_id: UUID,
    payload: EmployeeDeactivateRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EntityLifecycleResponse:
    """Admin-only deactivation with DEACTIVATE confirmation + admin password + cascading schedule cleanup."""
    if payload.confirmation_text.strip() != "DEACTIVATE":
        raise AppError(
            code="VALIDATION_ERROR",
            message='You must type "DEACTIVATE" exactly to confirm deactivation.',
            status_code=400,
        )
    if not payload.admin_password or not verify_password(
        payload.admin_password, current_user.credential_hash
    ):
        raise AppError(
            code="INVALID_PASSWORD",
            message="Admin password is incorrect. Deactivation aborted.",
            status_code=403,
        )
    if not payload.reason or not payload.reason.strip():
        raise AppError(
            code="REASON_REQUIRED",
            message="A reason for deactivation is required.",
            status_code=400,
        )

    employee = await session.get(Employee, employee_id)
    if not employee:
        raise AppError(code="NOT_FOUND", message="Employee not found.", status_code=404)
    if (
        employee.role == "ADMIN"
        or employee.tally_id == "ADMIN001"
        or employee.id == current_user.employee_id
    ):
        raise AppError(
            code="FORBIDDEN",
            message="System admin accounts cannot be deactivated.",
            status_code=400,
        )
    if not employee.is_active:
        raise AppError(
            code="INVALID_STATE",
            message="Employee is already deactivated.",
            status_code=400,
        )

    # The last day worked and paid for, saved as the employment end date (DEC-90); schedules
    # from the next day are cancelled. An earlier end date already set is kept.
    last_day = _last_working_day(payload.last_working_day, payload.effective_date)
    if employee.join_date is not None and last_day < employee.join_date:
        raise AppError(
            code="VALIDATION_ERROR",
            message=(
                f"The last working day ({last_day.isoformat()}) is before the join date "
                f"({employee.join_date.isoformat()})."
            ),
            status_code=400,
        )
    eff = last_day + timedelta(days=1)
    now = datetime.now(UTC)

    employee.is_active = False
    if employee.employment_end_date is None or employee.employment_end_date > last_day:
        employee.employment_end_date = last_day
    employee.version += 1

    # Immediately disable linked User login and revoke all refresh sessions
    user_stmt = select(User).where(
        or_(User.employee_id == employee.id, User.username == employee.tally_id)
    )
    linked_users = list((await session.execute(user_stmt)).scalars().all())
    revoked_sessions = 0
    for u in linked_users:
        u.is_active = False
        sess_stmt = select(UserSession).where(
            UserSession.user_id == u.id,
            UserSession.revoked_at.is_(None),
        )
        active_sessions = list((await session.execute(sess_stmt)).scalars().all())
        for s in active_sessions:
            s.revoked_at = now
            revoked_sessions += 1

    cascade_summary = await SchedulingService(session).cascade_employee_deactivation(
        employee_id=employee.id,
        effective_date=eff,
        actor_user_id=current_user.id,
    )
    cascade_summary["disabled_user_accounts"] = len(linked_users)
    cascade_summary["revoked_sessions"] = revoked_sessions

    await AuditService.log_action(
        session=session,
        action="DEACTIVATE_EMPLOYEE",
        entity_type="employee",
        entity_id=str(employee.id),
        diff={
            "tally_id": employee.tally_id,
            "name": employee.name,
            "role": employee.role,
            # The last day worked (DEC-90) and the first day whose schedules were cancelled.
            "last_working_day": last_day.isoformat(),
            "effective_date": eff.isoformat(),
            **cascade_summary,
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        reason=payload.reason.strip(),
    )
    await event_bus.publish(EmployeeProfileChanged(employee_id=employee.id), session=session)
    await session.commit()

    return EntityLifecycleResponse(
        status="DEACTIVATED",
        entity_id=employee.id,
        is_active=False,
        effective_date=eff,
        last_working_day=employee.employment_end_date,
        summary=cascade_summary,
        message=(
            f"Employee {employee.name} ({employee.tally_id}) deactivated, last working day "
            f"{employee.employment_end_date.isoformat() if employee.employment_end_date else last_day.isoformat()}. "
            f"Login access disabled and shifts from {eff.isoformat()} marked as Needs Cover."
        ),
    )


@router.post("/{employee_id}/reactivate", response_model=EntityLifecycleResponse)
async def reactivate_employee(
    employee_id: UUID,
    payload: ReactivateRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EntityLifecycleResponse:
    """Admin-only clean reactivation (Option A): re-enables account & visibility without restoring old schedules."""
    if payload.confirmation_text.strip() != "REACTIVATE":
        raise AppError(
            code="VALIDATION_ERROR",
            message='You must type "REACTIVATE" exactly to confirm reactivation.',
            status_code=400,
        )
    if not payload.admin_password or not verify_password(
        payload.admin_password, current_user.credential_hash
    ):
        raise AppError(
            code="INVALID_PASSWORD",
            message="Admin password is incorrect. Reactivation aborted.",
            status_code=403,
        )
    if not payload.reason or not payload.reason.strip():
        raise AppError(
            code="REASON_REQUIRED",
            message="A reason for reactivation is required.",
            status_code=400,
        )

    employee = await session.get(Employee, employee_id)
    if not employee:
        raise AppError(code="NOT_FOUND", message="Employee not found.", status_code=404)
    if employee.is_active:
        raise AppError(
            code="INVALID_STATE",
            message="Employee is already active.",
            status_code=400,
        )

    employee.is_active = True
    employee.employment_end_date = None
    employee.version += 1

    user_stmt = select(User).where(
        or_(User.employee_id == employee.id, User.username == employee.tally_id)
    )
    linked_users = list((await session.execute(user_stmt)).scalars().all())
    for u in linked_users:
        u.is_active = True

    await AuditService.log_action(
        session=session,
        action="REACTIVATE_EMPLOYEE",
        entity_type="employee",
        entity_id=str(employee.id),
        diff={
            "tally_id": employee.tally_id,
            "name": employee.name,
            "re_enabled_user_accounts": len(linked_users),
            "schedules_restored": False,
        },
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        reason=payload.reason.strip(),
    )
    await event_bus.publish(EmployeeProfileChanged(employee_id=employee.id), session=session)
    await session.commit()

    return EntityLifecycleResponse(
        status="REACTIVATED",
        entity_id=employee.id,
        is_active=True,
        summary={"re_enabled_user_accounts": len(linked_users), "schedules_restored": False},
        message=(
            f"Employee {employee.name} ({employee.tally_id}) reactivated cleanly. "
            "No previous schedules were restored; assign shifts manually as needed."
        ),
    )


@router.patch("/{employee_id}", response_model=EmployeeRead)
async def update_employee(
    employee_id: UUID,
    request: EmployeeUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EmployeeRead:
    # Role permissions:
    # Admin: all fields.
    # Engineer: weekly_off_day, accommodation_id, break_override_minutes in scope.
    if current_user.role == "ADMIN":
        scoped_ids = None
    elif current_user.role == "ENGINEER":
        scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
        # Verify engineer is only updating allowed fields
        disallowed_fields = {
            "name",
            "phone",
            "email",
            "role",
            "grade_code",
            "staff_grade_description",
            "country",
            "join_date",
            "employment_end_date",
            "is_active",
            "is_driver",
        }
        attempted_fields = set(request.model_dump(exclude_unset=True, exclude={"version"}).keys())
        if attempted_fields.intersection(disallowed_fields):
            raise AppError(
                code="FORBIDDEN",
                message="Engineers may only update weekly_off_day, accommodation_id, or break_override_minutes.",
                status_code=403,
            )
    else:
        raise AppError(
            code="FORBIDDEN", message="You are not authorized to update employees.", status_code=403
        )

    employee = await OrgService.update_employee(
        session=session,
        employee_id=employee_id,
        data=request,
        scoped_ids=scoped_ids,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    if request.break_override_minutes is not None and employee.role == "SUPERVISOR":
        eff_from = request.effective_from or site_today()
        await PayrollSalaryService.propagate_crew_break_to_supervisor_crew(
            session=session,
            supervisor_id=employee.id,
            break_minutes=request.break_override_minutes,
            effective_from=eff_from,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    return EmployeeRead.model_validate(employee)


@router.post("/{employee_id}/grade-change", response_model=EmployeeRead)
async def change_employee_grade(
    employee_id: UUID,
    request: GradeChangeRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EmployeeRead:
    employee = await OrgService.change_grade(
        session=session,
        employee_id=employee_id,
        request=request,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return EmployeeRead.model_validate(employee)


@router.patch("/{employee_id}/profile-details", response_model=EmployeeRead)
async def update_employee_profile_details(
    employee_id: UUID,
    request: EmployeeProfileDetailsUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EmployeeRead:
    """Update employee trade designation, grade code, or driver status with immutable audit history."""
    employee = await OrgService.update_profile_details(
        session=session,
        employee_id=employee_id,
        request=request,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return EmployeeRead.model_validate(employee)


@router.post("/{employee_id}/country-move", response_model=CountryMoveResponse)
async def move_employee_country(
    employee_id: UUID,
    request: CountryMoveRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> CountryMoveResponse:
    """Move a worker to another country (DEC-86, Admin only).

    From the 1st of a month, never in the past, so a payroll month is never split and past
    days keep their country. A move dated today applies now; a later one is a pending change
    (cancel it like the others). The salary in the new currency is saved from the same date.
    """
    employee, pending = await OrgService.move_country(
        session,
        employee_id,
        request.country,
        request.effective_from,
        request.reason.strip(),
        current_user.id,
        current_user.role,
    )
    await PayrollSalaryService.check_country_move(session, employee_id, request.effective_from)
    salary = await PayrollSalaryService.create_or_update_salary(
        session=session,
        employee_id=employee_id,
        data=EmployeeSalaryCreate(
            **request.salary.model_dump(),
            effective_from=request.effective_from,
            change_source=COUNTRY_MOVE_SALARY_SOURCE,
        ),
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    await session.refresh(employee)
    return CountryMoveResponse(
        employee=EmployeeRead.model_validate(employee),
        status="PENDING" if pending else "APPLIED",
        country=request.country,
        effective_from=request.effective_from,
        pending_change_id=pending.id if pending else None,
        salary_id=salary.id,
    )


@router.get("/{employee_id}/country-correction", response_model=CountryCorrectionCheckResponse)
async def check_employee_country_correction(
    employee_id: UUID,
    country: CountryCode | None = Query(
        None, description="The corrected country: also lists the drafts the worker joins."
    ),
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> CountryCorrectionCheckResponse:
    """Can this worker's country be corrected (DEC-87, Admin only)? Only with no attendance
    days, phone events, approved payroll or move; lists the draft runs to re-run after it."""
    check = await check_country_correction(session, employee_id, country)
    return CountryCorrectionCheckResponse(
        allowed=check.allowed,
        current_country=check.current_country,
        message=check.message,
        blockers=[CorrectionBlockerRead(code=b.code, message=b.message) for b in check.blockers],
        salary_rows=check.salary_rows,
        drafts_to_rerun=[DraftToRerunRead.model_validate(d) for d in check.drafts_to_rerun],
    )


@router.post("/{employee_id}/country-correction", response_model=CountryCorrectionResponse)
async def correct_employee_country(
    employee_id: UUID,
    request: CountryCorrectionRequest,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> CountryCorrectionResponse:
    """Correct a country entered by mistake (DEC-87, Admin only).

    Not a move: every day, past and future, reads the corrected country, so it is refused (409
    COUNTRY_CORRECTION_NOT_ALLOWED) once anything depends on the current one: attendance days,
    phone events, an approved payroll run, a move done or pending. The salary amounts are read
    in the new currency, so the Admin confirms them (``salary_confirmed``). Draft runs with the
    worker are listed, to be re-run. Audited as CORRECT_EMPLOYEE_COUNTRY.
    """
    result = await correct_country(
        session,
        employee_id,
        request.country,
        request.reason,
        current_user.id,
        current_user.role,
        salary_confirmed=request.salary_confirmed,
    )
    await session.refresh(result.employee)
    return CountryCorrectionResponse(
        employee=EmployeeRead.model_validate(result.employee),
        previous_country=result.previous_country,
        country=result.country,
        currency=result.currency,
        salary_rows=result.salary_rows,
        drafts_to_rerun=[DraftToRerunRead.model_validate(d) for d in result.drafts_to_rerun],
    )


@router.get(
    "/{employee_id}/pending-profile-changes",
    response_model=list[PendingProfileChangeRead],
)
async def list_pending_profile_changes(
    employee_id: UUID,
    include_resolved: bool = Query(False),
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[PendingProfileChangeRead]:
    """Future-dated grade code, staff type, driver and country changes (PENDING; all with
    include_resolved)."""
    await OrgService.get_employee(session, employee_id)
    rows = await OrgService.list_pending_profile_changes(session, employee_id, include_resolved)
    return [PendingProfileChangeRead.model_validate(r) for r in rows]


@router.delete(
    "/{employee_id}/pending-profile-changes/{change_id}",
    response_model=PendingProfileChangeRead,
)
async def cancel_pending_profile_change(
    employee_id: UUID,
    change_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> PendingProfileChangeRead:
    """Cancel a PENDING future-dated profile change (audited). A country move takes the salary
    row it added with it (DEC-86)."""
    change = await OrgService.cancel_pending_profile_change(
        session, employee_id, change_id, current_user.id, current_user.role
    )
    if change.attribute_name == COUNTRY_ATTRIBUTE:
        await PayrollSalaryService.remove_country_move_salary(
            session, employee_id, change.effective_from, current_user.id, current_user.role
        )
    return PendingProfileChangeRead.model_validate(change)


@router.get(
    "/{employee_id}/attribute-history",
    response_model=list[EmployeeAttributeHistoryRead],
)
async def list_employee_attribute_history(
    employee_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[EmployeeAttributeHistoryRead]:
    """List immutable attribute history records (grade, designation, driver) for an employee."""
    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    if scoped_ids is not None and employee_id not in scoped_ids:
        raise AppError(code="OUT_OF_SCOPE", message="Employee is out of scope.", status_code=403)
    return await OrgService.list_attribute_history(session, employee_id)


@router.get("/{employee_id}/reporting-lines", response_model=list[ReportingLineRead])
async def list_reporting_lines(
    employee_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[ReportingLineRead]:
    scope = await AccessScope.resolve(session, current_user)
    if not scope.unrestricted and await scope.directory_access(session, employee_id) is None:
        raise AppError(code="OUT_OF_SCOPE", message="Employee is out of scope.", status_code=403)
    lines = await OrgService.list_reporting_lines(session, employee_id)
    return lines


@router.post("/{employee_id}/reporting-lines", response_model=ReportingLineRead, status_code=201)
async def add_reporting_line(
    employee_id: UUID,
    request: ReportingLineCreate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> ReportingLineRead:
    res = await OrgService.add_reporting_line(
        session=session,
        employee_id=employee_id,
        data=request,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    if request.relationship == "SUPERVISOR":
        mgr = await session.get(Employee, request.manager_id)
        if mgr and mgr.break_override_minutes and mgr.break_override_minutes > 0:
            await PayrollSalaryService.propagate_crew_break_to_worker(
                session=session,
                worker_id=employee_id,
                break_minutes=mgr.break_override_minutes,
                effective_from=site_today(),
                actor_user_id=current_user.id,
                actor_role=current_user.role,
            )
    return res


@router.delete("/{employee_id}/reporting-lines/{line_id}")
async def remove_reporting_line(
    employee_id: UUID,
    line_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> dict[str, str]:
    await OrgService.remove_reporting_line(
        session=session,
        reporting_line_id=line_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return {"message": "Reporting line removed."}


@router.get("/{employee_id}/documents", response_model=list[EmployeeDocumentRead])
async def list_employee_documents(
    employee_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[EmployeeDocumentRead]:
    scoped_ids = await ScopeService.get_scoped_employee_ids(session, current_user)
    if scoped_ids is not None and employee_id not in scoped_ids:
        raise AppError(code="OUT_OF_SCOPE", message="Employee is out of scope.", status_code=403)
    docs = await OrgService.list_documents(session, employee_id)
    return [EmployeeDocumentRead.model_validate(d) for d in docs]


@router.post("/{employee_id}/documents", response_model=EmployeeDocumentRead)
async def add_or_update_employee_document(
    employee_id: UUID,
    request: EmployeeDocumentCreate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> EmployeeDocumentRead:
    doc = await OrgService.add_or_update_document(
        session=session,
        employee_id=employee_id,
        data=request,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    # Alerts at once, not at the next daily run (owner, 1 Dec 2026).
    await NotificationService.check_document_expiry_alerts(session)
    return EmployeeDocumentRead.model_validate(doc)


@router.get("/{employee_id}/devices", response_model=list[RegisteredDeviceRead])
async def list_employee_devices(
    employee_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[RegisteredDeviceRead]:
    devices = await OrgService.list_devices(session, employee_id)
    return [RegisteredDeviceRead.model_validate(d) for d in devices]
