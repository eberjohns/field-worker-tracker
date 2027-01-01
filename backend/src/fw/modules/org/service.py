from collections import defaultdict
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import get_system_clock, site_today
from fw.core.errors import AppError
from fw.core.events import EmployeeCountryChanged, EmployeeProfileChanged, event_bus
from fw.modules.audit import AuditLog, AuditService
from fw.modules.identity import User
from fw.modules.lookups import LookupService
from fw.modules.org.accounts import create_account_on_default
from fw.modules.org.country_history import COUNTRY_ATTRIBUTE
from fw.modules.org.models import (
    Accommodation,
    Employee,
    EmployeeAttributeHistory,
    EmployeeDocument,
    EmployeeGradeHistory,
    EmployeeReportingLine,
    Group,
    PendingProfileChange,
    RegisteredDevice,
    Zone,
)
from fw.modules.org.schemas import (
    AccommodationCreate,
    AccommodationUpdate,
    EmployeeAttributeHistoryRead,
    EmployeeBulkUpdateRequest,
    EmployeeCreate,
    EmployeeDocumentCreate,
    EmployeeProfileDetailsUpdate,
    EmployeeUpdate,
    ExpiringDocumentItem,
    ExpiringDocumentsResponse,
    GradeChangeRequest,
    GroupCreate,
    GroupUpdate,
    HierarchyTreeNode,
    HierarchyViolationItem,
    ReportingLineCreate,
    ReportingLineRead,
    TallyIdChangeRequest,
    TallyIdCheckResponse,
    TallyIdPreviousUse,
    ZoneCreate,
    ZoneUpdate,
)
from fw.modules.settings import SettingsService
from fw.rules.accommodation import ACCOMMODATION_CHOICE_REQUIRED, accommodation_answer_required
from fw.rules.codes import next_code
from fw.rules.countries import get_country
from fw.rules.groups import (
    DUPLICATE_CODE,
    DUPLICATE_NAME,
    INVALID_GROUP_CODE,
    NEAR_MATCH,
    NO_FREE_GROUP_CODE,
    is_group_code,
    next_group_code,
)
from fw.rules.hierarchy import (
    HierarchyRuleViolation,
    compute_transitive_scope,
    validate_reporting_link,
)
from fw.rules.imports import normalize_text
from fw.rules.lookups import GRADE_CODE, STAFF_GRADE_DESCRIPTION, close_names, value_key
from fw.rules.payroll.salary import compute_next_payroll_month_start
from fw.rules.role_fit import (
    DESIGNATION_NOT_FOR_ROLE,
    DRIVER_NOT_FOR_ROLE,
    can_be_driver,
    designation_fits,
    role_label,
)


class ScopeService:
    @staticmethod
    async def get_scoped_employee_ids(
        session: AsyncSession,
        user: User,
    ) -> set[UUID] | None:
        """Resolve employee IDs in user's reporting scope.

        Returns None if user is ADMIN (unrestricted access).
        Returns {user.employee_id} if user is WORKER.
        For other roles, computes transitive descendant closure from reporting lines.
        """
        if user.role == "ADMIN":
            return None

        if user.employee_id is None:
            return set()

        if user.role == "WORKER":
            return {user.employee_id}

        # For ENGINEER, SUPERINTENDENT, SUPERVISOR:
        # Load all reporting lines to compute transitive descendant scope
        query = select(EmployeeReportingLine.employee_id, EmployeeReportingLine.manager_id).where(
            EmployeeReportingLine.is_active == True  # noqa: E712
        )
        result = await session.execute(query)
        links = [(str(row.employee_id), str(row.manager_id)) for row in result.all()]

        scoped_str_ids = compute_transitive_scope(str(user.employee_id), links)
        return {UUID(eid) for eid in scoped_str_ids}


class OrgService:
    get_scoped_employee_ids = ScopeService.get_scoped_employee_ids

    @staticmethod
    async def list_employees(
        session: AsyncSession,
        scoped_ids: set[UUID] | None = None,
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
    ) -> list[Employee]:
        query = select(Employee).order_by(Employee.name.asc())

        if scoped_ids is not None:
            query = query.where(Employee.id.in_(scoped_ids))

        if role:
            query = query.where(Employee.role == role)
        else:
            query = query.where(Employee.tally_id != "ADMIN001")
        if sgd:
            query = query.where(Employee.staff_grade_description == sgd)
        if grade_code:
            query = query.where(Employee.grade_code == grade_code)
        if country:
            query = query.where(Employee.country == country)
        if accommodation_id is not None:
            query = query.where(Employee.accommodation_id == accommodation_id)
        elif has_accommodation is True:
            query = query.where(Employee.accommodation_id.isnot(None))
        elif has_accommodation is False:
            query = query.where(Employee.accommodation_id.is_(None))
        if is_active is not None:
            query = query.where(Employee.is_active == is_active)
        if q:
            search = f"%{q}%"
            query = query.where(or_(Employee.name.ilike(search), Employee.tally_id.ilike(search)))
        if manager_id:
            subquery = select(EmployeeReportingLine.employee_id).where(
                EmployeeReportingLine.manager_id == manager_id,
                EmployeeReportingLine.is_active == True,  # noqa: E712
            )
            query = query.where(Employee.id.in_(subquery))

        query = query.limit(limit).offset(offset)
        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def get_employee(
        session: AsyncSession,
        employee_id: UUID,
        scoped_ids: set[UUID] | None = None,
    ) -> Employee:
        if scoped_ids is not None and employee_id not in scoped_ids:
            raise AppError(
                code="OUT_OF_SCOPE",
                message="Employee is out of your reporting scope.",
                status_code=403,
            )

        query = select(Employee).where(Employee.id == employee_id)
        result = await session.execute(query)
        employee = result.scalar_one_or_none()
        if not employee:
            raise AppError(code="NOT_FOUND", message="Employee not found.", status_code=404)
        return employee

    @staticmethod
    async def check_tally_id(
        session: AsyncSession,
        tally_id: str,
        exclude_employee_id: UUID | None = None,
    ) -> TallyIdCheckResponse:
        """Check whether a tally_id is available and whether it was ever previously used."""
        clean_id = tally_id.strip()
        emp_stmt = select(Employee).where(Employee.tally_id == clean_id)
        if exclude_employee_id is not None:
            emp_stmt = emp_stmt.where(Employee.id != exclude_employee_id)
        existing_emp = (await session.execute(emp_stmt)).scalar_one_or_none()

        user_stmt = select(User).where(User.username == clean_id)
        if exclude_employee_id is not None:
            user_stmt = user_stmt.where(
                or_(User.employee_id.is_(None), User.employee_id != exclude_employee_id)
            )
        existing_user = (await session.execute(user_stmt)).scalar_one_or_none()

        available = existing_emp is None and existing_user is None

        # Check historical CHANGE_TALLY_ID audit logs for previous usage of this tally_id
        audit_stmt = (
            select(AuditLog)
            .where(AuditLog.action == "CHANGE_TALLY_ID")
            .order_by(AuditLog.created_at.desc())
        )
        audit_rows = (await session.execute(audit_stmt)).scalars().all()
        previous_uses: list[TallyIdPreviousUse] = []
        for log in audit_rows:
            d = log.diff or {}
            if str(d.get("old_tally_id", "")).strip() == clean_id:
                previous_uses.append(
                    TallyIdPreviousUse(
                        employee_id=str(log.entity_id),
                        employee_name=d.get("employee_name"),
                        new_tally_id=d.get("new_tally_id"),
                        changed_at=log.created_at,
                    )
                )

        return TallyIdCheckResponse(
            tally_id=clean_id,
            available=available,
            in_use_by_employee_id=existing_emp.id if existing_emp else None,
            in_use_by_name=existing_emp.name if existing_emp else None,
            previously_used=len(previous_uses) > 0,
            previous_uses=previous_uses,
        )

    @staticmethod
    async def change_tally_id(
        session: AsyncSession,
        employee_id: UUID,
        request: TallyIdChangeRequest,
        actor_user_id: UUID,
        actor_role: str,
    ) -> Employee:
        """Admin changes an employee's tally_id (e.g. temporary -> permanent) and linked login username."""
        new_id = request.new_tally_id.strip()
        if not new_id:
            raise AppError(
                code="VALIDATION_ERROR",
                message="New Tally ID cannot be empty.",
                status_code=400,
            )
        if not request.reason or not request.reason.strip():
            raise AppError(
                code="REASON_REQUIRED",
                message="A reason for changing the Tally ID is required.",
                status_code=400,
            )

        employee = await session.get(Employee, employee_id)
        if not employee:
            raise AppError(code="NOT_FOUND", message="Employee not found.", status_code=404)
        if employee.role == "ADMIN" or employee.tally_id == "ADMIN001":
            raise AppError(
                code="FORBIDDEN",
                message="System admin account Tally ID cannot be changed.",
                status_code=400,
            )
        if employee.tally_id == new_id:
            raise AppError(
                code="VALIDATION_ERROR",
                message="New Tally ID is identical to the current Tally ID.",
                status_code=400,
            )

        check = await OrgService.check_tally_id(session, new_id, exclude_employee_id=employee.id)
        if not check.available:
            raise AppError(
                code="DUPLICATE_TALLY_ID",
                message=f"Tally ID '{new_id}' is already assigned to another account.",
                status_code=409,
            )
        if check.previously_used and not request.confirm_reuse:
            prev = check.previous_uses[0]
            raise AppError(
                code="TALLY_ID_PREVIOUSLY_USED",
                message=(
                    f"Tally ID '{new_id}' was previously assigned to "
                    f"{prev.employee_name or prev.employee_id} (changed to {prev.new_tally_id}). "
                    "Confirm reuse explicitly to proceed."
                ),
                status_code=409,
            )

        old_id = employee.tally_id
        employee.tally_id = new_id
        employee.version += 1

        # Update linked User.username atomically (active JWT sessions remain valid by UUID)
        user_stmt = select(User).where(
            or_(User.employee_id == employee.id, User.username == old_id)
        )
        linked_user = (await session.execute(user_stmt)).scalars().first()
        if linked_user:
            linked_user.username = new_id

        await session.flush()

        await AuditService.log_action(
            session=session,
            action="CHANGE_TALLY_ID",
            entity_type="employee",
            entity_id=str(employee.id),
            diff={
                "old_tally_id": old_id,
                "new_tally_id": new_id,
                "employee_name": employee.name,
                "reused_historical_id": check.previously_used,
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason=request.reason.strip(),
        )
        await event_bus.publish(EmployeeProfileChanged(employee_id=employee.id), session=session)
        return employee

    @staticmethod
    async def count_active_direct_reports(session: AsyncSession, manager_id: UUID) -> int:
        """Count distinct active employees who report directly to manager_id."""
        stmt = (
            select(func.count(func.distinct(EmployeeReportingLine.employee_id)))
            .join(Employee, Employee.id == EmployeeReportingLine.employee_id)
            .where(
                EmployeeReportingLine.manager_id == manager_id,
                EmployeeReportingLine.is_active.is_(True),
                Employee.is_active.is_(True),
            )
        )
        return int((await session.execute(stmt)).scalar_one() or 0)

    @staticmethod
    async def create_employee(
        session: AsyncSession,
        data: EmployeeCreate,
        actor_user_id: UUID,
        actor_role: str,
    ) -> tuple[Employee, User]:
        """The employee and its account, on the company default password (owner, 7 Dec 2026)."""
        clean_tally = data.tally_id.strip()
        if data.role.strip().upper() == "ADMIN":
            raise AppError(
                code="ADMIN_ROLE_RESERVED",
                message=(
                    "Cannot create an employee with role ADMIN. "
                    "The system administrator (ADMIN001) is a single standalone account."
                ),
                status_code=400,
            )
        if clean_tally.upper() == "ADMIN001":
            raise AppError(
                code="RESERVED_TALLY_ID",
                message="Tally ID 'ADMIN001' is reserved for the standalone system administrator.",
                status_code=400,
            )
        check = await OrgService.check_tally_id(session, clean_tally)
        if not check.available:
            raise AppError(
                code="DUPLICATE_TALLY_ID",
                message=f"Employee with ID '{clean_tally}' already exists.",
                status_code=409,
            )
        if check.previously_used and not data.confirm_reuse:
            prev = check.previous_uses[0]
            raise AppError(
                code="TALLY_ID_PREVIOUSLY_USED",
                message=(
                    f"Tally ID '{clean_tally}' was previously assigned to "
                    f"{prev.employee_name or prev.employee_id} (changed to {prev.new_tally_id}). "
                    "Confirm reuse explicitly to create an employee with this ID."
                ),
                status_code=409,
            )

        if (
            accommodation_answer_required(data.role)
            and data.accommodation_id is None
            and not data.self_accommodation
        ):
            raise AppError(
                code=ACCOMMODATION_CHOICE_REQUIRED,
                message=(
                    "Choose the worker's accommodation, or Self accommodation if the company "
                    "doesn't house them."
                ),
                status_code=422,
            )
        await OrgService._check_role_fit(
            session, data.role, data.staff_grade_description, data.is_driver
        )
        if data.self_accommodation and data.accommodation_id is not None:
            raise AppError(
                code="VALIDATION_ERROR",
                message="Choose an accommodation or Self accommodation, not both.",
                status_code=422,
            )

        grade_code = await LookupService.ensure_value(session, GRADE_CODE, data.grade_code)
        staff_type = await LookupService.ensure_value(
            session, STAFF_GRADE_DESCRIPTION, data.staff_grade_description
        )
        employee = Employee(
            tally_id=clean_tally,
            name=data.name,
            phone=data.phone,
            email=data.email,
            role=data.role,
            grade_code=grade_code,
            staff_grade_description=staff_type,
            accommodation_id=data.accommodation_id,
            weekly_off_day=data.weekly_off_day,
            is_driver=data.is_driver,
            country=data.country,
            break_override_minutes=data.break_override_minutes,
            join_date=data.join_date,
            employment_end_date=data.employment_end_date,
        )
        session.add(employee)
        await session.flush()

        # Linked account on the company default password (owner, 7 Dec 2026).
        user = await create_account_on_default(session, employee)

        await AuditService.log_action(
            session=session,
            action="CREATE_EMPLOYEE",
            entity_type="employee",
            entity_id=str(employee.id),
            diff={"tally_id": employee.tally_id, "name": employee.name, "role": employee.role},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return employee, user

    @staticmethod
    async def update_employee(
        session: AsyncSession,
        employee_id: UUID,
        data: EmployeeUpdate,
        scoped_ids: set[UUID] | None,
        actor_user_id: UUID,
        actor_role: str,
    ) -> Employee:
        employee = await OrgService.get_employee(session, employee_id, scoped_ids)

        if employee.version != data.version:
            raise AppError(
                code="VERSION_CONFLICT",
                message="Employee record was modified by another request.",
                status_code=409,
            )

        if data.role is not None and data.role.strip().upper() == "ADMIN":
            raise AppError(
                code="ADMIN_ROLE_RESERVED",
                message=(
                    "Cannot assign role ADMIN to an employee. "
                    "The system administrator (ADMIN001) is a single standalone account."
                ),
                status_code=400,
            )

        if (
            "country" in data.model_fields_set
            and data.country is not None
            and data.country != employee.country
        ):
            # A move dates the country, so past days and payroll keep the old one (DEC-86).
            raise AppError(
                code="COUNTRY_MOVE_REQUIRED",
                message=(
                    "A worker's country changes only through a move from the 1st of a month, "
                    "with their salary in the new currency (Employee › Profile › Move to another "
                    "country; POST /employees/{id}/country-move). A country entered by mistake, "
                    "on a worker with no attendance or payroll yet, is corrected instead "
                    "(Profile › Correct the country; POST /employees/{id}/country-correction)."
                ),
                status_code=422,
            )

        if "join_date" in data.model_fields_set and data.join_date is None:
            # Owner, 22 Dec 2026: the join date is required and never guessed.
            raise AppError(
                code="JOIN_DATE_REQUIRED",
                message="The join date can't be cleared: payroll pays from it. Enter the right date instead.",
                status_code=422,
            )

        diff: dict[str, Any] = {}
        # Apply fields
        for field, value in data.model_dump(
            exclude_unset=True, exclude={"version", "effective_from"}
        ).items():
            if field == "grade_code":
                value = await LookupService.ensure_value(
                    session, GRADE_CODE, value, current=employee.grade_code
                )
            elif field == "staff_grade_description":
                value = await LookupService.ensure_value(
                    session,
                    STAFF_GRADE_DESCRIPTION,
                    value,
                    current=employee.staff_grade_description,
                )
            old_val = getattr(employee, field)
            if old_val != value:
                diff[field] = {"old": str(old_val), "new": str(value)}
                setattr(employee, field, value)

        if {"role", "staff_grade_description", "is_driver"} & diff.keys():
            await OrgService._check_role_fit(
                session,
                employee.role,
                employee.staff_grade_description,
                employee.is_driver,
                check_designation=bool({"role", "staff_grade_description"} & diff.keys()),
                check_driver=bool({"role", "is_driver"} & diff.keys()),
            )

        # The last working day can't be before the join date (DEC-90): payroll would have no
        # day employed to pay.
        if (
            employee.join_date is not None
            and employee.employment_end_date is not None
            and employee.employment_end_date < employee.join_date
        ):
            raise AppError(
                code="VALIDATION_ERROR",
                message=(
                    f"The last working day ({employee.employment_end_date.isoformat()}) is "
                    f"before the join date ({employee.join_date.isoformat()})."
                ),
                status_code=400,
            )

        employee.version += 1
        await session.flush()

        if diff:
            await AuditService.log_action(
                session=session,
                action="UPDATE_EMPLOYEE",
                entity_type="employee",
                entity_id=str(employee.id),
                diff=diff,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )
            await event_bus.publish(
                EmployeeProfileChanged(employee_id=employee.id), session=session
            )
        return employee

    @staticmethod
    async def bulk_update(
        session: AsyncSession,
        request: EmployeeBulkUpdateRequest,
        scoped_ids: set[UUID] | None,
        actor_user_id: UUID,
        actor_role: str,
    ) -> int:
        """Bulk update accommodation, break override, or weekly off day (BR-EM-10)."""
        count = 0
        for emp_id in request.employee_ids:
            if scoped_ids is not None and emp_id not in scoped_ids:
                continue

            query = select(Employee).where(Employee.id == emp_id)
            res = await session.execute(query)
            employee = res.scalar_one_or_none()
            if not employee:
                continue

            diff: dict[str, Any] = {}
            if request.changes.accommodation_id is not None:
                diff["accommodation_id"] = str(request.changes.accommodation_id)
                employee.accommodation_id = request.changes.accommodation_id
            if request.changes.break_override_minutes is not None:
                diff["break_override_minutes"] = request.changes.break_override_minutes
                employee.break_override_minutes = request.changes.break_override_minutes
            if request.changes.weekly_off_day is not None:
                diff["weekly_off_day"] = request.changes.weekly_off_day
                employee.weekly_off_day = request.changes.weekly_off_day

            if diff:
                employee.version += 1
                await session.flush()
                await AuditService.log_action(
                    session=session,
                    action="BULK_UPDATE_EMPLOYEE",
                    entity_type="employee",
                    entity_id=str(employee.id),
                    diff=diff,
                    actor_user_id=actor_user_id,
                    actor_role=actor_role,
                    reason="Bulk update action",
                )
                await event_bus.publish(
                    EmployeeProfileChanged(employee_id=employee.id), session=session
                )
                count += 1
        return count

    @staticmethod
    async def change_grade(
        session: AsyncSession,
        employee_id: UUID,
        request: GradeChangeRequest,
        actor_user_id: UUID,
        actor_role: str,
    ) -> Employee:
        employee = await OrgService.get_employee(session, employee_id)
        request.new_grade_code = (
            await LookupService.ensure_value(
                session, GRADE_CODE, request.new_grade_code, current=employee.grade_code
            )
            or request.new_grade_code
        )
        old_grade = employee.grade_code

        employee.grade_code = request.new_grade_code
        employee.version += 1
        await session.flush()

        history = EmployeeGradeHistory(
            employee_id=employee.id,
            old_grade_code=old_grade,
            new_grade_code=request.new_grade_code,
            effective_from=request.effective_from,
            changed_by_user_id=actor_user_id,
            reason=request.reason,
        )
        session.add(history)
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="CHANGE_GRADE",
            entity_type="employee",
            entity_id=str(employee.id),
            diff={"old_grade": old_grade, "new_grade": request.new_grade_code},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason=request.reason,
        )
        return employee

    @staticmethod
    async def _validated_profile_values(
        session: AsyncSession, employee: Employee, request: EmployeeProfileDetailsUpdate
    ) -> dict[str, str]:
        """The requested profile values that differ from the employee's current ones.

        Keys: GRADE_CODE, STAFF_GRADE_DESCRIPTION, IS_DRIVER ("true"/"false"). Raises the
        same errors as an immediate change (managed lists DEC-60; staff type locked for
        staff roles, meeting 19 Nov).
        """
        values: dict[str, str] = {}
        new_grade = await LookupService.ensure_value(
            session, GRADE_CODE, request.grade_code, current=employee.grade_code
        )
        if new_grade is not None and new_grade != employee.grade_code:
            values["GRADE_CODE"] = new_grade
        raw_sgd = (request.staff_grade_description or "").strip()
        if raw_sgd:
            if value_key(raw_sgd) != value_key(employee.staff_grade_description or ""):
                OrgService._check_sgd_unlocked(employee)
            # Managed list (DEC-60); the current value stays valid even if deactivated.
            new_sgd = await LookupService.ensure_value(
                session,
                STAFF_GRADE_DESCRIPTION,
                raw_sgd,
                current=employee.staff_grade_description,
            )
            if new_sgd is not None and new_sgd != employee.staff_grade_description:
                values["STAFF_GRADE_DESCRIPTION"] = new_sgd
        if request.is_driver is not None and request.is_driver != employee.is_driver:
            values["IS_DRIVER"] = "true" if request.is_driver else "false"
        await OrgService._check_role_fit(
            session,
            employee.role,
            values.get("STAFF_GRADE_DESCRIPTION"),
            values.get("IS_DRIVER") == "true",
        )
        return values

    @staticmethod
    async def _check_role_fit(
        session: AsyncSession,
        role: str | None,
        designation: str | None,
        is_driver: bool,
        *,
        check_designation: bool = True,
        check_driver: bool = True,
    ) -> None:
        """Refuse a driver flag or a designation the role doesn't fit (owner, 2 Jan 2027).

        Drivers: Workers, Supervisors, Superintendents. Designations: the roles set in Managed
        Lists (none set: every role). Only the parts that changed are checked, so an older record
        that doesn't fit can still be edited otherwise.
        """
        if check_driver and is_driver and not can_be_driver(role):
            raise AppError(
                code=DRIVER_NOT_FOR_ROLE,
                message=f"A {role_label(role)} can't be a designated driver.",
                status_code=422,
            )
        if check_designation and designation:
            roles = await LookupService.designation_roles(session, designation)
            if not designation_fits(role, roles):
                raise AppError(
                    code=DESIGNATION_NOT_FOR_ROLE,
                    message=(
                        f"{designation} is not a designation for a {role_label(role)} "
                        f"(it is for: {', '.join(r.title() for r in roles)})."
                    ),
                    status_code=422,
                )

    @staticmethod
    def _check_sgd_unlocked(employee: Employee) -> None:
        # Client meeting 19 Nov: Staff Grade Description is locked for staff roles.
        if employee.role in ("SUPERVISOR", "SUPERINTENDENT", "ENGINEER"):
            raise AppError(
                code="STAFF_GRADE_DESCRIPTION_LOCKED",
                message=f"Staff Grade Description cannot be changed for a {employee.role.title()}.",
                status_code=422,
            )

    @staticmethod
    def _apply_profile_values(
        session: AsyncSession,
        employee: Employee,
        values: dict[str, str],
        effective_from: date,
        changed_by_user_id: UUID,
        reason: str,
        actor_role: str | None,
    ) -> dict[str, Any]:
        """Set the values on the employee and write the attribute history; returns the diff."""
        diff: dict[str, Any] = {}
        for attribute, value in values.items():
            new_value = value
            if attribute == "STAFF_GRADE_DESCRIPTION":
                old: str | None = employee.staff_grade_description
                employee.staff_grade_description = value
                diff["staff_grade_description"] = {"old": old, "new": value}
            elif attribute == "GRADE_CODE":
                old = employee.grade_code
                employee.grade_code = value
                diff["grade_code"] = {"old": old, "new": value}
                # Also keep EmployeeGradeHistory in sync for backward compatibility
                session.add(
                    EmployeeGradeHistory(
                        employee_id=employee.id,
                        old_grade_code=old,
                        new_grade_code=value,
                        effective_from=effective_from,
                        changed_by_user_id=changed_by_user_id,
                        reason=reason,
                    )
                )
            elif attribute == "IS_DRIVER":
                new_drv = value == "true"
                old = str(employee.is_driver)
                employee.is_driver = new_drv
                new_value = str(new_drv)
                diff["is_driver"] = {"old": old, "new": new_value}
            elif attribute == COUNTRY_ATTRIBUTE:
                # The history row below is also what dates the country (country_history).
                old = employee.country
                employee.country = value
                diff["country"] = {"old": old, "new": value}
            else:  # pragma: no cover - guarded by the table's check constraint
                continue
            session.add(
                EmployeeAttributeHistory(
                    employee_id=employee.id,
                    attribute_name=attribute,
                    old_value=old,
                    new_value=new_value,
                    effective_from=effective_from,
                    changed_by_user_id=changed_by_user_id,
                    reason=reason,
                    actor_role=actor_role,
                )
            )
        if diff:
            employee.version += 1
        return diff

    @staticmethod
    async def update_profile_details(
        session: AsyncSession,
        employee_id: UUID,
        request: EmployeeProfileDetailsUpdate,
        actor_user_id: UUID,
        actor_role: str,
    ) -> Employee:
        """Change grade code, staff type or driver status now, or from a future date.

        A future ``effective_from`` stores the changes as PENDING; the daily job applies them
        on that date (``apply_due_profile_changes``). The employee is unchanged until then.
        """
        employee = await OrgService.get_employee(session, employee_id)
        today = site_today(employee.country)
        eff_from = request.effective_from or today
        # Validated in both cases, so a future change fails now rather than on the day.
        values = await OrgService._validated_profile_values(session, employee, request)

        if eff_from > today:
            await OrgService._schedule_profile_values(
                session, employee, request, eff_from, actor_user_id, actor_role
            )
            return employee

        diff = OrgService._apply_profile_values(
            session, employee, values, eff_from, actor_user_id, request.reason, actor_role
        )
        if diff:
            await session.flush()
            await AuditService.log_action(
                session=session,
                action="UPDATE_EMPLOYEE_PROFILE_DETAILS",
                entity_type="employee",
                entity_id=str(employee.id),
                diff=diff,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                reason=request.reason,
            )
        return employee

    @staticmethod
    async def _schedule_profile_values(
        session: AsyncSession,
        employee: Employee,
        request: EmployeeProfileDetailsUpdate,
        eff_from: date,
        actor_user_id: UUID,
        actor_role: str,
    ) -> list[PendingProfileChange]:
        """Store each requested value as a PENDING change from ``eff_from``.

        A value equal to the current one is still stored when an earlier pending change of the
        same attribute would otherwise stand (to change a grade back, for example). A request
        for the same employee, attribute and date replaces the earlier PENDING row.
        """
        requested: dict[str, str] = {}
        if request.grade_code:
            requested["GRADE_CODE"] = (
                await LookupService.ensure_value(
                    session, GRADE_CODE, request.grade_code, current=employee.grade_code
                )
                or request.grade_code
            )
        raw_sgd = (request.staff_grade_description or "").strip()
        if raw_sgd:
            requested["STAFF_GRADE_DESCRIPTION"] = (
                await LookupService.ensure_value(
                    session,
                    STAFF_GRADE_DESCRIPTION,
                    raw_sgd,
                    current=employee.staff_grade_description,
                )
                or raw_sgd
            )
        if request.is_driver is not None:
            requested["IS_DRIVER"] = "true" if request.is_driver else "false"

        current = {
            "GRADE_CODE": employee.grade_code or "",
            "STAFF_GRADE_DESCRIPTION": employee.staff_grade_description or "",
            "IS_DRIVER": "true" if employee.is_driver else "false",
        }
        pending = await OrgService.list_pending_profile_changes(session, employee.id)
        created: list[PendingProfileChange] = []
        for attribute, value in requested.items():
            earlier = [p for p in pending if p.attribute_name == attribute]
            if value == current[attribute] and not earlier:
                continue
            for p in earlier:
                if p.effective_from == eff_from:
                    p.status = "CANCELLED"
                    p.resolved_at = datetime.now(UTC)
                    p.cancelled_by_user_id = actor_user_id
                    p.failure_reason = "Replaced by a newer request for the same date."
            await session.flush()
            change = PendingProfileChange(
                employee_id=employee.id,
                attribute_name=attribute,
                new_value=value,
                effective_from=eff_from,
                status="PENDING",
                reason=request.reason,
                requested_by_user_id=actor_user_id,
                actor_role=actor_role,
            )
            session.add(change)
            created.append(change)
        if created:
            await session.flush()
            await AuditService.log_action(
                session=session,
                action="SCHEDULE_PROFILE_CHANGE",
                entity_type="employee",
                entity_id=str(employee.id),
                diff={
                    c.attribute_name.lower(): {
                        "new": c.new_value,
                        "effective_from": c.effective_from.isoformat(),
                    }
                    for c in created
                },
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                reason=request.reason,
            )
        return created

    @staticmethod
    async def list_pending_profile_changes(
        session: AsyncSession, employee_id: UUID, include_resolved: bool = False
    ) -> list[PendingProfileChange]:
        """Future-dated changes of one employee, by date (resolved ones too if asked)."""
        stmt = select(PendingProfileChange).where(PendingProfileChange.employee_id == employee_id)
        if not include_resolved:
            stmt = stmt.where(PendingProfileChange.status == "PENDING")
        stmt = stmt.order_by(PendingProfileChange.effective_from, PendingProfileChange.created_at)
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def cancel_pending_profile_change(
        session: AsyncSession,
        employee_id: UUID,
        change_id: UUID,
        actor_user_id: UUID,
        actor_role: str,
    ) -> PendingProfileChange:
        change = await session.get(PendingProfileChange, change_id)
        if change is None or change.employee_id != employee_id:
            raise AppError(code="NOT_FOUND", message="Pending change not found.", status_code=404)
        if change.status != "PENDING":
            raise AppError(
                code="CONFLICT",
                message=f"This change is already {change.status.lower()}.",
                status_code=409,
            )
        change.status = "CANCELLED"
        change.resolved_at = datetime.now(UTC)
        change.cancelled_by_user_id = actor_user_id
        await session.flush()
        await AuditService.log_action(
            session=session,
            action="CANCEL_PROFILE_CHANGE",
            entity_type="employee",
            entity_id=str(employee_id),
            diff={
                change.attribute_name.lower(): {
                    "new": change.new_value,
                    "effective_from": change.effective_from.isoformat(),
                }
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return change

    @staticmethod
    async def apply_due_profile_changes(
        session: AsyncSession,
        today: date | None = None,
        employee_ids: Collection[UUID] | None = None,
    ) -> dict[str, int]:
        """Daily job: apply PENDING changes whose date has come (each employee's site date).

        Applied in date order, through the same path as an immediate change, and audited as
        APPLY_PROFILE_CHANGE (actor: the Admin who asked for it, role SYSTEM). A value that is
        no longer valid on the day (an inactive grade code or staff type, a staff type now
        locked by the role) marks the change FAILED with the reason; the employee is unchanged.
        ``today`` overrides the site date (tests). ``employee_ids`` limits it to those
        employees: attendance recalculation and roster materialisation call it first, so a
        change effective today is in force before they read the profile, even when the
        worker hasn't ticked yet or the hosting runs no worker. Rows are locked with SKIP
        LOCKED, so the worker and a request never apply the same change twice.
        """
        if employee_ids is not None and not employee_ids:
            return {"applied": 0, "failed": 0}
        # Site dates are at most one day ahead of the UTC date.
        horizon = today or (get_system_clock().now().date() + timedelta(days=1))
        stmt = (
            select(PendingProfileChange, Employee)
            .join(Employee, PendingProfileChange.employee_id == Employee.id)
            .where(
                PendingProfileChange.status == "PENDING",
                PendingProfileChange.effective_from <= horizon,
            )
            .order_by(PendingProfileChange.effective_from, PendingProfileChange.created_at)
            .with_for_update(of=PendingProfileChange, skip_locked=True)
        )
        if employee_ids is not None:
            stmt = stmt.where(PendingProfileChange.employee_id.in_(list(employee_ids)))
        due_rows = (await session.execute(stmt)).all()
        applied = failed = 0
        for change, employee in due_rows:
            site_day = today or site_today(employee.country)
            if change.effective_from > site_day:
                continue
            try:
                async with session.begin_nested():
                    values = await OrgService._revalidated_value(session, employee, change)
                    diff = OrgService._apply_profile_values(
                        session,
                        employee,
                        values,
                        change.effective_from,
                        change.requested_by_user_id,
                        change.reason,
                        change.actor_role,
                    )
                    change.status = "APPLIED"
                    change.resolved_at = datetime.now(UTC)
                    await session.flush()
                    if change.attribute_name == COUNTRY_ATTRIBUTE and diff:
                        await OrgService._publish_country_move(session, employee.id)
                    await AuditService.log_action(
                        session=session,
                        action="APPLY_PROFILE_CHANGE",
                        entity_type="employee",
                        entity_id=str(employee.id),
                        diff=diff or {change.attribute_name.lower(): {"unchanged": True}},
                        actor_user_id=change.requested_by_user_id,
                        actor_role="SYSTEM",
                        reason=change.reason,
                    )
                applied += 1
            except AppError as exc:
                change.status = "FAILED"
                change.resolved_at = datetime.now(UTC)
                change.failure_reason = str(exc.detail)[:500]
                await session.flush()
                await AuditService.log_action(
                    session=session,
                    action="FAIL_PROFILE_CHANGE",
                    entity_type="employee",
                    entity_id=str(employee.id),
                    diff={
                        change.attribute_name.lower(): {
                            "new": change.new_value,
                            "error": change.failure_reason,
                        }
                    },
                    actor_role="SYSTEM",
                    reason=change.reason,
                )
                failed += 1
        return {"applied": applied, "failed": failed}

    @staticmethod
    async def _revalidated_value(
        session: AsyncSession, employee: Employee, change: PendingProfileChange
    ) -> dict[str, str]:
        """The change's value checked again on the day it applies; {} when nothing changes."""
        if change.attribute_name == "GRADE_CODE":
            value = await LookupService.ensure_value(
                session, GRADE_CODE, change.new_value, current=employee.grade_code
            )
            return {} if value in (None, employee.grade_code) else {"GRADE_CODE": value}
        if change.attribute_name == "STAFF_GRADE_DESCRIPTION":
            if value_key(change.new_value) != value_key(employee.staff_grade_description or ""):
                OrgService._check_sgd_unlocked(employee)
            value = await LookupService.ensure_value(
                session,
                STAFF_GRADE_DESCRIPTION,
                change.new_value,
                current=employee.staff_grade_description,
            )
            if value in (None, employee.staff_grade_description):
                return {}
            await OrgService._check_role_fit(session, employee.role, value, False)
            return {"STAFF_GRADE_DESCRIPTION": value}
        if change.attribute_name == COUNTRY_ATTRIBUTE:
            target = get_country(change.new_value)
            if target is None:
                raise AppError(
                    code="COUNTRY_UNKNOWN",
                    message=f"Country {change.new_value} is no longer in the country list.",
                    status_code=422,
                )
            return {} if target.code == employee.country else {COUNTRY_ATTRIBUTE: target.code}
        new_drv = change.new_value == "true"
        if new_drv == employee.is_driver:
            return {}
        await OrgService._check_role_fit(session, employee.role, None, new_drv)
        return {"IS_DRIVER": change.new_value}

    # --- Country moves (DEC-86) ---
    @staticmethod
    async def move_country(
        session: AsyncSession,
        employee_id: UUID,
        country: str,
        effective_from: date,
        reason: str,
        actor_user_id: UUID,
        actor_role: str,
    ) -> tuple[Employee, PendingProfileChange | None]:
        """Move a worker to another country from the 1st of a month (owner, 11 Dec 2026).

        The 1st of the current month only when today is the 1st, else a later month, so a
        payroll month (DEC-79) is never split between two countries and nothing in the past
        changes. Today's move applies now; a later one waits as a PENDING change for the daily
        job (DEC-68). The salary in the new currency is the caller's part (the API route), in the
        same transaction. Returns the employee and the pending change (None when applied now).
        """
        employee = await OrgService.get_employee(session, employee_id)
        target = get_country(country)
        if target is None:  # pragma: no cover - CountryCode validates the request first
            raise AppError(code="COUNTRY_UNKNOWN", message=f"Unknown country {country}.")
        if target.code == employee.country:
            raise AppError(
                code="COUNTRY_UNCHANGED",
                message=f"{employee.tally_id} is already in {target.name}.",
                status_code=422,
            )
        today = site_today(employee.country)
        earliest = today if today.day == 1 else compute_next_payroll_month_start(today)
        if effective_from.day != 1:
            raise AppError(
                code="COUNTRY_MOVE_NOT_MONTH_START",
                message=(
                    "A move takes effect on the 1st of a month, so a payroll month is never "
                    f"split between two countries. The earliest is {earliest.isoformat()}."
                ),
                status_code=422,
            )
        if effective_from < today:
            raise AppError(
                code="COUNTRY_MOVE_IN_PAST",
                message=(
                    "A move can't be dated in the past: past days and payroll keep the country "
                    f"they had. The earliest is {earliest.isoformat()}."
                ),
                status_code=422,
            )
        pending = [
            p
            for p in await OrgService.list_pending_profile_changes(session, employee.id)
            if p.attribute_name == COUNTRY_ATTRIBUTE
        ]
        if pending:
            p = pending[0]
            raise AppError(
                code="COUNTRY_MOVE_PENDING",
                message=(
                    f"A move to {p.new_value} from {p.effective_from.isoformat()} is already "
                    "pending. Cancel it first."
                ),
                status_code=409,
            )

        if effective_from == today:
            diff = OrgService._apply_profile_values(
                session,
                employee,
                {COUNTRY_ATTRIBUTE: target.code},
                effective_from,
                actor_user_id,
                reason,
                actor_role,
            )
            await session.flush()
            await AuditService.log_action(
                session=session,
                action="MOVE_EMPLOYEE_COUNTRY",
                entity_type="employee",
                entity_id=str(employee.id),
                diff={**diff, "effective_from": effective_from.isoformat()},
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                reason=reason,
            )
            await OrgService._publish_country_move(session, employee.id)
            return employee, None

        change = PendingProfileChange(
            employee_id=employee.id,
            attribute_name=COUNTRY_ATTRIBUTE,
            new_value=target.code,
            effective_from=effective_from,
            status="PENDING",
            reason=reason,
            requested_by_user_id=actor_user_id,
            actor_role=actor_role,
        )
        session.add(change)
        await session.flush()
        await AuditService.log_action(
            session=session,
            action="SCHEDULE_PROFILE_CHANGE",
            entity_type="employee",
            entity_id=str(employee.id),
            diff={
                "country": {
                    "old": employee.country,
                    "new": target.code,
                    "effective_from": effective_from.isoformat(),
                }
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason=reason,
        )
        return employee, change

    @staticmethod
    async def _publish_country_move(session: AsyncSession, employee_id: UUID) -> None:
        """Phones get the new profile and day plans (holidays, rules) of the new country."""
        await event_bus.publish(EmployeeProfileChanged(employee_id=employee_id), session=session)
        await event_bus.publish(EmployeeCountryChanged(employee_id=employee_id), session=session)

    @staticmethod
    async def correct_country(
        session: AsyncSession,
        employee: Employee,
        country: str,
        reason: str,
        actor_user_id: UUID | None,
        actor_role: str,
        details: dict[str, Any],
    ) -> None:
        """Correct a country entered by mistake (DEC-87): in place, with no COUNTRY history row,
        so every day reads the new one. The caller (``fw.modules.payroll.correct_country``)
        first checks that nothing depends on the old country. Audited as
        CORRECT_EMPLOYEE_COUNTRY with ``details``; phones get the profile and day plans again.
        """
        old = employee.country
        employee.country = country
        employee.version += 1
        await session.flush()
        await AuditService.log_action(
            session=session,
            action="CORRECT_EMPLOYEE_COUNTRY",
            entity_type="employee",
            entity_id=str(employee.id),
            diff={"country": {"old": old, "new": country}, **details},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason=reason,
        )
        await OrgService._publish_country_move(session, employee.id)

    @staticmethod
    async def list_attribute_history(
        session: AsyncSession,
        employee_id: UUID,
    ) -> list[EmployeeAttributeHistoryRead]:
        """List attribute change history for an employee."""
        stmt = (
            select(EmployeeAttributeHistory)
            .where(EmployeeAttributeHistory.employee_id == employee_id)
            .order_by(EmployeeAttributeHistory.created_at.desc())
        )
        res = await session.execute(stmt)
        return [EmployeeAttributeHistoryRead.model_validate(h) for h in res.scalars().all()]

    # --- Reporting Lines ---
    @staticmethod
    async def list_reporting_lines(
        session: AsyncSession,
        employee_id: UUID,
    ) -> list[ReportingLineRead]:
        """List all active direct and upstream reporting lines for an employee (full management chain)."""
        all_lines_query = select(EmployeeReportingLine).where(
            EmployeeReportingLine.is_active == True  # noqa: E712
        )
        all_lines = (await session.execute(all_lines_query)).scalars().all()

        emp_query = select(Employee)
        emp_map = {e.id: e for e in (await session.execute(emp_query)).scalars().all()}

        upwards: dict[UUID, list[EmployeeReportingLine]] = {}
        for line_item in all_lines:
            upwards.setdefault(line_item.employee_id, []).append(line_item)

        visited: set[UUID] = set()
        result_lines: list[ReportingLineRead] = []

        def traverse(curr_emp_id: UUID, is_direct: bool, via_name: str | None = None) -> None:
            for line in upwards.get(curr_emp_id, []):
                if line.manager_id in visited or line.manager_id == employee_id:
                    continue
                visited.add(line.manager_id)
                mgr = emp_map.get(line.manager_id)
                result_lines.append(
                    ReportingLineRead(
                        id=line.id,
                        employee_id=employee_id,
                        manager_id=line.manager_id,
                        manager_name=mgr.name if mgr else None,
                        manager_tally_id=mgr.tally_id if mgr else None,
                        relationship=line.relationship,
                        notes=line.notes,
                        created_at=line.created_at,
                        is_active=line.is_active,
                        is_direct=is_direct,
                        via_name=via_name,
                    )
                )
                if mgr:
                    traverse(mgr.id, False, mgr.name)

        traverse(employee_id, is_direct=True, via_name=None)
        return result_lines

    @staticmethod
    async def add_reporting_line(
        session: AsyncSession,
        employee_id: UUID,
        data: ReportingLineCreate,
        actor_user_id: UUID,
        actor_role: str,
    ) -> ReportingLineRead:
        emp = await session.get(Employee, employee_id)
        if not emp:
            raise AppError(
                code="EMPLOYEE_NOT_FOUND", message="Employee not found.", status_code=404
            )
        mgr = await session.get(Employee, data.manager_id)
        if not mgr:
            raise AppError(code="MANAGER_NOT_FOUND", message="Manager not found.", status_code=404)

        if (
            emp.role == "ADMIN"
            or emp.tally_id == "ADMIN001"
            or mgr.role == "ADMIN"
            or mgr.tally_id == "ADMIN001"
        ):
            raise AppError(
                code="ADMIN_NOT_IN_HIERARCHY",
                message="Admin accounts are system superusers and cannot participate in the employee hierarchy.",
                status_code=400,
            )

        # Load active reporting lines for cycle and constraint validation
        query = select(
            EmployeeReportingLine.employee_id,
            EmployeeReportingLine.manager_id,
            EmployeeReportingLine.relationship,
        ).where(EmployeeReportingLine.is_active == True)  # noqa: E712
        result = await session.execute(query)
        existing_links = [
            (str(r.employee_id), str(r.manager_id), r.relationship) for r in result.all()
        ]

        if (str(employee_id), str(data.manager_id), data.relationship) in existing_links:
            raise AppError(
                code="DUPLICATE_REPORTING_LINE",
                message="This reporting line already exists.",
                status_code=409,
            )

        try:
            validate_reporting_link(
                existing_links=existing_links,
                employee_id=str(employee_id),
                manager_id=str(data.manager_id),
                relationship=data.relationship,
                employee_role=emp.role,
                manager_role=mgr.role,
            )
        except HierarchyRuleViolation as e:
            raise AppError(code=e.code, message=e.message, status_code=422) from e

        # Check if an inactive line exists that can be reactivated
        inactive_query = select(EmployeeReportingLine).where(
            EmployeeReportingLine.employee_id == employee_id,
            EmployeeReportingLine.manager_id == data.manager_id,
            EmployeeReportingLine.relationship == data.relationship,
            EmployeeReportingLine.is_active == False,  # noqa: E712
        )
        existing_inactive = (await session.execute(inactive_query)).scalar_one_or_none()

        if existing_inactive:
            link = existing_inactive
            link.is_active = True
            link.deactivated_at = None
            link.deactivated_by = None
            link.notes = data.notes
        else:
            link = EmployeeReportingLine(
                employee_id=employee_id,
                manager_id=data.manager_id,
                relationship=data.relationship,
                notes=data.notes,
                is_active=True,
            )
            session.add(link)

        await session.flush()

        await AuditService.log_action(
            session=session,
            action="ADD_REPORTING_LINE",
            entity_type="employee_reporting_line",
            entity_id=str(link.id),
            diff={
                "employee_id": str(employee_id),
                "manager_id": str(data.manager_id),
                "relationship": data.relationship,
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        await event_bus.publish(EmployeeProfileChanged(employee_id=employee_id), session=session)

        mgr = await session.get(Employee, data.manager_id)
        return ReportingLineRead(
            id=link.id,
            employee_id=link.employee_id,
            manager_id=link.manager_id,
            manager_name=mgr.name if mgr else None,
            manager_tally_id=mgr.tally_id if mgr else None,
            relationship=link.relationship,
            notes=link.notes,
            created_at=link.created_at,
            is_active=link.is_active,
        )

    @staticmethod
    async def remove_reporting_line(
        session: AsyncSession,
        reporting_line_id: UUID,
        actor_user_id: UUID,
        actor_role: str,
    ) -> None:
        query = select(EmployeeReportingLine).where(
            EmployeeReportingLine.id == reporting_line_id,
            EmployeeReportingLine.is_active == True,  # noqa: E712
        )
        result = await session.execute(query)
        link = result.scalar_one_or_none()
        if not link:
            raise AppError(code="NOT_FOUND", message="Reporting line not found.", status_code=404)

        emp_id = link.employee_id
        link.is_active = False
        link.deactivated_at = datetime.now(UTC)
        link.deactivated_by = actor_user_id
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="DEACTIVATE_REPORTING_LINE",
            entity_type="employee_reporting_line",
            entity_id=str(reporting_line_id),
            diff={
                "is_active": {"old": "True", "new": "False"},
                "employee_id": str(link.employee_id),
                "manager_id": str(link.manager_id),
                "relationship": link.relationship,
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

        await event_bus.publish(EmployeeProfileChanged(employee_id=emp_id), session=session)

    # --- Hierarchy Tree ---
    @staticmethod
    async def get_hierarchy_tree(
        session: AsyncSession,
        scoped_ids: set[UUID] | None = None,
    ) -> list[HierarchyTreeNode]:
        """Build hierarchical employee tree."""
        query = select(Employee).where(Employee.is_active == True)  # noqa: E712
        if scoped_ids is not None:
            query = query.where(Employee.id.in_(scoped_ids))
        employees = {emp.id: emp for emp in (await session.execute(query)).scalars().all()}

        # Load active reporting lines
        lines_query = select(EmployeeReportingLine).where(
            EmployeeReportingLine.is_active == True  # noqa: E712
        )
        all_lines = (await session.execute(lines_query)).scalars().all()

        # Build child map
        manager_to_reports: dict[UUID, list[tuple[UUID, str]]] = defaultdict(list)
        has_manager: set[UUID] = set()

        for line in all_lines:
            if line.employee_id in employees and line.manager_id in employees:
                manager_to_reports[line.manager_id].append((line.employee_id, line.relationship))
                has_manager.add(line.employee_id)

        # Roots are employees in scope who don't report to anyone else in scope
        roots = [emp for emp_id, emp in employees.items() if emp_id not in has_manager]

        def build_node(emp: Employee, rel: str | None = None) -> HierarchyTreeNode:
            subordinates = [
                build_node(employees[sub_id], sub_rel)
                for sub_id, sub_rel in manager_to_reports.get(emp.id, [])
            ]
            return HierarchyTreeNode(
                employee=emp,  # type: ignore[arg-type]
                relationship=rel,
                subordinates=subordinates,
            )

        return [build_node(r) for r in roots]

    # --- Hierarchy Violations Audit (Batch 4) ---
    @staticmethod
    async def get_hierarchy_violations(
        session: AsyncSession,
    ) -> list[HierarchyViolationItem]:
        """Audit active reporting lines and return all that violate the fixed crew structure."""
        lines_query = select(EmployeeReportingLine).where(
            EmployeeReportingLine.is_active == True  # noqa: E712
        )
        lines = (await session.execute(lines_query)).scalars().all()

        emp_query = select(Employee)
        employees = {e.id: e for e in (await session.execute(emp_query)).scalars().all()}

        # Map supervisor per worker and leaders per supervisor
        worker_supervisor: dict[UUID, Employee] = {}
        supervisor_leaders: dict[UUID, set[tuple[UUID, str]]] = defaultdict(set)

        for line in lines:
            if line.relationship == "SUPERVISOR":
                emp = employees.get(line.employee_id)
                mgr = employees.get(line.manager_id)
                if emp and mgr:
                    worker_supervisor[emp.id] = mgr
            elif line.relationship in ("SUPERINTENDENT", "ENGINEER"):
                supervisor_leaders[line.employee_id].add((line.manager_id, line.relationship))

        violations: list[HierarchyViolationItem] = []

        for line in lines:
            emp = employees.get(line.employee_id)
            mgr = employees.get(line.manager_id)
            if not emp or not mgr:
                continue

            violation_code: str | None = None
            violation_msg: str | None = None

            if emp.role == "WORKER" and line.relationship in ("SUPERINTENDENT", "ENGINEER"):
                violation_code = "WORKER_DIRECT_LINK_NOT_ALLOWED"
                violation_msg = (
                    f"Worker {emp.tally_id} ({emp.name}) has direct {line.relationship} link to "
                    f"{mgr.tally_id} ({mgr.name}). Workers inherit leadership through their supervisor."
                )
            elif line.relationship == "SUPERVISOR" and emp.role != "WORKER":
                violation_code = "INVALID_LINK_SUBJECT"
                violation_msg = (
                    f"Supervisor reporting line has subordinate {emp.tally_id} ({emp.name}) with role {emp.role}. "
                    f"Only workers have a supervisor."
                )
            elif line.relationship == "SUPERVISOR" and mgr.role != "SUPERVISOR":
                violation_code = "SUPERVISOR_LINK_ROLE_MISMATCH"
                violation_msg = (
                    f"Supervisor reporting line for {emp.tally_id} ({emp.name}) has manager "
                    f"{mgr.tally_id} ({mgr.name}) with role {mgr.role} instead of SUPERVISOR."
                )
            elif line.relationship in ("SUPERINTENDENT", "ENGINEER") and emp.role != "SUPERVISOR":
                violation_code = "INVALID_LINK_SUBJECT"
                violation_msg = (
                    f"{line.relationship} link has subordinate {emp.tally_id} ({emp.name}) "
                    f"with role {emp.role}. These links must attach only to supervisors."
                )
            elif line.relationship == "SUPERINTENDENT" and mgr.role != "SUPERINTENDENT":
                violation_code = "HIERARCHY_ROLE_MISMATCH"
                violation_msg = f"Superintendent link has manager {mgr.tally_id} ({mgr.name}) with role {mgr.role}."
            elif line.relationship == "ENGINEER" and mgr.role != "ENGINEER":
                violation_code = "HIERARCHY_ROLE_MISMATCH"
                violation_msg = (
                    f"Engineer link has manager {mgr.tally_id} ({mgr.name}) with role {mgr.role}."
                )

            if violation_code and violation_msg:
                sup_emp = worker_supervisor.get(emp.id)
                sup_already_has = False
                can_move = False
                if sup_emp and line.relationship in ("SUPERINTENDENT", "ENGINEER"):
                    sup_leaders = supervisor_leaders.get(sup_emp.id, set())
                    sup_already_has = (mgr.id, line.relationship) in sup_leaders
                    can_move = emp.role == "WORKER" and not sup_already_has

                violations.append(
                    HierarchyViolationItem(
                        reporting_line_id=line.id,
                        employee_id=emp.id,
                        employee_tally_id=emp.tally_id,
                        employee_name=emp.name,
                        employee_role=emp.role,
                        manager_id=mgr.id,
                        manager_tally_id=mgr.tally_id,
                        manager_name=mgr.name,
                        manager_role=mgr.role,
                        relationship=line.relationship,
                        violation_code=violation_code,
                        violation_message=violation_msg,
                        supervisor_id=sup_emp.id if sup_emp else None,
                        supervisor_tally_id=sup_emp.tally_id if sup_emp else None,
                        supervisor_name=sup_emp.name if sup_emp else None,
                        supervisor_already_has_manager=sup_already_has,
                        can_move_to_supervisor=can_move,
                    )
                )

        return violations

    @staticmethod
    async def move_reporting_line_to_supervisor(
        session: AsyncSession,
        reporting_line_id: UUID,
        actor_user_id: UUID,
        actor_role: str,
    ) -> None:
        """Move a direct worker->supt/eng link to the worker's supervisor, then deactivate the direct link."""
        line = await session.get(EmployeeReportingLine, reporting_line_id)
        if not line or not line.is_active:
            raise AppError(
                code="NOT_FOUND", message="Active reporting line not found.", status_code=404
            )

        emp = await session.get(Employee, line.employee_id)
        mgr = await session.get(Employee, line.manager_id)
        if not emp or not mgr:
            raise AppError(
                code="NOT_FOUND", message="Employee or manager not found.", status_code=404
            )

        if emp.role != "WORKER" or line.relationship not in ("SUPERINTENDENT", "ENGINEER"):
            raise AppError(
                code="INVALID_MOVE_REQUEST",
                message="Only direct superintendent or engineer links on workers can be moved to a supervisor.",
                status_code=400,
            )

        # Find worker's supervisor
        sup_stmt = select(EmployeeReportingLine).where(
            EmployeeReportingLine.employee_id == emp.id,
            EmployeeReportingLine.relationship == "SUPERVISOR",
            EmployeeReportingLine.is_active == True,  # noqa: E712
        )
        sup_link = (await session.execute(sup_stmt)).scalar_one_or_none()
        if not sup_link:
            raise AppError(
                code="WORKER_HAS_NO_SUPERVISOR",
                message=f"Worker {emp.tally_id} has no active supervisor to move this link to.",
                status_code=400,
            )

        supervisor_id = sup_link.manager_id

        # Check if supervisor already has this link (active or inactive)
        check_stmt = select(EmployeeReportingLine).where(
            EmployeeReportingLine.employee_id == supervisor_id,
            EmployeeReportingLine.manager_id == mgr.id,
            EmployeeReportingLine.relationship == line.relationship,
        )
        existing_sup_link = (await session.execute(check_stmt)).scalar_one_or_none()

        if existing_sup_link:
            if not existing_sup_link.is_active:
                existing_sup_link.is_active = True
                existing_sup_link.deactivated_at = None
                existing_sup_link.deactivated_by = None
        else:
            new_sup_link = EmployeeReportingLine(
                employee_id=supervisor_id,
                manager_id=mgr.id,
                relationship=line.relationship,
                notes=f"Moved from worker {emp.tally_id} ({emp.name})",
                is_active=True,
            )
            session.add(new_sup_link)

        # Deactivate worker's direct link
        line.is_active = False
        line.deactivated_at = datetime.now(UTC)
        line.deactivated_by = actor_user_id
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="MOVE_REPORTING_LINE_TO_SUPERVISOR",
            entity_type="employee_reporting_line",
            entity_id=str(reporting_line_id),
            diff={
                "worker_id": str(emp.id),
                "supervisor_id": str(supervisor_id),
                "manager_id": str(mgr.id),
                "relationship": line.relationship,
            },
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason=f"Moved {line.relationship} link from worker {emp.tally_id} to supervisor",
        )

        await event_bus.publish(EmployeeProfileChanged(employee_id=emp.id), session=session)
        await event_bus.publish(EmployeeProfileChanged(employee_id=supervisor_id), session=session)

    @staticmethod
    def export_hierarchy_violations_excel(violations: list[HierarchyViolationItem]) -> bytes:
        import io

        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "Hierarchy Violations"

        headers = [
            "Employee Tally ID",
            "Employee Name",
            "Employee Role",
            "Manager Tally ID",
            "Manager Name",
            "Manager Role",
            "Relationship",
            "Violation Code",
            "Violation Message",
            "Worker's Supervisor",
            "Supervisor Already Has Manager",
            "Can Move To Supervisor",
        ]
        ws.append(headers)

        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

        for v in violations:
            sup_display = (
                f"{v.supervisor_tally_id} ({v.supervisor_name})"
                if v.supervisor_tally_id
                else "None"
            )
            ws.append(
                [
                    v.employee_tally_id,
                    v.employee_name,
                    v.employee_role,
                    v.manager_tally_id,
                    v.manager_name,
                    v.manager_role,
                    v.relationship,
                    v.violation_code,
                    v.violation_message,
                    sup_display,
                    "Yes" if v.supervisor_already_has_manager else "No",
                    "Yes" if v.can_move_to_supervisor else "No",
                ]
            )

        for col in ws.columns:
            max_len = max(len(str(cell.value or "")) for cell in col)
            col_letter = get_column_letter(int(col[0].column or 1))
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()

    # --- Groups, Zones, Accommodations CRUD ---
    @staticmethod
    async def list_groups(session: AsyncSession) -> list[Group]:
        result = await session.execute(select(Group).order_by(Group.name.asc()))
        return list(result.scalars().all())

    @staticmethod
    async def create_group(
        session: AsyncSession, data: GroupCreate, actor_user_id: UUID, actor_role: str
    ) -> Group:
        """Add a group ("Other – add new…" or API): name checks, then a 3-digit code.

        Without a code the next free 3-digit code is generated; on a clash with a group added at
        the same moment it is generated once more.
        """
        groups = list((await session.execute(select(Group))).scalars().all())
        name = _checked_new_name(
            "group",
            data.name,
            [(g.name, g.code, g.is_active, g.id) for g in groups],
            data.confirm_near_match,
        )
        if data.code is not None and data.code.strip():
            code = data.code.strip()
            if not is_group_code(code):
                raise AppError(
                    code=INVALID_GROUP_CODE,
                    message=f"Group code '{code}' must be 3 digits, for example 152.",
                    status_code=422,
                    extra={"field": "code"},
                )
            _refuse_taken_code("group", code, [(g.code, g.name, g.is_active) for g in groups])
            group = Group(code=code, name=name)
            session.add(group)
            await session.flush()
        else:
            group = await _add_group_with_generated_code(session, name, groups)
        await AuditService.log_action(
            session=session,
            action="CREATE_GROUP",
            entity_type="group",
            entity_id=str(group.id),
            diff={"code": group.code, "name": group.name},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return group

    @staticmethod
    async def update_group(
        session: AsyncSession,
        group_id: UUID,
        data: GroupUpdate,
        actor_user_id: UUID,
        actor_role: str,
    ) -> Group:
        res = await session.execute(select(Group).where(Group.id == group_id))
        group = res.scalar_one_or_none()
        if not group:
            raise AppError(code="NOT_FOUND", message="Group not found.", status_code=404)
        if group.version != data.version:
            raise AppError(code="VERSION_CONFLICT", message="Conflict.", status_code=409)

        diff: dict[str, Any] = {}
        if data.name is not None and data.name != group.name:
            diff["name"] = data.name
            group.name = data.name
        if data.is_active is not None and data.is_active != group.is_active:
            diff["is_active"] = data.is_active
            group.is_active = data.is_active
        group.version += 1
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="UPDATE_GROUP",
            entity_type="group",
            entity_id=str(group.id),
            diff=diff,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return group

    @staticmethod
    async def list_zones(session: AsyncSession) -> list[Zone]:
        result = await session.execute(select(Zone).order_by(Zone.name.asc()))
        return list(result.scalars().all())

    @staticmethod
    async def create_zone(
        session: AsyncSession, data: ZoneCreate, actor_user_id: UUID, actor_role: str
    ) -> Zone:
        """Add a zone ("Other – add new…" or API): code and name, checked like the Zones sheet."""
        zones = list((await session.execute(select(Zone))).scalars().all())
        name = _checked_new_name(
            "zone",
            data.name,
            [(z.name, z.code, z.is_active, z.id) for z in zones],
            data.confirm_near_match,
        )
        code = (normalize_text(data.code) or "").strip()
        if not code:
            raise AppError(
                code="VALUE_REQUIRED",
                message="Enter a zone code.",
                status_code=422,
                extra={"field": "code"},
            )
        _refuse_taken_code("zone", code, [(z.code, z.name, z.is_active) for z in zones])
        zone = Zone(code=code, name=name)
        session.add(zone)
        await session.flush()
        await AuditService.log_action(
            session=session,
            action="CREATE_ZONE",
            entity_type="zone",
            entity_id=str(zone.id),
            diff={"code": zone.code, "name": zone.name},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return zone

    @staticmethod
    async def update_zone(
        session: AsyncSession,
        zone_id: UUID,
        data: ZoneUpdate,
        actor_user_id: UUID,
        actor_role: str,
    ) -> Zone:
        res = await session.execute(select(Zone).where(Zone.id == zone_id))
        zone = res.scalar_one_or_none()
        if not zone:
            raise AppError(code="NOT_FOUND", message="Zone not found.", status_code=404)
        if zone.version != data.version:
            raise AppError(code="VERSION_CONFLICT", message="Conflict.", status_code=409)

        diff: dict[str, Any] = {}
        if data.name is not None and data.name != zone.name:
            diff["name"] = data.name
            zone.name = data.name
        if data.is_active is not None and data.is_active != zone.is_active:
            diff["is_active"] = data.is_active
            zone.is_active = data.is_active
        zone.version += 1
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="UPDATE_ZONE",
            entity_type="zone",
            entity_id=str(zone.id),
            diff=diff,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return zone

    @staticmethod
    async def suggest_accommodation_code(session: AsyncSession) -> str:
        """The next free code after every accommodation's, active or not."""
        codes = (await session.execute(select(Accommodation.accommodation_code))).scalars().all()
        return next_code(codes, default_prefix="ACC-")

    @staticmethod
    async def list_accommodations(
        session: AsyncSession,
        is_active: bool | None = True,
    ) -> list[tuple[Accommodation, str | None, int]]:
        """Each accommodation, its boundary as GeoJSON, and how many active employees live there."""
        residents = (
            select(func.count(Employee.id))
            .where(Employee.accommodation_id == Accommodation.id, Employee.is_active.is_(True))
            .correlate(Accommodation)
            .scalar_subquery()
        )
        stmt = select(
            Accommodation,
            func.ST_AsGeoJSON(Accommodation.boundary).label("geojson_str"),
            residents.label("resident_count"),
        )
        if is_active is not None:
            stmt = stmt.where(Accommodation.is_active.is_(is_active))
        result = await session.execute(stmt.order_by(Accommodation.name.asc()))
        return [(acc, geojson, int(count or 0)) for acc, geojson, count in result.all()]

    @staticmethod
    async def accommodation_residents(session: AsyncSession, acc_id: UUID) -> list[str]:
        """Tally IDs of the active employees who live in an accommodation."""
        rows = await session.execute(
            select(Employee.tally_id)
            .where(Employee.accommodation_id == acc_id, Employee.is_active.is_(True))
            .order_by(Employee.tally_id)
        )
        return list(rows.scalars().all())

    @staticmethod
    async def create_accommodation(
        session: AsyncSession,
        data: AccommodationCreate,
        actor_user_id: UUID,
        actor_role: str,
    ) -> Accommodation:
        taken = (
            await session.execute(
                select(Accommodation.id).where(
                    func.upper(Accommodation.accommodation_code) == data.accommodation_code.upper()
                )
            )
        ).first()
        if taken:
            raise AppError(
                code="DUPLICATE_CODE",
                message=f"Accommodation code {data.accommodation_code} is already used.",
                status_code=409,
            )
        acc = Accommodation(
            accommodation_code=data.accommodation_code,
            name=data.name,
            address=data.address,
            rep_latitude=data.rep_latitude,
            rep_longitude=data.rep_longitude,
        )
        session.add(acc)
        await session.flush()
        await AuditService.log_action(
            session=session,
            action="CREATE_ACCOMMODATION",
            entity_type="accommodation",
            entity_id=str(acc.id),
            diff={"code": acc.accommodation_code, "name": acc.name},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return acc

    @staticmethod
    async def update_accommodation(
        session: AsyncSession,
        acc_id: UUID,
        data: AccommodationUpdate,
        actor_user_id: UUID,
        actor_role: str,
    ) -> Accommodation:
        res = await session.execute(select(Accommodation).where(Accommodation.id == acc_id))
        acc = res.scalar_one_or_none()
        if not acc:
            raise AppError(code="NOT_FOUND", message="Accommodation not found.", status_code=404)
        if acc.version != data.version:
            raise AppError(code="VERSION_CONFLICT", message="Conflict.", status_code=409)
        if data.is_active is False and acc.is_active:
            # Owner, 1 Jan 2027: an accommodation can't be deactivated while active employees
            # live there; move them first (deactivating moved no one, so they kept a closed camp).
            residents = await OrgService.accommodation_residents(session, acc.id)
            if residents:
                shown = ", ".join(residents[:5]) + (
                    f" and {len(residents) - 5} more" if len(residents) > 5 else ""
                )
                people = (
                    "1 active employee lives"
                    if len(residents) == 1
                    else f"{len(residents)} active employees live"
                )
                raise AppError(
                    code="ACCOMMODATION_HAS_RESIDENTS",
                    message=(
                        f"{people} in {acc.name} ({shown}). Move them to another accommodation "
                        "first, then deactivate it."
                    ),
                    status_code=409,
                    extra={"resident_count": len(residents), "tally_ids": residents[:50]},
                )

        diff: dict[str, Any] = {}
        changes = data.model_dump(exclude_unset=True, exclude={"version"})
        # The audit diff is JSON: coordinates are Decimals (a location edit raised a 500).
        as_json = data.model_dump(mode="json", exclude_unset=True, exclude={"version"})
        for field, value in changes.items():
            diff[field] = as_json[field]
            setattr(acc, field, value)
        acc.version += 1
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="UPDATE_ACCOMMODATION",
            entity_type="accommodation",
            entity_id=str(acc.id),
            diff=diff,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return acc

    # --- Documents ---
    @staticmethod
    async def list_documents(
        session: AsyncSession,
        employee_id: UUID,
    ) -> list[EmployeeDocument]:
        query = select(EmployeeDocument).where(EmployeeDocument.employee_id == employee_id)
        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def add_or_update_document(
        session: AsyncSession,
        employee_id: UUID,
        data: EmployeeDocumentCreate,
        actor_user_id: UUID,
        actor_role: str,
    ) -> EmployeeDocument:
        query = select(EmployeeDocument).where(
            EmployeeDocument.employee_id == employee_id,
            EmployeeDocument.document_type == data.document_type,
        )
        res = await session.execute(query)
        doc = res.scalar_one_or_none()
        if doc:
            doc.expiry_date = data.expiry_date
            if data.start_date:
                doc.start_date = data.start_date
            action = "UPDATE_DOCUMENT"
        else:
            doc = EmployeeDocument(
                employee_id=employee_id,
                document_type=data.document_type,
                expiry_date=data.expiry_date,
                start_date=data.start_date,
            )
            session.add(doc)
            action = "ADD_DOCUMENT"
        await session.flush()

        await AuditService.log_action(
            session=session,
            action=action,
            entity_type="employee_document",
            entity_id=str(doc.id),
            diff={"document_type": data.document_type, "expiry_date": str(data.expiry_date)},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
        return doc

    # --- Devices ---
    @staticmethod
    async def list_devices(
        session: AsyncSession,
        employee_id: UUID,
    ) -> list[RegisteredDevice]:
        query = select(RegisteredDevice).where(RegisteredDevice.employee_id == employee_id)
        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def revoke_device(
        session: AsyncSession,
        device_id: UUID,
        actor_user_id: UUID,
        actor_role: str,
    ) -> RegisteredDevice:
        res = await session.execute(
            select(RegisteredDevice).where(RegisteredDevice.id == device_id)
        )
        device = res.scalar_one_or_none()
        if not device:
            raise AppError(code="NOT_FOUND", message="Device not found.", status_code=404)

        device.is_active = False
        device.revoked_by_user_id = actor_user_id
        await session.flush()

        await AuditService.log_action(
            session=session,
            action="REVOKE_DEVICE",
            entity_type="registered_device",
            entity_id=str(device.id),
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason="Admin revoked device binding",
        )
        return device

    @staticmethod
    async def document_expiry_lead_days(session: AsyncSession) -> int:
        """The ``document_expiry_lead_days`` company setting (default 30)."""
        raw = await SettingsService.get_setting(
            session=session, key="document_expiry_lead_days", default=30
        )
        try:
            return int(raw) if raw not in (None, "") else 30
        except (ValueError, TypeError):
            return 30

    @staticmethod
    async def due_documents(
        session: AsyncSession,
        within_days: int,
        employee_ids: Collection[UUID] | None = None,
    ) -> list[tuple[EmployeeDocument, str, str]]:
        """Active documents of active employees that expired or expire within ``within_days``,
        expired first (oldest expiry first). With their employee's name and Tally ID.

        The one selection behind the Documents page, the dashboard and the DOC_EXPIRY alerts
        (owner, 1 Dec 2026: they must agree)."""
        cutoff = site_today() + timedelta(days=within_days)
        stmt = (
            select(EmployeeDocument, Employee.name, Employee.tally_id)
            .join(Employee, EmployeeDocument.employee_id == Employee.id)
            .where(
                EmployeeDocument.is_active.is_(True),
                Employee.is_active.is_(True),
                EmployeeDocument.expiry_date <= cutoff,
            )
            .order_by(EmployeeDocument.expiry_date.asc(), Employee.tally_id.asc())
        )
        if employee_ids is not None:
            stmt = stmt.where(EmployeeDocument.employee_id.in_(list(employee_ids)))
        return [(d, n, t) for d, n, t in (await session.execute(stmt)).all()]

    @staticmethod
    async def _document_scope(session: AsyncSession, user: User) -> list[UUID] | None:
        """Employees whose documents ``user`` sees (None: everyone, Admin)."""
        if user.role == "ADMIN":
            return None
        scoped_ids = await ScopeService.get_scoped_employee_ids(session, user)
        if scoped_ids:
            return list(scoped_ids)
        return [user.employee_id] if user.employee_id else []

    @staticmethod
    async def count_due_documents(session: AsyncSession, user: User) -> int:
        """How many documents are expired or expiring for ``user`` (the dashboard card)."""
        lead = await OrgService.document_expiry_lead_days(session)
        scope = await OrgService._document_scope(session, user)
        return len(await OrgService.due_documents(session, lead, scope))

    @staticmethod
    async def get_expiring_documents(
        session: AsyncSession,
        user: User,
        within_days: int | None = None,
        document_type: str | None = None,
        supervisor_id: UUID | None = None,
        due_only: bool = False,
    ) -> ExpiringDocumentsResponse:
        """Documents with their validity (Admin: all; others: their scope), expired first.

        ``due_only``: only expired and expiring ones, the list the dashboard shows."""
        today = site_today()
        if within_days is None:
            within_days = await OrgService.document_expiry_lead_days(session)

        query = (
            select(
                EmployeeDocument,
                Employee.name,
                Employee.tally_id,
            )
            .join(Employee, EmployeeDocument.employee_id == Employee.id)
            .where(EmployeeDocument.is_active.is_(True), Employee.is_active.is_(True))
            .order_by(EmployeeDocument.expiry_date.asc(), Employee.tally_id.asc())
        )
        if due_only:
            query = query.where(EmployeeDocument.expiry_date <= today + timedelta(days=within_days))

        scope = await OrgService._document_scope(session, user)
        if scope is not None:
            query = query.where(EmployeeDocument.employee_id.in_(scope))

        if document_type:
            query = query.where(EmployeeDocument.document_type == document_type.upper())

        rows = (await session.execute(query)).all()

        # Build supervisor lookup
        emp_ids = [r[0].employee_id for r in rows]
        sup_lookup: dict[UUID, tuple[UUID, str]] = {}
        if emp_ids:
            sup_stmt = (
                select(
                    EmployeeReportingLine.employee_id,
                    EmployeeReportingLine.manager_id,
                    Employee.name,
                )
                .join(Employee, EmployeeReportingLine.manager_id == Employee.id)
                .where(
                    EmployeeReportingLine.employee_id.in_(emp_ids),
                    EmployeeReportingLine.relationship == "SUPERVISOR",
                    EmployeeReportingLine.is_active == True,  # noqa: E712
                )
            )
            sup_rows = (await session.execute(sup_stmt)).all()
            for s_emp_id, m_id, m_name in sup_rows:
                sup_lookup[s_emp_id] = (m_id, m_name)

        items: list[ExpiringDocumentItem] = []
        expiring_count = 0
        expired_count = 0
        ok_count = 0

        for doc, emp_name, tally in rows:
            sup_info = sup_lookup.get(doc.employee_id)
            sup_id = sup_info[0] if sup_info else None
            sup_name = sup_info[1] if sup_info else None

            if supervisor_id and sup_id != supervisor_id:
                continue

            days_remaining = (doc.expiry_date - today).days
            if days_remaining < 0:
                status = "EXPIRED"
                expired_count += 1
            elif days_remaining <= within_days:
                status = "EXPIRING"
                expiring_count += 1
            else:
                status = "OK"
                ok_count += 1

            items.append(
                ExpiringDocumentItem(
                    document_id=doc.id,
                    employee_id=doc.employee_id,
                    employee_name=emp_name,
                    tally_id=tally,
                    supervisor_id=sup_id,
                    supervisor_name=sup_name,
                    document_type=doc.document_type,
                    expiry_date=doc.expiry_date,
                    days_remaining=days_remaining,
                    status=status,
                    is_active=doc.is_active,
                )
            )

        return ExpiringDocumentsResponse(
            items=items,
            expiring_count=expiring_count,
            expired_count=expired_count,
            ok_count=ok_count,
            total_count=len(items),
            within_days=within_days,
        )

    @staticmethod
    async def employee_value_counts(
        session: AsyncSession, column: str, active_only: bool
    ) -> dict[str, int]:
        """Employees per distinct ``staff_grade_description`` or ``grade_code`` (exact values).

        ``active_only`` False: every employee, for the Employees page filters (which list
        inactive employees too)."""
        col = Employee.grade_code if column == "grade_code" else Employee.staff_grade_description
        stmt = select(col, func.count(Employee.id)).where(col.is_not(None), col != "")
        if active_only:
            stmt = stmt.where(Employee.is_active.is_(True))
        rows = (await session.execute(stmt.group_by(col))).all()
        return {str(v): int(n) for v, n in rows if v and str(v).strip()}

    @staticmethod
    async def get_unique_staff_grades(session: AsyncSession) -> list[str]:
        """Fetch all unique staff grade descriptions from active employees in the system."""
        stmt = (
            select(Employee.staff_grade_description)
            .where(
                Employee.staff_grade_description.is_not(None),
                Employee.staff_grade_description != "",
            )
            .distinct()
        )
        emp_grades = set((await session.execute(stmt)).scalars().all())
        return sorted([g.strip() for g in emp_grades if g and g.strip()])


# --- Groups and zones added on screen (DEC-60 amendment) ---------------------------------------


def _checked_new_name(
    kind: str,
    raw: str,
    existing: list[tuple[str, str, bool, UUID]],
    confirm_near_match: bool,
) -> str:
    """Clean a new group or zone name; refuse duplicates; near names need confirmation."""
    name = normalize_text(raw)
    if not name:
        raise AppError(
            code="VALUE_REQUIRED",
            message=f"Enter a {kind} name.",
            status_code=422,
            extra={"field": "name"},
        )
    for other_name, other_code, active, other_id in existing:
        if value_key(other_name) == value_key(name):
            state = "" if active else " (deactivated: ask an Admin to reactivate it)"
            raise AppError(
                code=DUPLICATE_NAME,
                message=f"{kind.title()} '{other_name}' ({other_code}) already exists{state}.",
                status_code=409,
                extra={
                    "field": "name",
                    "existing": other_name,
                    "existing_id": str(other_id),
                    "existing_code": other_code,
                    "is_active": active,
                },
            )
    if not confirm_near_match:
        hints = close_names(name, [n for n, _, active, _ in existing if active])
        if hints:
            raise AppError(
                code=NEAR_MATCH,
                message=f"Did you mean {hints[0]}? Choose it, or add '{name}' anyway.",
                status_code=422,
                extra={"field": "name", "value": name, "suggestions": hints},
            )
    return name


def _refuse_taken_code(kind: str, code: str, existing: list[tuple[str, str, bool]]) -> None:
    for other_code, other_name, active in existing:
        if other_code.strip().lower() == code.lower():
            state = "" if active else ", deactivated"
            raise AppError(
                code=DUPLICATE_CODE,
                message=f"{kind.title()} code {code} is already used by '{other_name}'{state}.",
                status_code=409,
                extra={"field": "code", "existing": other_name, "is_active": active},
            )


async def _add_group_with_generated_code(
    session: AsyncSession, name: str, groups: list[Group]
) -> Group:
    codes = [g.code for g in groups]
    for _attempt in range(2):
        code = next_group_code(codes)
        if code is None:
            raise AppError(
                code=NO_FREE_GROUP_CODE,
                message="Every 3-digit group code is in use.",
                status_code=409,
            )
        group = Group(code=code, name=name)
        try:
            async with session.begin_nested():
                session.add(group)
                await session.flush()
            return group
        except IntegrityError:
            # Someone added a group with this code at the same moment: take the next one.
            codes = list((await session.execute(select(Group.code))).scalars().all())
    raise AppError(
        code=DUPLICATE_CODE,
        message="Another group was added at the same moment. Try again.",
        status_code=409,
    )
