"""Payroll Service implementing month-end runs, approvals, revisions, and budget costing."""

import csv
import io
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import get_system_clock, site_today
from fw.core.errors import AppError
from fw.core.events import PayrollRunApproved, PayrollRunCreated, event_bus
from fw.core.progress import report_progress, yield_to_loop
from fw.modules.attendance import (
    AttendanceCalculation,
    approved_attended_minutes,
    minutes_per_employee_worksite,
)
from fw.modules.audit import AuditService
from fw.modules.lookups import LookupService
from fw.modules.org import Employee, country_on, employee_country_on
from fw.modules.payroll.breakdown import (
    SALARY_COMPONENTS,
    default_currency,
    record_not_tracked,
    salary_components,
    salary_rows_for_records,
    salary_snapshot,
)
from fw.modules.payroll.models import (
    RUN_APPROVED,
    RUN_CANCELLED,
    RUN_DRAFT,
    EmployeeSalary,
    JobCostAllocation,
    PayrollRecord,
    PayrollRun,
    SalaryRevision,
    SalaryRevisionLine,
)
from fw.modules.payroll.repository import PayrollRepository
from fw.modules.payroll.schemas import (
    EmployeeSalaryCreate,
    EmployeeSalaryHistoryResponse,
    EmployeeSalaryRead,
    EmployeeSalaryUpdate,
    PayrollIssueItem,
    PayrollRecordRead,
    PayrollRunCreate,
    PayrollRunDetailRead,
    PayrollRunIssuesResponse,
    PayrollRunRead,
    SalaryRevisionCreate,
    SalaryRevisionDetailRead,
    SalaryRevisionImportDiffResponse,
    SalaryRevisionLineCreate,
    SalaryRevisionLineDiff,
    SalaryRevisionLineRead,
    SalaryRevisionRead,
    SalaryStructureListItem,
    WorkerMobilePayrollSlip,
)
from fw.modules.settings import country_time_rules, load_default_times, time_rule_definitions
from fw.modules.settings.service import SettingsService
from fw.rules.countries import country_codes, country_or_default, currency_for
from fw.rules.grades import (
    InvalidGradeCodeError,
    base_grade_code,
    display_grade_code,
    grade_sort_key,
    is_base_grade_code,
)
from fw.rules.jobs import GradeLine, grade_hourly_rate, grade_monthly_cost, split_by_weights
from fw.rules.payroll import (
    NONE,
    SUPERVISION,
    SUPERVISION_POOL,
    allocation_minutes,
    calculate_final_total_staff_cost,
    calculate_gratuity,
    calculate_gross_pay,
    calculate_hourly_ot_rate,
    calculate_hr_overhead,
    calculate_leave_salary,
    calculate_missed_hours_deduction,
    calculate_per_month_provision,
    calculate_provisions,
    calculate_salary_difference,
    calculate_salary_portion,
    calculate_total_staff_cost,
    capped_unpaid_leave_hours,
    compute_next_payroll_month_start,
    days_in,
    deductible_shortfall_minutes,
    employed_period,
    is_calendar_month,
    leave_working_days,
    prorated,
    regular_shortfall_minutes,
    round_money,
    supervision_weights,
)
from fw.rules.scheduling.leave import paid_leave_types_or_default
from fw.rules.time_rules import (
    DefaultTimes,
    TimeRuleDefinition,
    WorkerContext,
    driver_planned_minutes,
    resolve_day_schedule,
)


def _base_grade_or_422(raw: str) -> str:
    """Base grade code (DEC-58) or a 422 INVALID_GRADE_CODE."""
    try:
        return base_grade_code(raw)
    except InvalidGradeCodeError as exc:
        raise AppError(code=exc.code, message=str(exc), status_code=422) from exc


async def _required_decimal_setting(
    session: AsyncSession, key: str, country: str | None, as_of: date
) -> Decimal:
    """Money/rate settings have no hard-coded fallback: a missing value stops the calculation."""
    return Decimal(str(await _required_setting(session, key, country, as_of)))


async def _required_setting(
    session: AsyncSession, key: str, country: str | None, as_of: date
) -> Any:
    """A setting the payroll needs, with no hard-coded fallback (DEC-58)."""
    val = await SettingsService.get_setting(session, key, country=country, as_of=as_of)
    if val is None:
        raise AppError(
            code="SETTING_MISSING",
            message=f"Company setting '{key}' has no value for {country or 'any country'} on {as_of}.",
            status_code=422,
            extra={"setting_key": key, "country": country, "as_of": str(as_of)},
        )
    return val


async def _supervision_allocations(
    session: AsyncSession,
    people: list[tuple[Employee, PayrollRecord, Decimal, dict[str, Any]]],
    attended_by_emp: Mapping[UUID, Mapping[UUID, int]],
    direct_cost_by_site: dict[UUID, Decimal],
) -> list[JobCostAllocation]:
    """Supervision cost to worksites (DEC-77, owner 7 Dec 2026).

    A supervisor: their assigned worksites, weighted by their crew's approved attended minutes on
    each (an equal share when the crew attended none). A superintendent or engineer: the
    worksites of the supervisors attached to them, weighted by those crews' minutes. Anyone with
    no worksites: the overhead pool, each site's share of the run's direct (worker) cost. The
    parts add up to the person's final cost exactly; ``cost_allocation_basis`` says which way.
    """
    sites_by_sup, crew_by_sup, sups_by_manager = await PayrollRepository.get_supervision_links(
        session
    )
    out: list[JobCostAllocation] = []
    for emp, rec, final_cost, snapshot in people:
        if emp.role == "SUPERVISOR":
            supervisors = {emp.id}
        else:
            supervisors = set(sups_by_manager.get(emp.id, set()))
        sites: set[UUID] = set()
        for sup in supervisors:
            sites |= sites_by_sup.get(sup, set())
        crew_minutes: dict[UUID, int] = {}
        for sup in supervisors:
            for member in crew_by_sup.get(sup, set()):
                for ws_id, minutes in attended_by_emp.get(member, {}).items():
                    crew_minutes[ws_id] = crew_minutes.get(ws_id, 0) + minutes
        weights, basis = supervision_weights(sites, crew_minutes, direct_cost_by_site)
        snapshot["cost_allocation_basis"] = basis
        split_weights: dict[object, Decimal] = {k: w for k, w in weights.items()}
        shares = split_by_weights(final_cost, split_weights)
        for ws_id in weights:
            out.append(
                JobCostAllocation(
                    payroll_record_id=rec.id,
                    worksite_id=ws_id,
                    worked_minutes=crew_minutes.get(ws_id, 0) if basis == SUPERVISION else 0,
                    allocated_amount=shares.get(ws_id, Decimal("0.00")),
                    kind="SUPERVISION",
                    staff_type=emp.staff_grade_description,
                )
            )
    return out


async def _driver_scheduled_hours(
    session: AsyncSession,
    emp: Employee,
    emp_sched: list[Any],
    salary_break_minutes: int | None,
    rules: list[TimeRuleDefinition],
    defaults_by_day: dict[date, DefaultTimes],
    country: str,
) -> tuple[Decimal, bool]:
    """A driver's scheduled hours (DEC-76, owner 8 Dec 2026): on each day with assigned work, the
    planned camp-to-camp day minus the break, resolved exactly as attendance resolves the day's
    plan; a day without planned accommodation times keeps its site hours. Also says whether any
    day used the camp-to-camp plan. ``country``: the run's (the worker's in that month, DEC-86)."""
    by_day: dict[date, list[Any]] = {}
    for s in emp_sched:
        by_day.setdefault(s.work_date, []).append(s)
    worker = WorkerContext(
        employee_id=emp.id,
        country=country,
        is_driver=True,
        has_accommodation=emp.accommodation_id is not None,
    )
    total = Decimal("0.0")
    used_plan = False
    for day, rows in sorted(by_day.items()):
        if day not in defaults_by_day:
            defaults_by_day[day] = await load_default_times(session, country, as_of=day)
        ordered = [s.worksite_id for s in sorted(rows, key=lambda x: (x.sequence, x.id))]
        plan = driver_planned_minutes(
            resolve_day_schedule(
                rules, worker, day, ordered, defaults_by_day[day], salary_break_minutes
            )
        )
        if plan is None:
            total += sum((Decimal(str(s.assigned_hours)) for s in rows), Decimal("0.0"))
        else:
            total += Decimal(plan) / Decimal("60")
            used_plan = True
    return round_money(total), used_plan


def _bool_setting(value: object) -> bool:
    """A yes/no company setting stored as JSON true/false (or "true"/"false")."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes")


_SALARY_AMOUNT_FIELDS = (
    "standard_hours",
    "basic_salary",
    "special_allowance",
    "fixed_ot_amount",
    "bonus",
    "telephone_allowance",
    "housing_transport_allowance",
)


def _run_read(run: PayrollRun, record_count: int = 0) -> PayrollRunRead:
    return PayrollRunRead(
        id=run.id,
        period_start=run.period_start,
        period_end=run.period_end,
        country=run.country,
        status=run.status,
        run_no=run.run_no,
        created_by=run.created_by,
        created_by_user_id=run.created_by_user_id,
        approved_by_user_id=run.approved_by_user_id,
        approved_at=run.approved_at,
        calculation_version=run.calculation_version,
        totals_snapshot=run.totals_snapshot,
        notes=run.notes,
        record_count=record_count,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _salary_snapshot(row: EmployeeSalary) -> dict[str, Any]:
    """Full-row audit snapshot of an employee_salary row."""
    snap: dict[str, Any] = {
        "id": str(row.id),
        "effective_from": str(row.effective_from),
        "break_minutes": row.break_minutes,
        "change_source": row.change_source,
    }
    for f in _SALARY_AMOUNT_FIELDS:
        v = getattr(row, f)
        snap[f] = str(v) if v is not None else None
    return snap


async def _resync_crew_break_rows(
    session: AsyncSession, employee_id: UUID, after: date
) -> list[dict[str, Any]]:
    """Future CREW_BREAK rows copy their amounts from the row before them (keep their break).

    Called after a future salary row is edited or deleted so a crew-break row never keeps
    stale amounts. Returns the changes for the audit entry.
    """
    rows = list(
        (
            await session.execute(
                select(EmployeeSalary)
                .where(EmployeeSalary.employee_id == employee_id)
                .order_by(EmployeeSalary.effective_from.asc())
            )
        )
        .scalars()
        .all()
    )
    changes: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        if idx == 0 or row.effective_from <= after or row.change_source != "CREW_BREAK":
            continue
        prev = rows[idx - 1]
        diff = {
            f: {"old": str(getattr(row, f)), "new": str(getattr(prev, f))}
            for f in _SALARY_AMOUNT_FIELDS
            if getattr(row, f) != getattr(prev, f)
        }
        if diff:
            for f in _SALARY_AMOUNT_FIELDS:
                setattr(row, f, getattr(prev, f))
            changes.append({"id": str(row.id), "effective_from": str(row.effective_from), **diff})
    if changes:
        await session.flush()
    return changes


def _reject_crew_break_row(row: EmployeeSalary, verb: str) -> None:
    if row.change_source == "CREW_BREAK":
        raise AppError(
            "CREW_BREAK_ROW_LOCKED",
            f"Cannot {verb} a crew-break salary row directly. Its amounts follow the row before it; "
            "change the crew break on the supervisor instead.",
            status_code=422,
        )


COUNTRY_MOVE_SALARY_SOURCE = "COUNTRY_MOVE"
"""``change_source`` of the salary row a country move adds (DEC-86)."""


class PayrollSalaryService:
    """Service for employee salary structures and history."""

    @staticmethod
    async def get_salary_history(
        session: AsyncSession,
        employee_id: UUID,
    ) -> EmployeeSalaryHistoryResponse | None:
        """Fetch full salary structure history and change difference for an employee."""
        emp = await session.get(Employee, employee_id)
        if not emp:
            return None

        from sqlalchemy import select

        hist_stmt = (
            select(EmployeeSalary)
            .where(EmployeeSalary.employee_id == employee_id)
            .order_by(EmployeeSalary.effective_from.asc(), EmployeeSalary.created_at.asc())
        )
        res = await session.execute(hist_stmt)
        rows = list(res.scalars().all())

        history_items: list[EmployeeSalaryRead] = []
        prev_portion: Decimal | None = None

        for r in rows:
            portion = calculate_salary_portion(
                basic=r.basic_salary,
                special_allowance=r.special_allowance,
                fixed_ot=r.fixed_ot_amount,
                bonus=r.bonus,
                telephone_allowance=r.telephone_allowance,
                housing_transport_allowance=r.housing_transport_allowance,
            )
            diff = calculate_salary_difference(portion, prev_portion)
            prev_portion = portion

            history_items.append(
                EmployeeSalaryRead(
                    id=r.id,
                    employee_id=r.employee_id,
                    tally_id=emp.tally_id,
                    employee_name=emp.name,
                    effective_from=r.effective_from,
                    standard_hours=r.standard_hours,
                    basic_salary=r.basic_salary,
                    special_allowance=r.special_allowance,
                    fixed_ot_amount=r.fixed_ot_amount,
                    break_minutes=r.break_minutes,
                    bonus=r.bonus,
                    telephone_allowance=r.telephone_allowance,
                    housing_transport_allowance=r.housing_transport_allowance,
                    change_source=r.change_source,
                    salary_portion=portion,
                    difference=diff,
                    created_at=r.created_at,
                )
            )

        current_item = history_items[-1] if history_items else None
        last_change_date = current_item.effective_from if current_item else None
        last_diff = current_item.difference if current_item else Decimal("0.00")

        return EmployeeSalaryHistoryResponse(
            employee_id=emp.id,
            tally_id=emp.tally_id,
            employee_name=emp.name,
            current_salary=current_item,
            last_change_date=last_change_date,
            last_change_difference=last_diff,
            history=list(reversed(history_items)),
        )

    @staticmethod
    async def create_salary_revision(
        session: AsyncSession,
        employee_id: UUID,
        payload: EmployeeSalaryCreate,
        user_id: UUID | None = None,
        reason: str | None = None,
    ) -> EmployeeSalaryRead:
        emp = await session.get(Employee, employee_id)
        if not emp:
            raise AppError(code="NOT_FOUND", message="Employee not found", status_code=404)

        effective_date = payload.effective_from or compute_next_payroll_month_start(
            site_today(emp.country)
        )

        break_mins = payload.break_minutes
        if break_mins is None:
            from fw.modules.org.models import EmployeeReportingLine

            sup_stmt = (
                select(Employee.break_override_minutes)
                .join(
                    EmployeeReportingLine,
                    EmployeeReportingLine.manager_id == Employee.id,
                )
                .where(
                    EmployeeReportingLine.employee_id == employee_id,
                    EmployeeReportingLine.relationship == "SUPERVISOR",
                    EmployeeReportingLine.is_active.is_(True),
                )
                .limit(1)
            )
            sup_break = (await session.execute(sup_stmt)).scalar_one_or_none()
            if sup_break and sup_break > 0:
                break_mins = sup_break

        row = EmployeeSalary(
            employee_id=employee_id,
            effective_from=effective_date,
            standard_hours=payload.standard_hours,
            basic_salary=payload.basic_salary,
            special_allowance=payload.special_allowance,
            fixed_ot_amount=payload.fixed_ot_amount,
            bonus=payload.bonus,
            telephone_allowance=payload.telephone_allowance,
            housing_transport_allowance=payload.housing_transport_allowance,
            break_minutes=break_mins,
            created_by_user_id=user_id,
        )
        session.add(row)
        await session.flush()

        portion = calculate_salary_portion(
            basic=row.basic_salary,
            special_allowance=row.special_allowance,
            fixed_ot=row.fixed_ot_amount,
            bonus=row.bonus,
            telephone_allowance=row.telephone_allowance,
            housing_transport_allowance=row.housing_transport_allowance,
        )

        await AuditService.log_action(
            session=session,
            actor_user_id=user_id,
            action="SALARY_STRUCTURE_CREATED",
            entity_type="employee_salary",
            entity_id=str(row.id),
            diff={"employee_id": str(employee_id), "effective_from": str(effective_date)},
            reason=reason or "Salary structure change created",
        )

        return EmployeeSalaryRead(
            id=row.id,
            employee_id=row.employee_id,
            tally_id=emp.tally_id,
            employee_name=emp.name,
            effective_from=row.effective_from,
            standard_hours=row.standard_hours,
            basic_salary=row.basic_salary,
            special_allowance=row.special_allowance,
            fixed_ot_amount=row.fixed_ot_amount,
            break_minutes=row.break_minutes,
            bonus=row.bonus,
            telephone_allowance=row.telephone_allowance,
            housing_transport_allowance=row.housing_transport_allowance,
            change_source=row.change_source,
            salary_portion=portion,
            difference=Decimal("0.00"),
            created_at=row.created_at,
        )

    @staticmethod
    async def create_or_update_salary(
        session: AsyncSession,
        employee_id: UUID,
        data: EmployeeSalaryCreate,
        actor_user_id: UUID | None = None,
        actor_role: str = "ADMIN",
        batch_id: UUID | None = None,
    ) -> EmployeeSalaryRead:
        """Create or update an effective-dated salary structure."""
        effective_from = data.effective_from or compute_next_payroll_month_start(site_today())

        from sqlalchemy import select

        stmt = select(EmployeeSalary).where(
            EmployeeSalary.employee_id == employee_id,
            EmployeeSalary.effective_from == effective_from,
        )
        res = await session.execute(stmt)
        existing = res.scalar_one_or_none()

        if existing:
            existing.standard_hours = data.standard_hours
            existing.basic_salary = data.basic_salary
            existing.special_allowance = data.special_allowance
            existing.fixed_ot_amount = data.fixed_ot_amount
            existing.bonus = data.bonus
            existing.telephone_allowance = data.telephone_allowance
            existing.housing_transport_allowance = data.housing_transport_allowance
            if data.break_minutes is not None:
                existing.break_minutes = data.break_minutes
            elif existing.break_minutes is None:
                from fw.modules.org.models import EmployeeReportingLine

                sup_stmt = (
                    select(Employee.break_override_minutes)
                    .join(
                        EmployeeReportingLine,
                        EmployeeReportingLine.manager_id == Employee.id,
                    )
                    .where(
                        EmployeeReportingLine.employee_id == employee_id,
                        EmployeeReportingLine.relationship == "SUPERVISOR",
                        EmployeeReportingLine.is_active.is_(True),
                    )
                    .limit(1)
                )
                sup_break = (await session.execute(sup_stmt)).scalar_one_or_none()
                if sup_break and sup_break > 0:
                    existing.break_minutes = sup_break
            if data.change_source is not None:
                existing.change_source = data.change_source
            if batch_id:
                existing.import_batch_id = batch_id
            target = existing
            action = "UPDATE"
        else:
            break_mins = data.break_minutes
            if break_mins is None:
                from fw.modules.org.models import EmployeeReportingLine

                sup_stmt = (
                    select(Employee.break_override_minutes)
                    .join(
                        EmployeeReportingLine,
                        EmployeeReportingLine.manager_id == Employee.id,
                    )
                    .where(
                        EmployeeReportingLine.employee_id == employee_id,
                        EmployeeReportingLine.relationship == "SUPERVISOR",
                        EmployeeReportingLine.is_active.is_(True),
                    )
                    .limit(1)
                )
                sup_break = (await session.execute(sup_stmt)).scalar_one_or_none()
                if sup_break and sup_break > 0:
                    break_mins = sup_break

            target = EmployeeSalary(
                employee_id=employee_id,
                effective_from=effective_from,
                standard_hours=data.standard_hours,
                basic_salary=data.basic_salary,
                special_allowance=data.special_allowance,
                fixed_ot_amount=data.fixed_ot_amount,
                break_minutes=break_mins,
                bonus=data.bonus,
                telephone_allowance=data.telephone_allowance,
                housing_transport_allowance=data.housing_transport_allowance,
                change_source=data.change_source,
                import_batch_id=batch_id,
                created_by_user_id=actor_user_id,
            )
            session.add(target)
            action = "CREATE"

        await session.flush()

        if actor_user_id:
            await AuditService.log_action(
                session=session,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action=f"SALARY_{action}",
                entity_type="EMPLOYEE_SALARY",
                entity_id=str(target.id),
                diff={
                    "effective_from": str(effective_from),
                    "basic_salary": str(data.basic_salary),
                },
                reason="Salary structure change",
            )

        history_resp = await PayrollSalaryService.get_salary_history(session, employee_id)
        assert history_resp is not None
        for item in history_resp.history:
            if item.id == target.id:
                return item

        portion = calculate_salary_portion(
            target.basic_salary,
            target.special_allowance,
            target.fixed_ot_amount,
            target.bonus,
            target.telephone_allowance,
            target.housing_transport_allowance,
        )
        return EmployeeSalaryRead(
            id=target.id,
            employee_id=target.employee_id,
            effective_from=target.effective_from,
            standard_hours=target.standard_hours,
            basic_salary=target.basic_salary,
            special_allowance=target.special_allowance,
            fixed_ot_amount=target.fixed_ot_amount,
            bonus=target.bonus,
            telephone_allowance=target.telephone_allowance,
            housing_transport_allowance=target.housing_transport_allowance,
            salary_portion=portion,
            difference=Decimal("0.00"),
            created_at=target.created_at,
        )

    @staticmethod
    async def update_future_salary_revision(
        session: AsyncSession,
        employee_id: UUID,
        salary_id: UUID,
        data: EmployeeSalaryUpdate,
        actor_user_id: UUID | None = None,
        actor_role: str = "ADMIN",
    ) -> EmployeeSalaryRead:
        """Update an existing future-dated salary revision (DEC-06). Rejects current/past rows."""
        emp = await session.get(Employee, employee_id)
        if not emp:
            raise AppError("EMPLOYEE_NOT_FOUND", "Employee not found", status_code=404)

        row = await session.get(EmployeeSalary, salary_id)
        if not row or row.employee_id != employee_id:
            raise AppError(
                "SALARY_REVISION_NOT_FOUND", "Salary revision not found", status_code=404
            )

        today_local = site_today(emp.country)
        if row.effective_from <= today_local:
            raise AppError(
                "CANNOT_MODIFY_HISTORICAL_SALARY",
                "Cannot edit historical or currently active salary revisions. Only future revisions can be modified.",
                status_code=422,
            )
        _reject_crew_break_row(row, "edit")
        before = _salary_snapshot(row)

        diff: dict[str, Any] = {}
        if data.standard_hours is not None and data.standard_hours != row.standard_hours:
            diff["standard_hours"] = {
                "old": float(row.standard_hours),
                "new": float(data.standard_hours),
            }
            row.standard_hours = data.standard_hours
        if data.basic_salary is not None and data.basic_salary != row.basic_salary:
            diff["basic_salary"] = {"old": float(row.basic_salary), "new": float(data.basic_salary)}
            row.basic_salary = data.basic_salary
        if data.special_allowance is not None and data.special_allowance != row.special_allowance:
            diff["special_allowance"] = {
                "old": float(row.special_allowance),
                "new": float(data.special_allowance),
            }
            row.special_allowance = data.special_allowance
        if data.fixed_ot_amount is not None and data.fixed_ot_amount != row.fixed_ot_amount:
            diff["fixed_ot_amount"] = {
                "old": float(row.fixed_ot_amount),
                "new": float(data.fixed_ot_amount),
            }
            row.fixed_ot_amount = data.fixed_ot_amount
        if data.bonus is not None and data.bonus != row.bonus:
            diff["bonus"] = {"old": float(row.bonus), "new": float(data.bonus)}
            row.bonus = data.bonus
        if (
            data.telephone_allowance is not None
            and data.telephone_allowance != row.telephone_allowance
        ):
            diff["telephone_allowance"] = {
                "old": float(row.telephone_allowance),
                "new": float(data.telephone_allowance),
            }
            row.telephone_allowance = data.telephone_allowance
        if (
            data.housing_transport_allowance is not None
            and data.housing_transport_allowance != row.housing_transport_allowance
        ):
            diff["housing_transport_allowance"] = {
                "old": float(row.housing_transport_allowance),
                "new": float(data.housing_transport_allowance),
            }
            row.housing_transport_allowance = data.housing_transport_allowance
        if data.break_minutes is not None and data.break_minutes != row.break_minutes:
            diff["break_minutes"] = {"old": row.break_minutes, "new": data.break_minutes}
            row.break_minutes = data.break_minutes
        if data.effective_from is not None and data.effective_from != row.effective_from:
            if data.effective_from <= today_local:
                raise AppError(
                    "CANNOT_MODIFY_HISTORICAL_SALARY",
                    "New effective date must be in the future.",
                    status_code=422,
                )
            diff["effective_from"] = {
                "old": str(row.effective_from),
                "new": str(data.effective_from),
            }
            row.effective_from = data.effective_from

        if diff:
            await session.flush()
            resynced = await _resync_crew_break_rows(session, employee_id, today_local)
            await AuditService.log_action(
                session=session,
                action="UPDATE_FUTURE_SALARY_REVISION",
                entity_type="employee_salary",
                entity_id=str(salary_id),
                diff={
                    **diff,
                    "before": before,
                    "after": _salary_snapshot(row),
                    "crew_break_rows_resynced": resynced,
                },
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                reason="Future salary revision updated",
            )

        portion = (
            row.basic_salary
            + row.special_allowance
            + row.fixed_ot_amount
            + row.bonus
            + row.telephone_allowance
            + row.housing_transport_allowance
        )
        return EmployeeSalaryRead(
            id=row.id,
            employee_id=row.employee_id,
            tally_id=emp.tally_id,
            employee_name=emp.name,
            effective_from=row.effective_from,
            standard_hours=row.standard_hours,
            basic_salary=row.basic_salary,
            special_allowance=row.special_allowance,
            fixed_ot_amount=row.fixed_ot_amount,
            break_minutes=row.break_minutes,
            bonus=row.bonus,
            telephone_allowance=row.telephone_allowance,
            housing_transport_allowance=row.housing_transport_allowance,
            change_source=row.change_source,
            salary_portion=portion,
            difference=Decimal("0.00"),
            created_at=row.created_at,
        )

    @staticmethod
    async def check_country_move(
        session: AsyncSession, employee_id: UUID, effective_from: date
    ) -> None:
        """Refuse a country move (DEC-86) that would mix currencies or touch an approved month.

        Salary amounts have no currency: they are read in the worker's country's. A salary row
        from the move date on was entered in the old currency, so it must be edited or deleted
        first (the move brings its own row for that date). An approved payroll run from the move
        date on can't be re-run, so it would keep the worker in the old country.
        """
        later = (
            (
                await session.execute(
                    select(EmployeeSalary.effective_from)
                    .where(
                        EmployeeSalary.employee_id == employee_id,
                        EmployeeSalary.effective_from >= effective_from,
                    )
                    .order_by(EmployeeSalary.effective_from)
                )
            )
            .scalars()
            .all()
        )
        if later:
            dates = ", ".join(d.isoformat() for d in later)
            raise AppError(
                code="SALARY_AFTER_MOVE",
                message=(
                    f"Salary changes from {dates} were entered in the current country's "
                    "currency. Edit or delete them on the Salary tab first; the move adds the "
                    "salary in the new currency."
                ),
                status_code=409,
            )
        approved = await session.scalar(
            select(PayrollRun.period_start)
            .join(PayrollRecord, PayrollRecord.payroll_run_id == PayrollRun.id)
            .where(
                PayrollRecord.employee_id == employee_id,
                PayrollRun.status == RUN_APPROVED,
                PayrollRun.period_end >= effective_from,
            )
            .limit(1)
        )
        if approved is not None:
            raise AppError(
                code="PAYROLL_APPROVED",
                message=(
                    f"The payroll of {approved:%B %Y} is approved with this worker in it, so the "
                    "move must start after it."
                ),
                status_code=409,
            )

    @staticmethod
    async def remove_country_move_salary(
        session: AsyncSession,
        employee_id: UUID,
        effective_from: date,
        actor_user_id: UUID | None,
        actor_role: str,
    ) -> int:
        """A cancelled move takes its salary row with it (the amounts are the other currency's)."""
        rows = (
            (
                await session.execute(
                    select(EmployeeSalary).where(
                        EmployeeSalary.employee_id == employee_id,
                        EmployeeSalary.effective_from == effective_from,
                        EmployeeSalary.change_source == COUNTRY_MOVE_SALARY_SOURCE,
                    )
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            await PayrollSalaryService.delete_future_salary_revision(
                session, employee_id, row.id, actor_user_id, actor_role
            )
        return len(rows)

    @staticmethod
    async def delete_future_salary_revision(
        session: AsyncSession,
        employee_id: UUID,
        salary_id: UUID,
        actor_user_id: UUID | None = None,
        actor_role: str = "ADMIN",
    ) -> bool:
        """Delete an existing future-dated salary revision (DEC-06). Rejects current/past rows."""
        emp = await session.get(Employee, employee_id)
        if not emp:
            raise AppError("EMPLOYEE_NOT_FOUND", "Employee not found", status_code=404)

        row = await session.get(EmployeeSalary, salary_id)
        if not row or row.employee_id != employee_id:
            raise AppError(
                "SALARY_REVISION_NOT_FOUND", "Salary revision not found", status_code=404
            )

        today_local = site_today(emp.country)
        if row.effective_from <= today_local:
            raise AppError(
                "CANNOT_MODIFY_HISTORICAL_SALARY",
                "Cannot delete historical or currently active salary revisions. Only future revisions can be deleted.",
                status_code=422,
            )
        _reject_crew_break_row(row, "delete")
        snapshot = _salary_snapshot(row)

        await session.delete(row)
        await session.flush()
        resynced = await _resync_crew_break_rows(session, employee_id, today_local)

        await AuditService.log_action(
            session=session,
            action="DELETE_FUTURE_SALARY_REVISION",
            entity_type="employee_salary",
            entity_id=str(salary_id),
            diff={"deleted_row": snapshot, "crew_break_rows_resynced": resynced},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            reason="Future salary revision deleted",
        )
        return True

    @staticmethod
    async def list_salary_structures(
        session: AsyncSession,
        country: str | None = None,
        as_of: date | None = None,
        scoped_employee_ids: list[UUID] | None = None,
    ) -> list[SalaryStructureListItem]:
        from sqlalchemy import select

        stmt = select(Employee).where(Employee.is_active == True)  # noqa: E712
        if country:
            stmt = stmt.where(Employee.country == country)
        if scoped_employee_ids is not None:
            stmt = stmt.where(Employee.id.in_(scoped_employee_ids))
        stmt = stmt.order_by(Employee.tally_id.asc())

        res = await session.execute(stmt)
        employees = list(res.scalars().all())

        items: list[SalaryStructureListItem] = []
        prov_cache: dict[str, Decimal] = {}
        bases_cache: dict[str, tuple[Decimal, Decimal, Decimal]] = {}

        async def get_bases(cntry: str, as_of_d: date) -> tuple[Decimal, Decimal, Decimal]:
            """The country's gratuity days, leave salary divisor and HR overhead rate (they
            were fixed at 30, 12 and 5% on this list)."""
            if cntry not in bases_cache:
                bases_cache[cntry] = (
                    await _required_decimal_setting(
                        session, "gratuity_days_per_year", cntry, as_of_d
                    ),
                    await _required_decimal_setting(
                        session, "leave_salary_divisor", cntry, as_of_d
                    ),
                    await _required_decimal_setting(session, "hr_overhead_rate", cntry, as_of_d),
                )
            return bases_cache[cntry]

        async def get_prov_sum(cntry: str, as_of_d: date) -> Decimal:
            if cntry in prov_cache:
                return prov_cache[cntry]
            total_prov = calculate_provisions(
                visa=await _required_decimal_setting(session, "provision_visa", cntry, as_of_d),
                air_ticket=await _required_decimal_setting(
                    session, "provision_air_ticket", cntry, as_of_d
                ),
                uniform=await _required_decimal_setting(
                    session, "provision_uniform", cntry, as_of_d
                ),
                accommodation=await _required_decimal_setting(
                    session, "provision_accommodation", cntry, as_of_d
                ),
                medical=await _required_decimal_setting(
                    session, "provision_medical", cntry, as_of_d
                ),
            )
            prov_cache[cntry] = total_prov
            return total_prov

        # One salary query per as-of date (one per country at most), not one per employee.
        emp_as_of = {e.id: as_of or site_today(e.country) for e in employees}
        salary_by_emp: dict[UUID, Any] = {}
        for as_of_day in set(emp_as_of.values()):
            salary_by_emp.update(
                await PayrollRepository.get_latest_salaries_for_employees(
                    session, [i for i, d in emp_as_of.items() if d == as_of_day], as_of_day
                )
            )

        for emp in employees:
            today = emp_as_of[emp.id]
            salary = salary_by_emp.get(emp.id)
            if salary:
                portion = calculate_salary_portion(
                    basic=salary.basic_salary,
                    special_allowance=salary.special_allowance,
                    fixed_ot=salary.fixed_ot_amount,
                    bonus=salary.bonus,
                    telephone_allowance=salary.telephone_allowance,
                    housing_transport_allowance=salary.housing_transport_allowance,
                )
                grat_days, leave_div, oh_rate = await get_bases(emp.country, today)
                grat = calculate_gratuity(salary.basic_salary, grat_days)
                leave_sal = calculate_leave_salary(salary.basic_salary, leave_div)
                prov_sum = await get_prov_sum(emp.country, today)
                per_month_prov = calculate_per_month_provision(prov_sum, grat, leave_sal)
                staff_cost = calculate_total_staff_cost(portion, per_month_prov)
                hr_oh_val = calculate_hr_overhead(staff_cost, oh_rate)
                final_val = calculate_final_total_staff_cost(staff_cost, hr_oh_val)

                items.append(
                    SalaryStructureListItem(
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        name=emp.name,
                        role=emp.role,
                        country=emp.country,
                        standard_hours=salary.standard_hours,
                        salary_portion=portion,
                        basic_salary=salary.basic_salary,
                        special_allowance=salary.special_allowance,
                        fixed_ot_amount=salary.fixed_ot_amount,
                        bonus=salary.bonus,
                        telephone_allowance=salary.telephone_allowance,
                        housing_transport_allowance=salary.housing_transport_allowance,
                        gratuity=grat,
                        leave_salary=leave_sal,
                        per_month_provision=per_month_prov,
                        total_staff_cost=staff_cost,
                        hr_oh=hr_oh_val,
                        final_cost=final_val,
                        break_minutes=salary.break_minutes,
                        effective_from=salary.effective_from,
                        last_change_date=salary.effective_from,
                        difference=Decimal("0.00"),
                    )
                )
            else:
                items.append(
                    SalaryStructureListItem(
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        name=emp.name,
                        role=emp.role,
                        country=emp.country,
                        standard_hours=Decimal("8.0"),
                        salary_portion=Decimal("0.00"),
                        basic_salary=Decimal("0.00"),
                        effective_from=emp.join_date or today,
                        last_change_date=None,
                        difference=Decimal("0.00"),
                    )
                )
        return items

    @staticmethod
    async def propagate_crew_break_to_worker(
        session: AsyncSession,
        worker_id: UUID,
        break_minutes: int | None,
        effective_from: date,
        actor_user_id: UUID | None = None,
        actor_role: str = "ADMIN",
    ) -> None:
        """Propagate supervisor crew break to a worker's effective-dated salary structure.

        Rules:
        a) Future-dated salary rows: set new break on all rows where effective_from > chosen date.
        b) Same-date row: if row exists with effective_from == chosen date, update break_minutes.
        c) Locked periods: reject effective date inside a month with APPROVED payroll run.
        d) Mark created/updated row with change_source = 'CREW_BREAK'.
        e) Recalculate unlocked past attendance dates if effective_from < today.
        """
        worker = await session.get(Employee, worker_id)
        if not worker:
            return

        # Query all salary rows for worker
        stmt = (
            select(EmployeeSalary)
            .where(EmployeeSalary.employee_id == worker_id)
            .order_by(EmployeeSalary.effective_from.asc())
        )
        res = await session.execute(stmt)
        all_salaries = list(res.scalars().all())

        same_date_row = next((s for s in all_salaries if s.effective_from == effective_from), None)
        future_rows = [s for s in all_salaries if s.effective_from > effective_from]
        prior_rows = [s for s in all_salaries if s.effective_from < effective_from]
        row_in_force = same_date_row or (prior_rows[-1] if prior_rows else None)

        future_needs_update = any(s.break_minutes != break_minutes for s in future_rows)

        # Idempotency and baseline check
        if row_in_force:
            if same_date_row:
                if same_date_row.break_minutes == break_minutes and not future_needs_update:
                    return
            else:
                if row_in_force.break_minutes == break_minutes and not future_needs_update:
                    return
        else:
            # Worker has no salary row on or before effective date: only update future rows (if any) and return; do not invent amounts.
            if not future_needs_update:
                return

        # Check c: Locked period check via PayrollRun
        pay_run_stmt = (
            select(PayrollRun.id)
            .where(
                PayrollRun.country
                == await country_on(session, worker.id, worker.country, effective_from),
                PayrollRun.status == "APPROVED",
                PayrollRun.period_start <= effective_from,
                PayrollRun.period_end >= effective_from,
            )
            .limit(1)
        )
        approved_run = (await session.execute(pay_run_stmt)).scalars().first()
        if approved_run:
            raise AppError(
                code="PAYROLL_PERIOD_LOCKED",
                message=f"Cannot apply crew break to {effective_from}: period is locked by an approved payroll run.",
                status_code=422,
            )

        # Check if attendance is locked for finalized payroll
        from fw.modules.attendance.models import AttendanceRecord

        att_locked_stmt = (
            select(AttendanceRecord.id)
            .where(
                AttendanceRecord.employee_id == worker_id,
                AttendanceRecord.work_date >= effective_from,
                AttendanceRecord.locked.is_(True),
            )
            .limit(1)
        )
        if (await session.execute(att_locked_stmt)).scalars().first():
            raise AppError(
                code="PAYROLL_PERIOD_LOCKED",
                message=f"Cannot apply crew break to {effective_from}: attendance is locked for finalized payroll.",
                status_code=422,
            )

        if same_date_row:
            same_date_row.break_minutes = break_minutes
            if same_date_row.change_source == "CREW_BREAK":
                same_date_row.change_source = "CREW_BREAK"
        elif prior_rows:
            latest_prior = prior_rows[-1]
            if latest_prior.break_minutes != break_minutes:
                new_sal = EmployeeSalary(
                    employee_id=worker_id,
                    effective_from=effective_from,
                    standard_hours=latest_prior.standard_hours,
                    basic_salary=latest_prior.basic_salary,
                    special_allowance=latest_prior.special_allowance,
                    fixed_ot_amount=latest_prior.fixed_ot_amount,
                    bonus=latest_prior.bonus,
                    telephone_allowance=latest_prior.telephone_allowance,
                    housing_transport_allowance=latest_prior.housing_transport_allowance,
                    break_minutes=break_minutes,
                    change_source="CREW_BREAK",
                    created_by_user_id=actor_user_id,
                )
                session.add(new_sal)
        else:
            # Worker has no salary row on or before effective date. Do not invent amounts!
            pass

        # Update all future rows
        for fut in future_rows:
            if fut.break_minutes != break_minutes:
                fut.break_minutes = break_minutes

        await session.flush()

        await AuditService.log_action(
            session=session,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action="CREW_BREAK_PROPAGATED",
            entity_type="employee_salary",
            entity_id=str(worker_id),
            diff={"break_minutes": break_minutes, "effective_from": str(effective_from)},
            reason="Supervisor crew break propagation",
        )

        # Recalculate past attendance for dates from effective_from up to yesterday (if effective_from < today)
        today = site_today()
        if effective_from < today:
            from fw.modules.attendance import AttendanceRecord, AttendanceService

            curr_date = effective_from
            while curr_date < today:
                att_q = select(AttendanceRecord).where(
                    AttendanceRecord.employee_id == worker_id,
                    AttendanceRecord.work_date == curr_date,
                    AttendanceRecord.locked.is_(False),
                )
                att_rec = (await session.execute(att_q)).scalar_one_or_none()
                if att_rec:
                    await AttendanceService.recalculate_day(
                        session=session,
                        employee_id=worker_id,
                        work_date=curr_date,
                        reason="CREW_BREAK_PROPAGATION",
                    )
                curr_date += timedelta(days=1)

    @staticmethod
    async def propagate_crew_break_to_supervisor_crew(
        session: AsyncSession,
        supervisor_id: UUID,
        break_minutes: int | None,
        effective_from: date,
        actor_user_id: UUID | None = None,
        actor_role: str = "ADMIN",
    ) -> int:
        """Find all active workers reporting to supervisor_id and propagate the crew break."""
        from fw.modules.org.models import EmployeeReportingLine

        stmt = select(EmployeeReportingLine.employee_id).where(
            EmployeeReportingLine.manager_id == supervisor_id,
            EmployeeReportingLine.relationship == "SUPERVISOR",
            EmployeeReportingLine.is_active == True,  # noqa: E712
        )
        worker_ids = (await session.execute(stmt)).scalars().all()
        for wid in worker_ids:
            await PayrollSalaryService.propagate_crew_break_to_worker(
                session=session,
                worker_id=wid,
                break_minutes=break_minutes,
                effective_from=effective_from,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )
        return len(worker_ids)


def _join_parts(parts: list[str]) -> str:
    """'a', 'a and b', 'a, b and c'."""
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _employed_in_snapshot(snapshot: dict[str, Any] | None, run: PayrollRun) -> tuple[date, date]:
    """The days employed a payroll record was calculated for (DEC-90). A record from before
    DEC-90 has none: it paid the whole month."""
    employment = (snapshot or {}).get("employment") or {}
    if not employment.get("employed_from") or not employment.get("employed_to"):
        return run.period_start, run.period_end
    return (
        date.fromisoformat(employment["employed_from"]),
        date.fromisoformat(employment["employed_to"]),
    )


def _joiner_leaver_line(snapshot: dict[str, Any] | None) -> tuple[str, str] | None:
    """The draft's information line for a joiner or leaver (DEC-90), as (type, details)."""
    employment = (snapshot or {}).get("employment") or {}
    joined, left = employment.get("joined_in_month"), employment.get("left_in_month")
    if not joined and not left:
        return None
    first = date.fromisoformat(employment["employed_from"])
    last = date.fromisoformat(employment["employed_to"])
    when = []
    if joined:
        when.append(f"joined on {first:%d %b %Y}")
    if left:
        when.append(f"last working day {last:%d %b %Y}")
    when_text = _join_parts(when)
    details = (
        f"{when_text[0].upper()}{when_text[1:]}: fixed pay and provisions prorated by calendar days, "
        f"{employment['days_employed']} of {employment['days_in_month']} days (DEC-90)."
    )
    outside = int(employment.get("attendance_days_not_employed") or 0)
    if outside:
        details += (
            f" {outside} attendance day{'s' if outside != 1 else ''} outside these days "
            f"{'are' if outside != 1 else 'is'} not paid or deducted."
        )
    return ("LEFT_IN_MONTH" if left else "JOINED_IN_MONTH"), details


async def _employment_changed(session: AsyncSession, run: PayrollRun) -> list[str]:
    """Tally IDs of the workers whose days employed in the run's month changed after the draft
    (DEC-90): a join date or last working day set or edited, a deactivation or reactivation, so
    someone joined, left or came back. Compared with what each record was calculated for, so a
    change to anything else on the profile doesn't count."""
    members = await PayrollRepository.get_employees_for_month(
        session, run.country, run.period_start, run.period_end
    )
    now = {
        e.id: employed_period(run.period_start, run.period_end, e.join_date, e.employment_end_date)
        for e in members
    }
    rows = (
        await session.execute(
            select(PayrollRecord.employee_id, PayrollRecord.snapshot).where(
                PayrollRecord.payroll_run_id == run.id
            )
        )
    ).all()
    then = {employee_id: _employed_in_snapshot(snap, run) for employee_id, snap in rows}
    changed = (set(now) ^ set(then)) | {e for e in set(now) & set(then) if now[e] != then[e]}
    if not changed:
        return []
    tallies = await session.scalars(
        select(Employee.tally_id).where(Employee.id.in_(changed)).order_by(Employee.tally_id)
    )
    return list(tallies)


def _regular_shortfall(calc: AttendanceCalculation) -> int:
    """The day's shortfall in regular hours: what payroll may deduct (PAY-1, owner 15 Dec 2026).
    Hours that would be overtime if worked are never deducted (see the rule's docstring)."""
    return regular_shortfall_minutes(
        calc.shortfall_minutes or 0,
        required_minutes=calc.required_minutes or 0,
        worked_minutes=calc.worked_minutes or 0,
        standard_minutes=calc.standard_hours_minutes or 0,
        is_ot2_day=calc.day_type == "OT2_DAY",
    )


class PayrollService:
    """Service managing month-end payroll runs, approvals, and budget costing."""

    @staticmethod
    async def check_new_run(session: AsyncSession, payload: PayrollRunCreate) -> list[PayrollRun]:
        """Refuse a run that isn't exactly one calendar month, or that clashes with another run of
        the country (DEC-79, owner 9 Dec 2026). Returns the month's drafts a re-run replaces.

        - 422 ``PAYROLL_PERIOD_NOT_MONTH``: not the 1st to the month's last day.
        - 409 ``PAYROLL_ALREADY_APPROVED``: the month is approved.
        - 409 ``PAYROLL_PERIOD_OVERLAP``: another run (approved, or a draft for a different
          period) shares days with the month. Cancelled runs don't count.
        """
        start, end, country = payload.period_start, payload.period_end, payload.country
        if not is_calendar_month(start, end):
            raise AppError(
                code="PAYROLL_PERIOD_NOT_MONTH",
                message=(
                    "A payroll run covers one calendar month, from the 1st to the month's last "
                    f"day ({start} to {end} is not)."
                ),
                status_code=422,
                extra={"period_start": str(start), "period_end": str(end)},
            )
        same_month: list[PayrollRun] = []
        for run in await PayrollRepository.overlapping_runs(session, start, end, country):
            same = run.period_start == start and run.period_end == end
            if run.status == RUN_APPROVED and same:
                raise AppError(
                    code="PAYROLL_ALREADY_APPROVED",
                    message=f"Payroll for {start} to {end} ({country}) is already APPROVED and locked.",
                    status_code=409,
                )
            if same and run.status == RUN_DRAFT:
                same_month.append(run)
                continue
            raise AppError(
                code="PAYROLL_PERIOD_OVERLAP",
                message=(
                    f"Payroll run #{run.run_no} for {run.period_start} to {run.period_end} "
                    f"({country}, {run.status}) overlaps {start} to {end}."
                    + (" Cancel that draft first." if run.status == RUN_DRAFT else "")
                ),
                status_code=409,
                extra={"payroll_run_id": str(run.id), "status": run.status},
            )
        return same_month

    @staticmethod
    async def cancel_run(
        session: AsyncSession,
        run_id: UUID,
        user_id: UUID,
        actor_role: str | None = None,
        reason: str | None = None,
    ) -> PayrollRunRead:
        """Cancel a DRAFT run (DEC-79): it is kept for history, ignored by reports, reminders
        and the one-run-per-month check, and the month can be generated again. An approved run
        is final."""
        run = (
            await session.execute(
                select(PayrollRun).where(PayrollRun.id == run_id).with_for_update()
            )
        ).scalar_one_or_none()
        if not run:
            raise AppError(code="NOT_FOUND", message="Payroll run not found", status_code=404)
        if run.status == RUN_APPROVED:
            raise AppError(
                code="PAYROLL_ALREADY_APPROVED",
                message="An approved payroll run is final and can't be cancelled.",
                status_code=409,
            )
        if run.status != RUN_CANCELLED:
            now = datetime.now(UTC)
            run.status = RUN_CANCELLED
            run.updated_at = now
            await AuditService.log_action(
                session=session,
                actor_user_id=user_id,
                actor_role=actor_role,
                action="PAYROLL_CANCELLED",
                entity_type="payroll_runs",
                entity_id=str(run.id),
                diff={"status": {"old": RUN_DRAFT, "new": RUN_CANCELLED}, "cancelled_at": str(now)},
                reason=reason
                or f"Cancelled payroll run #{run.run_no} for {run.period_start} to {run.period_end}",
            )
            await session.commit()
        record_count = await session.scalar(
            select(func.count(PayrollRecord.id)).where(PayrollRecord.payroll_run_id == run.id)
        )
        return _run_read(run, int(record_count or 0))

    @staticmethod
    async def generate_draft_run(
        session: AsyncSession,
        payload: PayrollRunCreate,
        user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> PayrollRunDetailRead:
        """Generate or re-run a DRAFT monthly payroll run.

        Picks up approved attendance records, salary structures, leave, and settings.
        """
        # 1. One calendar month per country (DEC-79): refuse anything else; a re-run replaces
        # the month's draft and takes the next run number.
        replaced_drafts = await PayrollService.check_new_run(session, payload)
        run_no = (
            await PayrollRepository.max_run_no(
                session, payload.period_start, payload.period_end, payload.country
            )
            + 1
        )
        for draft in replaced_drafts:
            await PayrollRepository.delete_draft_run(session, draft.id)

        # 2. Resolve effective settings for the country as of period_end

        ot_divisor = await _required_decimal_setting(
            session, "standard_ot_divisor_hours", payload.country, payload.period_end
        )
        ot1_multiplier = await _required_decimal_setting(
            session, "ot1_multiplier", payload.country, payload.period_end
        )
        ot2_multiplier = await _required_decimal_setting(
            session, "ot2_multiplier", payload.country, payload.period_end
        )
        hr_oh_rate = await _required_decimal_setting(
            session, "hr_overhead_rate", payload.country, payload.period_end
        )
        # Gratuity and leave salary bases, per country (they were fixed at 30 and 12).
        gratuity_days = await _required_decimal_setting(
            session, "gratuity_days_per_year", payload.country, payload.period_end
        )
        leave_divisor = await _required_decimal_setting(
            session, "leave_salary_divisor", payload.country, payload.period_end
        )

        # Seeded keys (migration 0003, Company_Settings); no hard-coded fallback.
        visa_prov = await _required_decimal_setting(
            session, "provision_visa", payload.country, payload.period_end
        )
        air_prov = await _required_decimal_setting(
            session, "provision_air_ticket", payload.country, payload.period_end
        )
        uniform_prov = await _required_decimal_setting(
            session, "provision_uniform", payload.country, payload.period_end
        )
        accom_prov = await _required_decimal_setting(
            session, "provision_accommodation", payload.country, payload.period_end
        )
        medical_prov = await _required_decimal_setting(
            session, "provision_medical", payload.country, payload.period_end
        )

        # How much of each day's shortfall is deducted (DEC-75, pending client confirmation).
        shortfall_grace_applies = _bool_setting(
            await _required_setting(
                session, "shortfall_grace_applies", payload.country, payload.period_end
            )
        )
        shortfall_rounding = int(
            await _required_decimal_setting(
                session, "shortfall_rounding_minutes", payload.country, payload.period_end
            )
        )
        # Which leave types are paid (DEC-78, pending client confirmation, C6).
        paid_leave_types = paid_leave_types_or_default(
            await _required_setting(
                session, "paid_leave_types", payload.country, payload.period_end
            )
        )
        # Drivers' planned days (DEC-76): the country's time rules, loaded once if needed.
        driver_rules: list[TimeRuleDefinition] | None = None
        driver_defaults: dict[date, DefaultTimes] = {}

        company_provisions = calculate_provisions(
            visa=visa_prov,
            air_ticket=air_prov,
            uniform=uniform_prov,
            accommodation=accom_prov,
            medical=medical_prov,
        )
        # The run's currency: the country's `currency` setting (AED / SAR).
        currency = str(
            await SettingsService.get_setting(
                session, "currency", country=payload.country, as_of=payload.period_end
            )
            or default_currency(payload.country)
        )

        # 3. Create PayrollRun header
        run = PayrollRun(
            period_start=payload.period_start,
            period_end=payload.period_end,
            country=payload.country,
            status="DRAFT",
            run_no=run_no,
            created_by="USER" if user_id else "SYSTEM",
            created_by_user_id=user_id,
            calculation_version="1.0",
            notes=payload.notes,
        )
        await PayrollRepository.create_run(session, run)

        # 4. Fetch period data. Everyone employed for at least one day of the month, including
        # a worker deactivated before the draft (DEC-90).
        employees = await PayrollRepository.get_employees_for_month(
            session, payload.country, payload.period_start, payload.period_end
        )
        days_in_month = days_in(payload.period_start, payload.period_end)
        attendance_pairs = await PayrollRepository.get_attendance_calculations_for_period(
            session, payload.period_start, payload.period_end, payload.country
        )
        leave_requests = await PayrollRepository.get_leave_requests_for_period(
            session, payload.period_start, payload.period_end, payload.country
        )
        scheduled_items = await PayrollRepository.get_scheduled_work_for_period(
            session, payload.period_start, payload.period_end, payload.country
        )
        # Leave counts working days only (DEC-80): the country's public holidays are not.
        holidays = await PayrollRepository.get_public_holidays(
            session, payload.period_start, payload.period_end, payload.country
        )

        # Group attendance calculations and leave by employee
        att_by_emp: dict[UUID, list[tuple]] = {}
        for record, calc in attendance_pairs:
            att_by_emp.setdefault(record.employee_id, []).append((record, calc))

        leave_by_emp: dict[UUID, list] = {}
        for leave in leave_requests:
            leave_by_emp.setdefault(leave.employee_id, []).append(leave)

        sched_by_emp: dict[UUID, list] = {}
        for item in scheduled_items:
            sched_by_emp.setdefault(item.employee_id, []).append(item)

        records_to_create: list[PayrollRecord] = []
        cost_allocations_to_create: list[JobCostAllocation] = []
        # Supervision cost (DEC-77): the run's direct cost per worksite (the overhead pool's
        # weights) and the people whose cost goes by responsibility instead.
        direct_cost_by_site: dict[UUID, Decimal] = {}
        needs_supervision: list[tuple[Employee, PayrollRecord, Decimal, dict[str, Any]]] = []

        # Totals accumulators
        t_scheduled_hours = Decimal("0.0")
        t_worked_hours = Decimal("0.0")
        t_ot1_hours = Decimal("0.0")
        t_ot2_hours = Decimal("0.0")
        t_ot1_amount = Decimal("0.00")
        t_ot2_amount = Decimal("0.00")
        t_gross = Decimal("0.00")
        t_net = Decimal("0.00")
        t_prov = Decimal("0.00")
        t_staff_cost = Decimal("0.00")
        t_final_cost = Decimal("0.00")
        not_tracked_count = 0
        missing_salary_count = 0
        joiners_count = 0
        leavers_count = 0

        # Salaries and worksite minutes for everyone in two queries, not two per employee
        # (Batch 9 step 4).
        emp_ids = [e.id for e in employees]
        salary_by_emp = await PayrollRepository.get_latest_salaries_for_employees(
            session, emp_ids, payload.period_end
        )
        # Job cost allocation weights: approved attended minutes per worksite (owner, 25 Nov
        # 2026), the same hours as planned vs actual. Scheduled minutes are only the fallback
        # for a worker with no approved attended minutes in the period.
        attended_by_emp = minutes_per_employee_worksite(
            await approved_attended_minutes(
                session, payload.period_start, payload.period_end, employee_ids=emp_ids
            )
        )
        scheduled_by_emp = await PayrollRepository.get_allocated_minutes_per_worksite_for_employees(
            session, emp_ids, payload.period_start, payload.period_end
        )

        total_emps = len(employees)
        for emp_no, emp in enumerate(employees):
            # Progress for a background job, and a turn for other requests (Batch 9 step 4).
            if emp_no % 25 == 0:
                await report_progress("employees", emp_no, total_emps)
                await yield_to_loop()
            salary = salary_by_emp.get(emp.id)
            std_hours = salary.standard_hours if salary else Decimal("8.0")
            basic_sal = salary.basic_salary if salary else Decimal("0.00")
            salary_id = salary.id if salary else None

            # The days employed in the month (DEC-90, owner answer O11): from the join date up
            # to the last working day. The membership query only returns workers with at least
            # one such day.
            employed = employed_period(
                payload.period_start,
                payload.period_end,
                emp.join_date,
                emp.employment_end_date,
            ) or (payload.period_start, payload.period_end)
            employed_from, employed_to = employed
            days_employed = days_in(employed_from, employed_to)
            joined_in_month = employed_from > payload.period_start
            left_in_month = employed_to < payload.period_end
            joiners_count += int(joined_in_month)
            leavers_count += int(left_in_month)

            def _employed(day: date, first: date = employed_from, last: date = employed_to) -> bool:
                return first <= day <= last

            # Fixed monthly pay, prorated by calendar days for a joiner or leaver (DEC-90):
            # the whole salary portion (basic and every fixed allowance) / days in the month
            # x days employed. A full month is unchanged.
            if salary:
                salary_portion_full = calculate_salary_portion(
                    basic=salary.basic_salary,
                    special_allowance=salary.special_allowance,
                    fixed_ot=salary.fixed_ot_amount,
                    bonus=salary.bonus,
                    telephone_allowance=salary.telephone_allowance,
                    housing_transport_allowance=salary.housing_transport_allowance,
                )
            else:
                salary_portion_full = Decimal("0.00")
            salary_portion = prorated(salary_portion_full, days_employed, days_in_month)

            # Compute hours from attendance and schedule, on the days employed only: a day
            # before the join date or after the last working day (a deactivation entered after
            # day close had marked the days absent) is neither paid nor deducted (DEC-90).
            emp_sched = [s for s in sched_by_emp.get(emp.id, []) if _employed(s.work_date)]
            scheduled_hours = sum(
                (Decimal(str(s.assigned_hours)) for s in emp_sched),
                Decimal("0.0"),
            )
            # A driver's Sched is their planned camp-to-camp days, the plan attendance measures
            # them against (DEC-76), not the hours of the site jobs they drive to.
            scheduled_hours_basis = "SITE_HOURS"
            if emp.is_driver and emp_sched:
                if driver_rules is None:
                    driver_rules = time_rule_definitions(
                        await country_time_rules(session, payload.country)
                    )
                scheduled_hours, used_plan = await _driver_scheduled_hours(
                    session,
                    emp,
                    emp_sched,
                    salary.break_minutes if salary else None,
                    driver_rules,
                    driver_defaults,
                    payload.country,
                )
                if used_plan:
                    scheduled_hours_basis = "DRIVER_PLAN"

            emp_leaves = leave_by_emp.get(emp.id, [])
            approved_leave_dates: set[date] = set()
            for lv in emp_leaves:
                start_d = max(lv.from_date, employed_from)
                end_d = min(lv.to_date, employed_to)
                cur_ld = start_d
                while cur_ld <= end_d:
                    approved_leave_dates.add(cur_ld)
                    cur_ld += timedelta(days=1)

            all_att = att_by_emp.get(emp.id, [])
            emp_att = [(r, c) for r, c in all_att if _employed(r.work_date)]
            attendance_days_not_employed = len(all_att) - len(emp_att)
            # Not tracked this month (owner, 7 Dec 2026; DEC-49 kept): a supervisor,
            # superintendent, engineer or other non-worker with no scheduled work and no
            # attendance. The screen shows "Not tracked" and no shortfall is ever counted;
            # approved unpaid leave is still deducted.
            not_tracked = emp.role != "WORKER" and not emp_sched and not emp_att
            if not_tracked:
                not_tracked_count += 1
            worked_hours = Decimal("0.0")
            ot1_hours = Decimal("0.0")
            ot2_hours = Decimal("0.0")
            shortfall_minutes_deducted = 0
            shortfall_minutes_measured = 0
            # Of the measured shortfall, the part in overtime hours: never deducted (PAY-1).
            shortfall_minutes_in_overtime_hours = 0
            # Shortfall beyond the grace on days still in review: not deducted yet (DEC-85).
            shortfall_minutes_pending = 0
            source_calc_ids: list[str] = []

            for rec, calc in emp_att:
                source_calc_ids.append(str(calc.id))
                # Productive/worked hours
                worked_m = Decimal(str(calc.worked_minutes or 0))
                worked_hours += round_money(worked_m / Decimal("60"))

                # A day counts once approved: review_status APPROVED, or a day with nothing to
                # review (no review reasons) that was not rejected.
                is_approved = rec.review_status == "APPROVED" or (
                    not calc.review_reasons and rec.review_status != "REJECTED"
                )

                # Shortfall minutes (DEC-30). Approved leave days never count here: the leave
                # lines below already pay or deduct them (counting the leave day's shortfall too
                # deducted unpaid leave twice and paid leave once).
                # Deducted only once the day's review is approved, like overtime (DEC-85, owner
                # 11 Dec 2026, pending client confirmation with C5): an ABSENT day needs an
                # explicit APPROVED (owner, 25 Nov 2026), and so does a short day, since a
                # shortfall beyond the grace puts it in review ("Short hours"). Until then the
                # draft lists it as pending review (PENDING_SHORTFALL, PENDING_ABSENCE) and keeps
                # the minutes in the snapshot; a rejected day is not deducted.
                # Only the shortfall in regular hours can be deducted (PAY-1, owner 15 Dec 2026):
                # hours beyond the standard day are overtime hours, paid when worked and never
                # deducted when missed, and a holiday or weekly off is a paid day off, never
                # deducted (DEC-89).
                # Of that, only the part DEC-75 deducts: nothing inside the day's grace, whole
                # blocks of `shortfall_rounding_minutes` rounded down.
                if (
                    calc.shortfall_minutes
                    and calc.shortfall_minutes > 0
                    and rec.work_date not in approved_leave_dates
                ):
                    regular_shortfall = _regular_shortfall(calc)
                    deductible = deductible_shortfall_minutes(
                        regular_shortfall,
                        calc.grace_minutes or 0,
                        grace_applies=shortfall_grace_applies,
                        rounding_minutes=shortfall_rounding,
                    )
                    counts = (
                        rec.review_status == "APPROVED"
                        if calc.business_status == "ABSENT"
                        else is_approved
                    )
                    if counts:
                        shortfall_minutes_measured += calc.shortfall_minutes
                        shortfall_minutes_in_overtime_hours += (
                            calc.shortfall_minutes - regular_shortfall
                        )
                        shortfall_minutes_deducted += deductible
                    elif rec.review_status != "REJECTED":
                        shortfall_minutes_pending += deductible

                # Overtime: ONLY calculate if approved (as above)
                if is_approved:
                    if calc.ot1_minutes and calc.ot1_minutes > 0:
                        ot1_hours += round_money(Decimal(str(calc.ot1_minutes)) / Decimal("60"))
                    if calc.ot2_minutes and calc.ot2_minutes > 0:
                        ot2_hours += round_money(Decimal(str(calc.ot2_minutes)) / Decimal("60"))

            shortfall_hours = round_money(Decimal(shortfall_minutes_deducted) / Decimal("60"))

            # Leave hours
            paid_leave_hours = Decimal("0.0")
            unpaid_leave_hours = Decimal("0.0")

            # Working days only (DEC-80, pending client confirmation, C7): the worker's weekly
            # off (their own, else the country's) and public holidays are not leave days.
            weekly_off = (
                emp.weekly_off_day or country_or_default(payload.country).default_weekly_off_day
            )
            for lv in emp_leaves:
                days_count = leave_working_days(
                    lv.from_date,
                    lv.to_date,
                    employed_from,
                    employed_to,
                    weekly_off_day=weekly_off,
                    holidays=holidays,
                )
                if days_count:
                    h = Decimal(days_count) * std_hours
                    # Paid or not by leave type: the `paid_leave_types` setting (DEC-78).
                    if payload.treat_leaves_as_paid or lv.leave_type in paid_leave_types:
                        paid_leave_hours += h
                    else:
                        unpaid_leave_hours += h
            # Never more than the month's basic for leave (DEC-80): the hours deducted stop at
            # the divisor (basic / divisor per hour), prorated like the basic for a joiner or
            # leaver (DEC-90); the snapshot keeps the hours counted.
            unpaid_leave_hours_counted = unpaid_leave_hours
            unpaid_leave_hours = capped_unpaid_leave_hours(
                unpaid_leave_hours, ot_divisor * days_employed / days_in_month
            )

            if not_tracked:
                shortfall_hours = Decimal("0.0")
                shortfall_minutes_pending = 0

            # Missed hours deduction
            missed_unpaid_hours = unpaid_leave_hours + shortfall_hours
            missed_deduction = calculate_missed_hours_deduction(
                basic_salary=basic_sal,
                missed_hours=missed_unpaid_hours,
                divisor=ot_divisor,
            )

            # OT rates and amounts
            ot1_rate = calculate_hourly_ot_rate(basic_sal, ot1_multiplier, ot_divisor)
            ot2_rate = calculate_hourly_ot_rate(basic_sal, ot2_multiplier, ot_divisor)
            ot1_amount = round_money(ot1_hours * ot1_rate)
            ot2_amount = round_money(ot2_hours * ot2_rate)

            # Gross & Net
            gross_pay = calculate_gross_pay(
                salary_portion=salary_portion,
                ot1_amount=ot1_amount,
                ot2_amount=ot2_amount,
                missed_hours_deduction=missed_deduction,
            )
            net_pay = gross_pay  # zero deductions per DEC-30

            # Employer provisions & cost. Without a salary structure there is no real cost yet
            # (owner, 7 Dec 2026): provisions alone are not shown or counted. The record keeps
            # zero costs, gets no job cost allocation and stays out of the run's totals until a
            # salary exists and the draft is recalculated.
            # Prorated like the fixed pay for a joiner or leaver (DEC-90).
            gratuity = prorated(
                calculate_gratuity(basic_sal, gratuity_days), days_employed, days_in_month
            )
            leave_salary = prorated(
                calculate_leave_salary(basic_sal, leave_divisor), days_employed, days_in_month
            )
            record_provisions = (
                prorated(company_provisions, days_employed, days_in_month)
                if salary
                else Decimal("0.00")
            )
            per_month_prov = calculate_per_month_provision(
                provisions_sum=record_provisions,
                gratuity=gratuity,
                leave_salary=leave_salary,
            )
            total_staff_cost = calculate_total_staff_cost(gross_pay, per_month_prov)
            hr_oh = calculate_hr_overhead(total_staff_cost, hr_oh_rate)
            final_cost = calculate_final_total_staff_cost(total_staff_cost, hr_oh)
            if not salary:
                missing_salary_count += 1

            snapshot = {
                "settings": {
                    "ot_divisor": str(ot_divisor),
                    "ot1_multiplier": str(ot1_multiplier),
                    "ot2_multiplier": str(ot2_multiplier),
                    "hr_overhead_rate": str(hr_oh_rate),
                    "treat_leaves_as_paid": payload.treat_leaves_as_paid,
                    "currency": currency,
                    "shortfall_grace_applies": shortfall_grace_applies,
                    "shortfall_rounding_minutes": shortfall_rounding,
                    "paid_leave_types": sorted(paid_leave_types),
                    "provisions": {
                        "visa": str(visa_prov),
                        "air_ticket": str(air_prov),
                        "uniform": str(uniform_prov),
                        "accommodation": str(accom_prov),
                        "medical": str(medical_prov),
                    },
                },
                "salary": {
                    "standard_hours": str(std_hours),
                    # The six components that add up to salary_portion (v1.16.0).
                    **salary_snapshot(salary),
                    "salary_portion": str(salary_portion),
                    # The full month's fixed pay, before proration (DEC-90).
                    "salary_portion_full_month": str(salary_portion_full),
                },
                # Joiners and leavers (DEC-90): the days employed in the month, by which the
                # fixed pay and the provisions are prorated.
                "employment": {
                    "days_in_month": days_in_month,
                    "days_employed": days_employed,
                    "employed_from": employed_from.isoformat(),
                    "employed_to": employed_to.isoformat(),
                    "joined_in_month": joined_in_month,
                    "left_in_month": left_in_month,
                    # Attendance days outside the days employed: not paid or deducted.
                    "attendance_days_not_employed": attendance_days_not_employed,
                },
                "attendance_calculation_ids": source_calc_ids,
                "ot1_rate": str(ot1_rate),
                "ot2_rate": str(ot2_rate),
                "missed_hours": str(missed_unpaid_hours),
                # DEC-80: leave on working days only; the unpaid hours counted before the cap.
                "leave_days_basis": "WORKING_DAYS",
                "weekly_off_day": weekly_off,
                "unpaid_leave_hours_counted": str(unpaid_leave_hours_counted),
                "unpaid_leave_capped": unpaid_leave_hours_counted > unpaid_leave_hours,
                # DEC-75: the shortfall measured on counted days, and the part deducted.
                "shortfall_minutes_measured": shortfall_minutes_measured,
                # PAY-1: the measured minutes that were overtime hours, so never deducted.
                "shortfall_minutes_in_overtime_hours": shortfall_minutes_in_overtime_hours,
                "shortfall_minutes_deducted": shortfall_minutes_deducted,
                # DEC-85: what would be deducted once the days in review are approved.
                "shortfall_minutes_pending": shortfall_minutes_pending,
                "missed_hours_deduction": str(missed_deduction),
                "not_tracked": not_tracked,
                "missing_salary_structure": salary is None,
                # SITE_HOURS, or DRIVER_PLAN: a driver's planned camp-to-camp days (DEC-76).
                "scheduled_hours_basis": scheduled_hours_basis,
            }

            rec = PayrollRecord(
                # Set now: the job cost allocations below point at it before the flush.
                id=uuid4(),
                payroll_run_id=run.id,
                employee_id=emp.id,
                salary_id=salary_id,
                standard_hours=std_hours,
                scheduled_hours=scheduled_hours,
                worked_hours=worked_hours,
                paid_leave_hours=paid_leave_hours,
                unpaid_leave_hours=unpaid_leave_hours,
                shortfall_hours=shortfall_hours,
                missed_hours_deduction=missed_deduction,
                ot1_hours=ot1_hours,
                ot2_hours=ot2_hours,
                salary_portion=salary_portion,
                ot1_amount=ot1_amount,
                ot2_amount=ot2_amount,
                gross_pay=gross_pay,
                net_pay=net_pay,
                gratuity=gratuity,
                leave_salary=leave_salary,
                provisions=record_provisions,
                per_month_provision=per_month_prov,
                total_staff_cost=total_staff_cost,
                hr_oh_amount=hr_oh,
                final_total_staff_cost=final_cost,
                snapshot=snapshot,
            )
            records_to_create.append(rec)

            # Job cost allocations: final cost split by approved attended minutes per worksite
            # (scheduled minutes when the worker attended nothing approved). The parts add up
            # to the final cost exactly.
            worksite_minutes, basis = (
                allocation_minutes(
                    attended_by_emp.get(emp.id, {}), scheduled_by_emp.get(emp.id, {})
                )
                if salary
                else ({}, "NO_SALARY")
            )
            snapshot["cost_allocation_basis"] = basis
            shares = split_by_weights(
                final_cost, {ws: Decimal(m) for ws, m in worksite_minutes.items()}
            )
            for ws_id, minutes in worksite_minutes.items():
                amount = shares.get(ws_id, Decimal("0.00"))
                direct_cost_by_site[ws_id] = direct_cost_by_site.get(ws_id, Decimal("0")) + amount
                cost_allocations_to_create.append(
                    JobCostAllocation(
                        payroll_record_id=rec.id,
                        worksite_id=ws_id,
                        worked_minutes=minutes,
                        allocated_amount=amount,
                        kind="DIRECT",
                        staff_type=emp.staff_grade_description,
                    )
                )
            # A supervisor, superintendent or engineer with no minutes of their own: their cost
            # goes to the worksites they answer for, after this loop (DEC-77).
            if basis == NONE and emp.role != "WORKER" and final_cost > 0:
                needs_supervision.append((emp, rec, final_cost, snapshot))

            # Totals
            t_scheduled_hours += scheduled_hours
            t_worked_hours += worked_hours
            t_ot1_hours += ot1_hours
            t_ot2_hours += ot2_hours
            t_ot1_amount += ot1_amount
            t_ot2_amount += ot2_amount
            t_gross += gross_pay
            t_net += net_pay
            t_prov += per_month_prov
            t_staff_cost += total_staff_cost
            t_final_cost += final_cost

        if needs_supervision:
            cost_allocations_to_create.extend(
                await _supervision_allocations(
                    session, needs_supervision, attended_by_emp, direct_cost_by_site
                )
            )

        session.add_all(records_to_create)
        session.add_all(cost_allocations_to_create)

        totals_dict = {
            "worker_count": len(employees),
            "scheduled_hours_total": str(t_scheduled_hours),
            "worked_hours_total": str(t_worked_hours),
            "ot1_hours_total": str(t_ot1_hours),
            "ot2_hours_total": str(t_ot2_hours),
            "ot1_amount_total": str(t_ot1_amount),
            "ot2_amount_total": str(t_ot2_amount),
            "gross_pay_total": str(t_gross),
            "net_pay_total": str(t_net),
            "provisions_total": str(t_prov),
            "total_staff_cost_total": str(t_staff_cost),
            "final_total_staff_cost_total": str(t_final_cost),
            "treat_leaves_as_paid": payload.treat_leaves_as_paid,
            "currency": currency,
            "not_tracked_count": not_tracked_count,
            # Left out of the cost totals above until a salary structure exists.
            "missing_salary_structure_count": missing_salary_count,
            # Prorated by calendar days (DEC-90).
            "joiners_count": joiners_count,
            "leavers_count": leavers_count,
        }
        run.totals_snapshot = totals_dict
        await session.flush()

        await AuditService.log_action(
            session=session,
            actor_user_id=user_id,
            action="PAYROLL_DRAFT_GENERATED",
            entity_type="payroll_runs",
            entity_id=str(run.id),
            diff={"run_no": run.run_no, "country": run.country, "totals": totals_dict},
            reason=f"Draft payroll run #{run.run_no} generated",
        )

        # The period's attendance, leave and schedule (about 30,000 objects for 580 employees) are
        # not needed by the reports below; letting them go keeps the garbage collector's pauses
        # short while the reports run (Batch 9 step 4).
        del attendance_pairs, leave_requests, scheduled_items
        del att_by_emp, leave_by_emp, sched_by_emp

        # Month-end draft reports, once per created or re-run draft (not on every read).
        await event_bus.publish(
            PayrollRunCreated(
                payroll_run_id=run.id,
                country=run.country,
                is_draft=True,
                actor_user_id=run.created_by_user_id,
            ),
            session=session,
        )

        return await PayrollService.get_payroll_run_detail(session, run.id)

    @staticmethod
    async def get_payroll_run_detail(
        session: AsyncSession,
        run_id: UUID,
        scoped_employee_ids: list[UUID] | None = None,
    ) -> PayrollRunDetailRead:
        run = await PayrollRepository.get_run_by_id(session, run_id)
        if not run:
            raise AppError(code="NOT_FOUND", message="Payroll run not found", status_code=404)

        records = await PayrollRepository.list_records_for_run(
            session, run_id, scoped_employee_ids=scoped_employee_ids
        )

        salary_rows = await salary_rows_for_records(session, records, run.period_end)
        record_reads: list[PayrollRecordRead] = []
        for r in records:
            emp = r.employee
            snap = r.snapshot or {}
            components = salary_components(snap, salary_rows.get(r.id))
            std_daily = r.standard_hours
            std_monthly = round_money(std_daily * Decimal("26"))
            missed_h = round_money(r.unpaid_leave_hours + r.shortfall_hours)
            role = emp.role if emp else "WORKER"

            record_reads.append(
                PayrollRecordRead(
                    id=r.id,
                    employee_id=r.employee_id,
                    tally_id=emp.tally_id if emp else None,
                    employee_tally_id=emp.tally_id if emp else None,
                    employee_name=emp.name if emp else None,
                    employee_role=role,
                    role=role,
                    not_tracked=record_not_tracked(snap, role, r.scheduled_hours),
                    missing_salary_structure=r.salary_id is None,
                    standard_hours=std_daily,
                    standard_monthly_hours=std_monthly,
                    scheduled_hours=r.scheduled_hours,
                    worked_hours=r.worked_hours,
                    actual_worked_hours=r.worked_hours,
                    paid_leave_hours=r.paid_leave_hours,
                    unpaid_leave_hours=r.unpaid_leave_hours,
                    shortfall_hours=r.shortfall_hours,
                    missed_hours=missed_h,
                    missed_hours_deduction=r.missed_hours_deduction,
                    ot1_hours=r.ot1_hours,
                    ot2_hours=r.ot2_hours,
                    salary_portion=r.salary_portion,
                    **{key: components[key] for key in SALARY_COMPONENTS},
                    ot1_rate=Decimal(str(snap.get("ot1_rate", 0))),
                    ot2_rate=Decimal(str(snap.get("ot2_rate", 0))),
                    ot1_amount=r.ot1_amount,
                    ot2_amount=r.ot2_amount,
                    gross_pay=r.gross_pay,
                    total_deductions=r.missed_hours_deduction,
                    net_pay=r.net_pay,
                    gratuity=r.gratuity,
                    gratuity_provision=r.gratuity,
                    leave_salary=r.leave_salary,
                    leave_salary_provision=r.leave_salary,
                    provisions=r.provisions,
                    company_provisions_total=r.provisions,
                    per_month_provision=r.per_month_provision,
                    total_staff_cost=r.total_staff_cost,
                    hr_oh_amount=r.hr_oh_amount,
                    hr_overhead_amount=r.hr_oh_amount,
                    final_total_staff_cost=r.final_total_staff_cost,
                    snapshot=r.snapshot,
                    created_at=r.created_at,
                )
            )

        return PayrollRunDetailRead(
            id=run.id,
            period_start=run.period_start,
            period_end=run.period_end,
            country=run.country,
            status=run.status,
            run_no=run.run_no,
            created_by=run.created_by,
            created_by_user_id=run.created_by_user_id,
            approved_by_user_id=run.approved_by_user_id,
            approved_at=run.approved_at,
            calculation_version=run.calculation_version,
            totals_snapshot=run.totals_snapshot,
            notes=run.notes,
            record_count=len(record_reads),
            created_at=run.created_at,
            updated_at=run.updated_at,
            records=record_reads,
        )

    @staticmethod
    async def list_runs(
        session: AsyncSession,
        country: str | None = None,
        status: str | None = None,
    ) -> list[PayrollRunRead]:
        runs = await PayrollRepository.list_runs(session, country=country, status=status)
        return [
            PayrollRunRead(
                id=r.id,
                period_start=r.period_start,
                period_end=r.period_end,
                country=r.country,
                status=r.status,
                run_no=r.run_no,
                created_by=r.created_by,
                created_by_user_id=r.created_by_user_id,
                approved_by_user_id=r.approved_by_user_id,
                approved_at=r.approved_at,
                calculation_version=r.calculation_version,
                totals_snapshot=r.totals_snapshot,
                notes=r.notes,
                record_count=len(r.records) if r.records else 0,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
            for r in runs
        ]

    @staticmethod
    async def get_run_issues(
        session: AsyncSession,
        run_id: UUID,
    ) -> PayrollRunIssuesResponse:
        """Find pending issues that need review before payroll approval."""
        run = await session.get(PayrollRun, run_id)
        if not run:
            raise AppError(code="NOT_FOUND", message="Payroll run not found", status_code=404)

        issues: list[PayrollIssueItem] = []
        unapproved_ot_count = 0
        pending_absence_count = 0
        pending_shortfall_count = 0
        missing_sal_count = 0
        missing_std_count = 0
        no_sched_count = 0
        joined_count = 0
        left_count = 0
        no_end_date_count = 0
        no_join_date_count = 0

        # 1. Unapproved overtime records (status == PENDING_REVIEW with OT minutes)
        att_pairs = await PayrollRepository.get_attendance_calculations_for_period(
            session, run.period_start, run.period_end, run.country
        )
        for rec, calc in att_pairs:
            has_ot = (calc.ot1_minutes and calc.ot1_minutes > 0) or (
                calc.ot2_minutes and calc.ot2_minutes > 0
            )
            # What the day would deduct once approved: its shortfall in regular hours (PAY-1).
            regular_shortfall = _regular_shortfall(calc)
            # An absent day that would deduct nothing (a holiday or weekly off calculated before
            # DEC-89 made them paid days off) is not listed.
            if (
                calc.business_status == "ABSENT"
                and rec.review_status == "PENDING_REVIEW"
                and regular_shortfall > 0
            ):
                pending_absence_count += 1
                emp = await session.get(Employee, rec.employee_id)
                issues.append(
                    PayrollIssueItem(
                        issue_type="PENDING_ABSENCE",
                        employee_id=rec.employee_id,
                        tally_id=emp.tally_id if emp else "",
                        employee_name=emp.name if emp else "",
                        work_date=rec.work_date,
                        details=(
                            f"Absent day pending review: {regular_shortfall}m missed. "
                            "Deducted only once approved."
                        ),
                    )
                )
            # A short day in review (DEC-85): its shortfall beyond the grace is not deducted
            # until the day is approved. Absent days are listed above. A shortfall only in
            # overtime hours is never deducted (PAY-1), so it is not listed.
            if (
                calc.business_status not in ("ABSENT", "ON_LEAVE")
                and rec.review_status == "PENDING_REVIEW"
                and regular_shortfall > (calc.grace_minutes or 0)
            ):
                pending_shortfall_count += 1
                emp = await session.get(Employee, rec.employee_id)
                issues.append(
                    PayrollIssueItem(
                        issue_type="PENDING_SHORTFALL",
                        employee_id=rec.employee_id,
                        tally_id=emp.tally_id if emp else "",
                        employee_name=emp.name if emp else "",
                        work_date=rec.work_date,
                        details=(
                            f"Short day pending review: {regular_shortfall}m short "
                            f"({calc.grace_minutes or 0}m grace). Deducted only once approved."
                        ),
                    )
                )
            if has_ot and rec.review_status == "PENDING_REVIEW":
                unapproved_ot_count += 1
                emp = await session.get(Employee, rec.employee_id)
                issues.append(
                    PayrollIssueItem(
                        issue_type="UNAPPROVED_OVERTIME",
                        employee_id=rec.employee_id,
                        tally_id=emp.tally_id if emp else "",
                        employee_name=emp.name if emp else "",
                        work_date=rec.work_date,
                        details=f"Overtime pending review: {calc.ot1_minutes or 0}m OT1, {calc.ot2_minutes or 0}m OT2",
                    )
                )

        # 2. Employees employed during the period missing salary structure
        employees = await PayrollRepository.get_employees_for_month(
            session, run.country, run.period_start, run.period_end
        )
        sal_by_emp = await PayrollRepository.get_latest_salaries_for_employees(
            session, [e.id for e in employees], run.period_end
        )
        for emp in employees:
            if emp.join_date is None:
                # Owner, 22 Dec 2026: the join date is never guessed. Paid for the whole month
                # as before; listed so it is set before approval.
                no_join_date_count += 1
                issues.append(
                    PayrollIssueItem(
                        issue_type="NO_JOIN_DATE",
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        employee_name=emp.name,
                        details=(
                            "No join date: set it, then re-run (Employees › the worker › "
                            "Profile). Until then this draft pays the whole month."
                        ),
                    )
                )
            sal = sal_by_emp.get(emp.id)
            if not sal:
                missing_sal_count += 1
                issues.append(
                    PayrollIssueItem(
                        issue_type="MISSING_SALARY_STRUCTURE",
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        employee_name=emp.name,
                        details=(
                            "No effective salary structure: left out of the employer cost "
                            "total until a salary exists and the draft is recalculated."
                        ),
                    )
                )
            elif sal.standard_hours is None or sal.standard_hours <= Decimal("0.0"):
                missing_std_count += 1
                issues.append(
                    PayrollIssueItem(
                        issue_type="MISSING_STANDARD_HOURS",
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        employee_name=emp.name,
                        details="Standard hours missing or zero on salary structure.",
                    )
                )

        # 2b. Inactive workers with no last working day (DEC-90, owner 16 Dec 2026): not in the
        # draft, since when they left is unknown; listed so they aren't dropped silently.
        for emp in await PayrollRepository.get_inactive_without_end_date(
            session, run.country, run.period_start, run.period_end
        ):
            no_end_date_count += 1
            issues.append(
                PayrollIssueItem(
                    issue_type="INACTIVE_NO_LAST_WORKING_DAY",
                    employee_id=emp.id,
                    tally_id=emp.tally_id,
                    employee_name=emp.name,
                    details=(
                        "Inactive with no last working day: set it, then re-run. Not in this "
                        "draft until then (Employees › the worker › Last working day)."
                    ),
                )
            )

        # 3. Job cost allocation basis (owner, 25 Nov 2026): attended hours, else the plan.
        cost_by_schedule = 0
        cost_not_allocated = 0
        cost_by_pool = 0
        basis_rows = (
            await session.execute(
                select(
                    PayrollRecord.snapshot,
                    PayrollRecord.final_total_staff_cost,
                    PayrollRecord.scheduled_hours,
                    Employee,
                )
                .join(Employee, PayrollRecord.employee_id == Employee.id)
                .where(PayrollRecord.payroll_run_id == run.id)
                .order_by(Employee.tally_id)
            )
        ).all()
        # 4. Workers with no scheduled work this month (owner, 7 Dec 2026), so a month with no
        # plan is noticed before approval.
        for _snap, _cost, sched_hours, emp in basis_rows:
            if emp.role == "WORKER" and not sched_hours:
                no_sched_count += 1
                issues.append(
                    PayrollIssueItem(
                        issue_type="NO_SCHEDULED_WORK",
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        employee_name=emp.name,
                        details=(
                            "No scheduled work this month: paid the monthly salary, as no planned "
                            "hours could be missed. Check the plan before approving."
                        ),
                    )
                )
        # 5. Joiners and leavers (DEC-90, owner answer O11): an information line each, with
        # the days their fixed pay and provisions were prorated by.
        for snap, _cost, _sched, emp in basis_rows:
            line = _joiner_leaver_line(snap)
            if line is None:
                continue
            issue_type, details = line
            if issue_type == "JOINED_IN_MONTH":
                joined_count += 1
            else:
                left_count += 1
            issues.append(
                PayrollIssueItem(
                    issue_type=issue_type,
                    employee_id=emp.id,
                    tally_id=emp.tally_id,
                    employee_name=emp.name,
                    details=details,
                )
            )
        for snap, final_cost, _sched, emp in basis_rows:
            basis = (snap or {}).get("cost_allocation_basis")
            if basis == "SCHEDULED":
                cost_by_schedule += 1
                issues.append(
                    PayrollIssueItem(
                        issue_type="COST_BY_SCHEDULE",
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        employee_name=emp.name,
                        details=(
                            "No approved attended hours this month: job cost allocated by "
                            "scheduled hours. Approve the attendance and recalculate the draft."
                        ),
                    )
                )
            elif basis == SUPERVISION_POOL:
                cost_by_pool += 1
                issues.append(
                    PayrollIssueItem(
                        issue_type="COST_BY_POOL",
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        employee_name=emp.name,
                        details=(
                            "No worksites assigned (directly or through their supervisors): cost "
                            "spread over all worksites by their share of worker cost (DEC-77)."
                        ),
                    )
                )
            elif basis == "NONE" and final_cost and final_cost > 0:
                cost_not_allocated += 1
                issues.append(
                    PayrollIssueItem(
                        issue_type="COST_NOT_ALLOCATED",
                        employee_id=emp.id,
                        tally_id=emp.tally_id,
                        employee_name=emp.name,
                        details=(
                            "No attended or scheduled hours on any worksite: this worker's cost "
                            "is not allocated to a job."
                        ),
                    )
                )

        return PayrollRunIssuesResponse(
            run_id=run.id,
            total_issues=len(issues),
            cost_by_schedule_count=cost_by_schedule,
            cost_not_allocated_count=cost_not_allocated,
            cost_by_pool_count=cost_by_pool,
            unapproved_overtime_count=unapproved_ot_count,
            pending_absence_count=pending_absence_count,
            pending_shortfall_count=pending_shortfall_count,
            missing_salary_structure_count=missing_sal_count,
            missing_standard_hours_count=missing_std_count,
            no_scheduled_work_count=no_sched_count,
            joined_in_month_count=joined_count,
            left_in_month_count=left_count,
            inactive_no_last_working_day_count=no_end_date_count,
            no_join_date_count=no_join_date_count,
            issues=issues,
        )

    @staticmethod
    async def check_draft_is_current(session: AsyncSession, run: PayrollRun) -> None:
        """Refuse to approve a draft the month's pay inputs have moved past (PAY-3).

        Approval locks the month, so a change made after the draft was run would otherwise be
        lost for good: attendance (overtime approved, an absence decided, a recalculation,
        manual time), approved leave, salary rows in force by the month's end (or removed by an
        import rollback), country moves or corrections touching the month (owner, 15 Dec), and
        the days employed of a joiner or leaver (DEC-90). 409 ``PAYROLL_DRAFT_STALE`` names what
        changed; the fix is to re-run the draft (a re-run is a new run, so its ``created_at`` is
        the new baseline).
        """
        since = run.created_at
        days = await PayrollRepository.attendance_changed_since(
            session, run.period_start, run.period_end, run.country, since
        )
        leave = await PayrollRepository.leave_changed_since(
            session, run.period_start, run.period_end, run.country, since
        )
        other = await PayrollRepository.salary_and_country_changed_since(
            session, run.period_start, run.period_end, run.country, since
        )
        employment = await _employment_changed(session, run)
        if not days and not leave and not any(other.values()) and not employment:
            return
        parts: list[str] = []
        if days:
            examples = ", ".join(f"{tally} on {d.isoformat()}" for tally, d, _ in days[:3])
            more = f" and {len(days) - 3} more" if len(days) > 3 else ""
            parts.append(
                f"{len(days)} attendance day{'s' if len(days) != 1 else ''} ({examples}{more})"
            )
        if leave:
            parts.append(f"{leave} approved leave request{'s' if leave != 1 else ''}")
        for key, one, many in (
            ("salaries", "salary record", "salary records"),
            ("salary_rollbacks", "salary import rollback", "salary import rollbacks"),
            ("country_moves", "country move", "country moves"),
            ("country_corrections", "country correction", "country corrections"),
        ):
            if other[key]:
                parts.append(f"{other[key]} {one if other[key] == 1 else many}")
        if employment:
            examples = ", ".join(employment[:3])
            more = f" and {len(employment) - 3} more" if len(employment) > 3 else ""
            n = len(employment)
            parts.append(
                f"the days employed of {n} worker{'s' if n != 1 else ''} ({examples}{more}: "
                "joined, left or reactivated)"
            )
        raise AppError(
            code="PAYROLL_DRAFT_STALE",
            message=(
                f"Run #{run.run_no} is out of date: {_join_parts(parts)} changed after it was "
                f"run on {since.astimezone(UTC):%d %b %Y %H:%M} UTC. Re-run the draft, check it, "
                "then approve."
            ),
            status_code=409,
            extra={
                "payroll_run_id": str(run.id),
                "run_created_at": since.isoformat(),
                "changed_attendance_days": len(days),
                "changed_leave_requests": leave,
                "changed_salaries": other["salaries"],
                "salary_import_rollbacks": other["salary_rollbacks"],
                "country_moves": other["country_moves"],
                "country_corrections": other["country_corrections"],
                # Joiners and leavers whose days employed changed (DEC-90).
                "changed_employment": len(employment),
                "changed_employment_examples": employment[:10],
                "last_change_at": max([c for _, _, c in days], default=since).isoformat(),
                "examples": [
                    {"tally_id": tally, "work_date": d.isoformat()} for tally, d, _ in days[:10]
                ],
                "period_start": run.period_start.isoformat(),
                "period_end": run.period_end.isoformat(),
                "country": run.country,
            },
        )

    @staticmethod
    async def approve_run(
        session: AsyncSession,
        run_id: UUID,
        user_id: UUID,
        reason: str | None = None,
    ) -> PayrollRunRead:
        """Approve a DRAFT payroll run: freeze it, snapshot records, and lock month attendance."""
        run = await session.get(PayrollRun, run_id)
        if not run:
            raise AppError(code="NOT_FOUND", message="Payroll run not found", status_code=404)

        if run.status == RUN_APPROVED:
            raise AppError(
                code="ALREADY_APPROVED", message="Payroll run is already APPROVED", status_code=400
            )
        if run.status == RUN_CANCELLED:
            raise AppError(
                code="PAYROLL_RUN_CANCELLED",
                message="This draft was cancelled: generate a new draft for the month.",
                status_code=409,
            )
        # DEC-79: only a whole calendar month, and never over another approved run.
        if not is_calendar_month(run.period_start, run.period_end):
            raise AppError(
                code="PAYROLL_PERIOD_NOT_MONTH",
                message=(
                    f"This draft covers {run.period_start} to {run.period_end}, not one calendar "
                    "month: cancel it and generate the month instead."
                ),
                status_code=422,
            )
        for other in await PayrollRepository.overlapping_runs(
            session, run.period_start, run.period_end, run.country
        ):
            if other.id != run.id and other.status == RUN_APPROVED:
                raise AppError(
                    code="PAYROLL_PERIOD_OVERLAP",
                    message=(
                        f"Payroll run #{other.run_no} for {other.period_start} to "
                        f"{other.period_end} ({run.country}) is already approved and overlaps "
                        "this one."
                    ),
                    status_code=409,
                    extra={"payroll_run_id": str(other.id)},
                )

        await PayrollService.check_draft_is_current(session, run)

        now = datetime.now(UTC)
        run.status = RUN_APPROVED
        run.approved_by_user_id = user_id
        run.approved_at = now
        run.updated_at = now

        # Lock all attendance records for that period and country
        locked_count = await PayrollRepository.lock_attendance_records(
            session, run.period_start, run.period_end, run.country
        )

        await AuditService.log_action(
            session=session,
            actor_user_id=user_id,
            action="PAYROLL_APPROVED",
            entity_type="payroll_runs",
            entity_id=str(run.id),
            diff={
                "status": "APPROVED",
                "locked_attendance_records_count": locked_count,
                "approved_at": str(now),
            },
            reason=reason
            or f"Approved payroll run #{run.run_no} for period {run.period_start} to {run.period_end}",
        )

        await session.commit()

        await event_bus.publish_post_commit(
            PayrollRunApproved(
                payroll_run_id=run.id,
                country=run.country,
                actor_user_id=user_id,
            )
        )

        return PayrollRunRead(
            id=run.id,
            period_start=run.period_start,
            period_end=run.period_end,
            country=run.country,
            status=run.status,
            run_no=run.run_no,
            created_by=run.created_by,
            created_by_user_id=run.created_by_user_id,
            approved_by_user_id=run.approved_by_user_id,
            approved_at=run.approved_at,
            calculation_version=run.calculation_version,
            totals_snapshot=run.totals_snapshot,
            notes=run.notes,
            created_at=run.created_at,
            updated_at=run.updated_at,
        )

    @staticmethod
    async def get_worker_approved_slips(
        session: AsyncSession,
        employee_id: UUID,
        period: str | None = None,
    ) -> list[WorkerMobilePayrollSlip]:
        """Fetch worker's own approved monthly payroll slips (employer provisions stripped)."""
        records = await PayrollRepository.get_worker_approved_records(
            session, employee_id, period=period
        )
        slips: list[WorkerMobilePayrollSlip] = []

        for r in records:
            month_str = r.payroll_run.period_start.strftime("%B %Y")
            period_code = r.payroll_run.period_start.strftime("%Y-%m")
            # The run's country: a slip keeps its currency after a move (DEC-86).
            currency = currency_for(r.payroll_run.country)
            slips.append(
                WorkerMobilePayrollSlip(
                    payroll_record_id=r.id,
                    payroll_run_id=r.payroll_run_id,
                    month_label=month_str,
                    period=period_code,
                    period_start=r.payroll_run.period_start,
                    period_end=r.payroll_run.period_end,
                    status=r.payroll_run.status,
                    employee_tally_id=r.employee.tally_id if r.employee else None,
                    employee_name=r.employee.name if r.employee else None,
                    currency=currency,
                    standard_hours=r.standard_hours,
                    worked_hours=r.worked_hours,
                    paid_leave_hours=r.paid_leave_hours,
                    unpaid_leave_hours=r.unpaid_leave_hours,
                    salary_portion=r.salary_portion,
                    missed_hours_deduction=r.missed_hours_deduction,
                    ot1_hours=r.ot1_hours,
                    ot1_amount=r.ot1_amount,
                    ot2_hours=r.ot2_hours,
                    ot2_amount=r.ot2_amount,
                    gross_pay=r.gross_pay,
                    net_pay=r.net_pay,
                    approved_at=r.payroll_run.approved_at,
                )
            )
        return slips

    # --- Salary Revisions & Job Budget ---

    @staticmethod
    async def create_revision(
        session: AsyncSession,
        payload: SalaryRevisionCreate,
        user_id: UUID | None = None,
    ) -> SalaryRevisionDetailRead:
        existing = await PayrollRepository.get_revision_by_code(session, payload.code)
        if existing:
            raise AppError(
                code="REVISION_CODE_EXISTS",
                message=f"Salary revision with code '{payload.code}' already exists.",
                status_code=409,
            )

        rev = SalaryRevision(
            code=payload.code,
            name=payload.name,
            country=payload.country,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            status="ACTIVE",
            notes=payload.notes,
            suffix_label=(payload.suffix_label or "").strip() or str(payload.effective_from.year),
        )

        seen_grades: set[str] = set()
        for line_in in payload.lines:
            gc = _base_grade_or_422(line_in.grade_code)
            if gc in seen_grades:
                raise AppError(
                    code="DUPLICATE_GRADE_LINE",
                    message=f"Grade '{gc}' appears more than once in revision '{payload.code}'.",
                    status_code=422,
                )
            seen_grades.add(gc)
            rev.lines.append(
                SalaryRevisionLine(
                    grade_code=gc,
                    grade_group_title=line_in.grade_group_title,
                    basic_salary=line_in.basic_salary,
                    special_allowance=line_in.special_allowance,
                    fixed_ot_amount=line_in.fixed_ot_amount,
                    bonus=line_in.bonus,
                    visa_provision=line_in.visa_provision,
                    air_ticket_provision=line_in.air_ticket_provision,
                    uniform_provision=line_in.uniform_provision,
                    medical_provision=line_in.medical_provision,
                    accommodation_provision=line_in.accommodation_provision,
                    transportation_provision=line_in.transportation_provision,
                    telephone_allowance=line_in.telephone_allowance,
                    housing_transport_allowance=line_in.housing_transport_allowance,
                )
            )

        await PayrollRepository.create_revision(session, rev)
        await session.flush()

        await AuditService.log_action(
            session=session,
            actor_user_id=user_id,
            action="SALARY_REVISION_CREATED",
            entity_type="salary_revisions",
            entity_id=str(rev.id),
            diff={"code": rev.code, "lines_count": len(rev.lines)},
            reason="Salary revision created",
        )
        await PayrollService.refresh_grade_list(session, actor_user_id=user_id)

        return await PayrollService.get_revision_detail(session, rev.code)

    @staticmethod
    async def get_revision_detail(
        session: AsyncSession,
        code: str,
    ) -> SalaryRevisionDetailRead:
        rev = await PayrollRepository.get_revision_by_code(session, code)
        if not rev:
            raise AppError(
                code="NOT_FOUND",
                message=f"Salary revision '{code}' not found",
                status_code=404,
            )

        # Planned hourly cost uses the same rule as the job budget (DEC-59): the line's own
        # salary portion and provisions, gratuity, leave salary and HR overhead from settings.
        as_of = site_today(rev.country)
        hr_oh = await _required_decimal_setting(session, "hr_overhead_rate", rev.country, as_of)
        divisor = await _required_decimal_setting(
            session, "standard_ot_divisor_hours", rev.country, as_of
        )
        grat_days = await _required_decimal_setting(
            session, "gratuity_days_per_year", rev.country, as_of
        )
        leave_div = await _required_decimal_setting(
            session, "leave_salary_divisor", rev.country, as_of
        )
        lines_read: list[SalaryRevisionLineRead] = []
        for line in rev.lines:
            g_line = GradeLine(
                basic_salary=line.basic_salary,
                special_allowance=line.special_allowance,
                fixed_ot_amount=line.fixed_ot_amount,
                bonus=line.bonus,
                telephone_allowance=line.telephone_allowance,
                housing_transport_allowance=line.housing_transport_allowance,
                visa_provision=line.visa_provision,
                air_ticket_provision=line.air_ticket_provision,
                uniform_provision=line.uniform_provision,
                medical_provision=line.medical_provision,
                accommodation_provision=line.accommodation_provision,
                transportation_provision=line.transportation_provision or Decimal("0.00"),
            )
            salary_portion = grade_monthly_cost(g_line, hr_oh, grat_days, leave_div).salary_portion
            provisions_sum = g_line.provisions_total
            hourly_cost = grade_hourly_rate(g_line, hr_oh, divisor, grat_days, leave_div)

            lines_read.append(
                SalaryRevisionLineRead(
                    id=line.id,
                    grade_code=line.grade_code,
                    grade_group_title=line.grade_group_title,
                    basic_salary=line.basic_salary,
                    special_allowance=line.special_allowance,
                    fixed_ot_amount=line.fixed_ot_amount,
                    bonus=line.bonus,
                    visa_provision=line.visa_provision,
                    air_ticket_provision=line.air_ticket_provision,
                    uniform_provision=line.uniform_provision,
                    medical_provision=line.medical_provision,
                    accommodation_provision=line.accommodation_provision,
                    transportation_provision=line.transportation_provision,
                    telephone_allowance=line.telephone_allowance,
                    housing_transport_allowance=line.housing_transport_allowance,
                    total_provisions=provisions_sum,
                    total_salary_portion=salary_portion,
                    planned_hourly_cost=hourly_cost,
                    display_grade_code=display_grade_code(line.grade_code, rev.suffix_label),
                )
            )

        return SalaryRevisionDetailRead(
            id=rev.id,
            code=rev.code,
            name=rev.name,
            country=rev.country,
            effective_from=rev.effective_from,
            effective_to=rev.effective_to,
            status=rev.status,
            notes=rev.notes,
            suffix_label=rev.suffix_label,
            line_count=len(lines_read),
            created_at=rev.created_at,
            updated_at=rev.updated_at,
            lines=lines_read,
        )

    @staticmethod
    async def refresh_grade_list(
        session: AsyncSession,
        actor_user_id: UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, list[str]]:
        """Make the grade list (DEC-60) the base codes with a line in an ACTIVE revision.

        Call after every change to salary revisions or their lines. Owner decision 23 Nov 2026:
        a grade code exists only by being in a salary revision.
        """
        await session.flush()
        codes = await PayrollRepository.active_revision_grade_codes(session)
        return await LookupService.sync_grades(
            session,
            {c for c in codes if is_base_grade_code(c)},
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )

    @staticmethod
    async def list_grade_codes(session: AsyncSession) -> list[str]:
        """Base grade codes in use (DEC-58), naturally sorted, for dropdowns. Codes only, no money."""
        codes = await PayrollRepository.list_distinct_grade_codes(session)
        return sorted((c for c in codes if is_base_grade_code(c)), key=grade_sort_key)

    @staticmethod
    async def list_revisions(
        session: AsyncSession,
        country: str | None = None,
    ) -> list[SalaryRevisionRead]:
        revs = await PayrollRepository.list_revisions(session, country=country)
        return [
            SalaryRevisionRead(
                id=r.id,
                code=r.code,
                name=r.name,
                country=r.country,
                effective_from=r.effective_from,
                effective_to=r.effective_to,
                status=r.status,
                notes=r.notes,
                suffix_label=r.suffix_label,
                line_count=len(r.lines) if r.lines else 0,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
            for r in revs
        ]

    @staticmethod
    async def diff_salary_revision_import(
        session: AsyncSession,
        target_revision_code: str,
        base_revision_code: str | None,
        incoming_lines: list[SalaryRevisionLineCreate],
    ) -> SalaryRevisionImportDiffResponse:
        """Produce a side-by-side diff comparing incoming revision lines against a base revision."""
        base_rev = None
        if base_revision_code:
            base_rev = await PayrollRepository.get_revision_by_code(session, base_revision_code)
        if not base_rev:
            # Fall back to latest active revision
            revs = await PayrollRepository.list_revisions(session)
            if revs:
                base_rev = revs[0]

        base_map: dict[str, SalaryRevisionLine] = {}
        if base_rev:
            for rev_line in base_rev.lines:
                base_map[rev_line.grade_code] = rev_line

        diffs: list[SalaryRevisionLineDiff] = []
        new_count = 0
        updated_count = 0
        unchanged_count = 0

        fields_to_compare = [
            ("basic_salary", "Basic Salary"),
            ("special_allowance", "Special Allowance"),
            ("fixed_ot_amount", "Fixed OT Amount"),
            ("bonus", "Bonus"),
            ("visa_provision", "Visa Provision"),
            ("air_ticket_provision", "Air Ticket Provision"),
            ("uniform_provision", "Uniform Provision"),
            ("medical_provision", "Medical Provision"),
            ("accommodation_provision", "Accommodation Provision"),
            ("transportation_provision", "Transportation Provision"),
            ("telephone_allowance", "Telephone Allowance"),
            ("housing_transport_allowance", "Housing/Transport Allowance"),
        ]

        for inc in incoming_lines:
            inc_code = _base_grade_or_422(inc.grade_code)
            inc.grade_code = inc_code
            base_line = base_map.get(inc_code)
            if not base_line:
                new_count += 1
                for f, label in fields_to_compare:
                    diffs.append(
                        SalaryRevisionLineDiff(
                            grade_code=inc.grade_code,
                            field_name=label,
                            old_value=None,
                            new_value=getattr(inc, f),
                            is_changed=True,
                        )
                    )
            else:
                line_changed = False
                for f, label in fields_to_compare:
                    old_v = getattr(base_line, f)
                    new_v = getattr(inc, f)
                    is_c = old_v != new_v
                    if is_c:
                        line_changed = True
                    diffs.append(
                        SalaryRevisionLineDiff(
                            grade_code=inc.grade_code,
                            field_name=label,
                            old_value=old_v,
                            new_value=new_v,
                            is_changed=is_c,
                        )
                    )
                if line_changed:
                    updated_count += 1
                else:
                    unchanged_count += 1

        return SalaryRevisionImportDiffResponse(
            target_revision_code=target_revision_code,
            base_revision_code=base_rev.code if base_rev else None,
            new_grades_count=new_count,
            updated_grades_count=updated_count,
            unchanged_grades_count=unchanged_count,
            diffs=diffs,
            preview_lines=incoming_lines,
        )

    @staticmethod
    async def export_salary_revision_template(
        session: AsyncSession,
        revision_code: str | None = None,
    ) -> bytes:
        """Export salary revision as a professionally formatted Excel (.xlsx) workbook.

        If revision_code is specified, pre-populates existing grade lines so user can edit.
        """
        rev = None
        if revision_code and revision_code.upper() != "ALL":
            rev = await PayrollRepository.get_revision_by_code(session, revision_code)
        if not rev:
            revs = await PayrollRepository.list_revisions(session)
            if revs:
                rev = revs[0]

        wb = openpyxl.Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "Salary Revision Template"

        headers = [
            ("grade_code", "Grade Code"),
            ("grade_group_title", "Grade Group Title"),
            ("basic_salary", "Basic Salary"),
            ("special_allowance", "Special Allowance"),
            ("fixed_ot_amount", "Fixed OT Amount"),
            ("bonus", "Bonus"),
            ("visa_provision", "Visa Provision"),
            ("air_ticket_provision", "Air Ticket Provision"),
            ("uniform_provision", "Uniform Provision"),
            ("medical_provision", "Medical Provision"),
            ("accommodation_provision", "Accommodation Provision"),
            ("transportation_provision", "Transportation Provision"),
            ("telephone_allowance", "Telephone Allowance"),
            ("housing_transport_allowance", "Housing/Transport Allowance"),
        ]

        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        center_align = Alignment(horizontal="center", vertical="center")
        left_align = Alignment(horizontal="left", vertical="center")
        right_align = Alignment(horizontal="right", vertical="center")

        thin_border = Border(
            left=Side(style="thin", color="E2E8F0"),
            right=Side(style="thin", color="E2E8F0"),
            top=Side(style="thin", color="E2E8F0"),
            bottom=Side(style="thin", color="E2E8F0"),
        )

        for col_idx, (_, header_title) in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col_idx, value=header_title)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = center_align

        lines = rev.lines if rev else []
        row_idx = 2

        if lines:
            for line in lines:
                export_grade = line.grade_code  # base code (DEC-58)
                row_data = [
                    export_grade,
                    line.grade_group_title or "",
                    float(line.basic_salary),
                    float(line.special_allowance),
                    float(line.fixed_ot_amount),
                    float(line.bonus),
                    float(line.visa_provision),
                    float(line.air_ticket_provision),
                    float(line.uniform_provision),
                    float(line.medical_provision),
                    float(line.accommodation_provision),
                    float(line.transportation_provision or 0.0),
                    float(line.telephone_allowance or 0.0),
                    float(line.housing_transport_allowance or 0.0),
                ]
                for col_idx, val in enumerate(row_data, start=1):
                    cell = ws.cell(row=row_idx, column=col_idx, value=val)
                    cell.border = thin_border
                    if col_idx in (1, 2):
                        cell.alignment = left_align
                    else:
                        cell.alignment = right_align
                        cell.number_format = "#,##0.00"
                row_idx += 1
        else:
            sample_data = [
                (
                    "GE",
                    "General Employees / Helpers",
                    1200.0,
                    150.0,
                    100.0,
                    0.0,
                    100.0,
                    75.0,
                    25.0,
                    50.0,
                    300.0,
                    0.0,
                ),
                (
                    "S1",
                    "Skilled Technicians Level 1",
                    1800.0,
                    250.0,
                    150.0,
                    50.0,
                    100.0,
                    75.0,
                    25.0,
                    50.0,
                    350.0,
                    0.0,
                ),
                (
                    "SUP",
                    "Site Supervisors",
                    2800.0,
                    400.0,
                    200.0,
                    100.0,
                    120.0,
                    100.0,
                    30.0,
                    75.0,
                    500.0,
                    0.0,
                ),
            ]
            for s in sample_data:
                for col_idx, val in enumerate(s, start=1):
                    cell = ws.cell(row=row_idx, column=col_idx, value=val)
                    cell.border = thin_border
                    if col_idx in (1, 2):
                        cell.alignment = left_align
                    else:
                        cell.alignment = right_align
                        cell.number_format = "#,##0.00"
                row_idx += 1

        for col in ws.columns:
            max_len = max(len(str(cell.value or "")) for cell in col)
            col_letter = get_column_letter(int(col[0].column or 1))
            ws.column_dimensions[col_letter].width = max(max_len + 4, 15)

        stream = io.BytesIO()
        wb.save(stream)
        stream.seek(0)
        return stream.getvalue()

    @staticmethod
    def parse_salary_revision_file(
        file_content: bytes,
        filename: str,
    ) -> list[SalaryRevisionLineCreate]:
        """Parse an Excel (.xlsx/.xls) or CSV file into SalaryRevisionLineCreate objects."""
        lower_name = filename.lower()
        rows_data: list[dict[str, str | Decimal]] = []

        if lower_name.endswith((".xlsx", ".xls")):
            # Rows are read once: read-only mode streams the sheet (audit M5).
            wb = openpyxl.load_workbook(io.BytesIO(file_content), read_only=True, data_only=True)

            # Smart sheet detection: look for known revision line sheet names first
            ws = None
            preferred_line_sheets = [
                "Salary_Revision_Lines",
                "salary_revision_lines",
                "Revision_Lines",
                "revision_lines",
                "Salary Revision Template",
            ]
            for s_name in preferred_line_sheets:
                if s_name in wb.sheetnames:
                    ws = wb[s_name]
                    break

            # If not found by name, scan sheets for one with grade and basic/salary headers
            if ws is None:
                for s_name in wb.sheetnames:
                    candidate = wb[s_name]
                    for r in list(candidate.iter_rows(max_row=10, values_only=True)):
                        str_cells = [str(c).strip().lower() for c in r if c is not None]
                        if (
                            len(str_cells) >= 3
                            and any("grade" in c for c in str_cells)
                            and any("basic" in c or "salary" in c for c in str_cells)
                        ):
                            ws = candidate
                            break
                    if ws is not None:
                        break

            if ws is None:
                ws = wb.active

            assert ws is not None
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                raise AppError(code="INVALID_FILE", message="The uploaded spreadsheet is empty.")

            # Find real header row (must have >= 3 non-empty cells and match grade + basic)
            header_row_idx = 0
            headers: list[str] = []
            for idx, r in enumerate(rows):
                str_cells = [
                    str(c).strip().lower().replace(" ", "_").replace("-", "_")
                    for c in r
                    if c is not None
                ]
                if (
                    len(str_cells) >= 3
                    and any("grade" in c for c in str_cells)
                    and any("basic" in c or "salary" in c for c in str_cells)
                ):
                    header_row_idx = idx
                    headers = [
                        str(c).strip().lower().replace(" ", "_").replace("-", "_")
                        if c is not None
                        else ""
                        for c in r
                    ]
                    break

            if not headers:
                headers = [
                    str(c).strip().lower().replace(" ", "_").replace("-", "_")
                    if c is not None
                    else ""
                    for c in rows[0]
                ]
                header_row_idx = 0

            for r in rows[header_row_idx + 1 :]:
                if not r or all(c is None or str(c).strip() == "" for c in r):
                    continue
                row_dict: dict[str, str | Decimal] = {}
                for col_name, val in zip(headers, r, strict=False):
                    if col_name and val is not None:
                        row_dict[col_name] = str(val).strip()
                if row_dict:
                    rows_data.append(row_dict)
        else:
            try:
                decoded = file_content.decode("utf-8-sig")
            except UnicodeDecodeError:
                decoded = file_content.decode("latin-1")

            reader = csv.DictReader(io.StringIO(decoded))
            for r in reader:
                cleaned: dict[str, str | Decimal] = {
                    k.strip().lower().replace(" ", "_").replace("-", "_"): v.strip()
                    for k, v in r.items()
                    if k
                }
                if cleaned:
                    rows_data.append(cleaned)

        lines: list[SalaryRevisionLineCreate] = []

        def to_dec(val: object) -> Decimal:
            if val is None or str(val).strip() == "":
                return Decimal("0.00")
            s = str(val).replace(",", "").replace("$", "").replace("AED", "").strip()
            try:
                return round_money(Decimal(s))
            except Exception:
                return Decimal("0.00")

        def find_field(d: Mapping[str, object], *possible_keys: str) -> object:
            for k in possible_keys:
                if k in d:
                    return d[k]
                norm_k = k.lower().replace(" ", "_")
                for dk, dv in d.items():
                    if dk == norm_k or norm_k in dk:
                        return dv
            return None

        for d in rows_data:
            grade_code_val = find_field(d, "grade_code", "grade", "code")
            if not grade_code_val:
                continue
            grade_code = str(grade_code_val).strip()
            title = find_field(d, "grade_group_title", "title", "group_title", "description")

            lines.append(
                SalaryRevisionLineCreate(
                    grade_code=grade_code,
                    grade_group_title=str(title).strip() if title else None,
                    basic_salary=to_dec(find_field(d, "basic_salary", "basic")),
                    special_allowance=to_dec(find_field(d, "special_allowance", "special")),
                    fixed_ot_amount=to_dec(
                        find_field(d, "fixed_ot_amount", "fixed_ot", "ot_amount")
                    ),
                    bonus=to_dec(find_field(d, "bonus")),
                    visa_provision=to_dec(find_field(d, "visa_provision", "visa")),
                    air_ticket_provision=to_dec(
                        find_field(d, "air_ticket_provision", "air_ticket", "ticket")
                    ),
                    uniform_provision=to_dec(find_field(d, "uniform_provision", "uniform")),
                    medical_provision=to_dec(find_field(d, "medical_provision", "medical")),
                    accommodation_provision=to_dec(
                        find_field(d, "accommodation_provision", "accommodation")
                    ),
                    transportation_provision=to_dec(
                        find_field(d, "transportation_provision", "transportation")
                    ),
                    telephone_allowance=to_dec(find_field(d, "telephone_allowance", "telephone")),
                    housing_transport_allowance=to_dec(
                        find_field(d, "housing_transport_allowance", "housing_transport", "housing")
                    ),
                )
            )

        if not lines:
            raise AppError(
                code="INVALID_DATA",
                message="No valid grade lines found in file. Please ensure 'Grade Code' column is present.",
            )

        return lines

    @staticmethod
    async def preview_salary_revision_file(
        session: AsyncSession,
        file_content: bytes,
        filename: str,
        target_revision_code: str,
        base_revision_code: str | None = None,
    ) -> SalaryRevisionImportDiffResponse:
        """Parse uploaded Excel/CSV file and calculate side-by-side diff against base revision."""
        lines = PayrollService.parse_salary_revision_file(file_content, filename)
        return await PayrollService.diff_salary_revision_import(
            session=session,
            target_revision_code=target_revision_code,
            base_revision_code=base_revision_code,
            incoming_lines=lines,
        )

    @staticmethod
    async def missing_previous_month_drafts(
        session: AsyncSession,
    ) -> list[tuple[str, date, date]]:
        """(country, period start, period end) for each country with active staff whose
        previous month has no payroll run yet, judged by that country's site date.

        The draft is manual (owner, 2 Dec 2026, audit H6): the Admin dashboard shows a reminder
        from the 1st of each month until the previous month's draft exists.
        """
        # Last month's countries too: a country whose last worker moved away on the 1st still
        # needs last month's run (DEC-86). Site dates differ from UTC by a day at most.
        last_month = (get_system_clock().now().date().replace(day=1) - timedelta(days=1)).replace(
            day=1
        )
        active = (Employee.is_active.is_(True), Employee.role != "ADMIN")
        countries = set(
            (await session.execute(select(Employee.country).where(*active).distinct()))
            .scalars()
            .all()
        ) | set(
            (
                await session.execute(
                    select(employee_country_on(last_month)).where(*active).distinct()
                )
            )
            .scalars()
            .all()
        )
        missing: list[tuple[str, date, date]] = []
        for country in sorted(c for c in countries if c):
            first_of_month = site_today(country).replace(day=1)
            prev_end = first_of_month - timedelta(days=1)
            prev_start = prev_end.replace(day=1)
            if not await PayrollRepository.get_latest_run_for_period(
                session, prev_start, prev_end, country
            ):
                missing.append((country, prev_start, prev_end))
        return missing

    @staticmethod
    async def check_auto_draft_runs(
        session: AsyncSession,
        as_of_date: date | None = None,
    ) -> list[PayrollRunRead]:
        """Check for completed previous calendar months past delay days and auto-generate draft."""
        today = as_of_date or datetime.now(UTC).date()
        delay_days = await SettingsService.get_setting(
            session=session,
            key="payroll_auto_run_delay_days",
            as_of=today,
            default=5,
        )
        delay = int(delay_days or 5)

        # Previous month:
        if today.month == 1:
            prev_year = today.year - 1
            prev_month = 12
        else:
            prev_year = today.year
            prev_month = today.month - 1

        import calendar

        _, last_day = calendar.monthrange(prev_year, prev_month)
        prev_start = date(prev_year, prev_month, 1)
        prev_end = date(prev_year, prev_month, last_day)

        # Days elapsed since month end
        days_since_close = (today - prev_end).days
        generated_runs: list[PayrollRunRead] = []

        if days_since_close >= delay:
            for country in country_codes():
                existing = await PayrollRepository.get_latest_run_for_period(
                    session, prev_start, prev_end, country
                )
                if existing:
                    continue
                if await PayrollRepository.overlapping_runs(session, prev_start, prev_end, country):
                    # Another run covers part of the month (DEC-79): the Admin sorts it out.
                    continue
                # Generate automatic draft
                detail = await PayrollService.generate_draft_run(
                    session=session,
                    payload=PayrollRunCreate(
                        period_start=prev_start,
                        period_end=prev_end,
                        country=country,
                        notes=f"Auto-generated draft {delay} days after month-end",
                    ),
                    user_id=None,
                    actor_role="SYSTEM",
                )
                generated_runs.append(
                    PayrollRunRead(
                        id=detail.id,
                        period_start=detail.period_start,
                        period_end=detail.period_end,
                        country=detail.country,
                        status=detail.status,
                        run_no=detail.run_no,
                        created_by=detail.created_by,
                        created_by_user_id=detail.created_by_user_id,
                        approved_by_user_id=detail.approved_by_user_id,
                        approved_at=detail.approved_at,
                        calculation_version=detail.calculation_version,
                        totals_snapshot=detail.totals_snapshot,
                        notes=detail.notes,
                        record_count=detail.record_count,
                        created_at=detail.created_at,
                        updated_at=detail.updated_at,
                    )
                )
        return generated_runs
