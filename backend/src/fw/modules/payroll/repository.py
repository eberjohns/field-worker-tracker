"""Repository for Payroll, Salary Revisions, and Job Cost Allocations."""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Integer, and_, delete, extract, func, or_, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from fw.core.progress import fetch_rows_in_parts
from fw.modules.attendance.models import (
    AttendanceApproval,
    AttendanceCalculation,
    AttendanceManualTime,
    AttendanceRecord,
)
from fw.modules.audit import AuditLog
from fw.modules.jobs.models import JobItem, JobOccurrence, Worksite, WorksiteSupervisor
from fw.modules.org import COUNTRY_ATTRIBUTE, EmployeeAttributeHistory, employee_country_on
from fw.modules.org.models import Employee, EmployeeReportingLine
from fw.modules.payroll.models import (
    RUN_CANCELLED,
    EmployeeSalary,
    PayrollRecord,
    PayrollRun,
    SalaryRevision,
    SalaryRevisionLine,
)
from fw.modules.scheduling.models import LeaveRequest, ScheduledWork
from fw.modules.settings.models import PublicHoliday

# Ids per IN (...) list in the batched lookups (asyncpg allows 32,767 parameters).
_ID_CHUNK = 5000


class PayrollRepository:
    # --- Salary Revisions ---
    @staticmethod
    async def list_distinct_grade_codes(session: AsyncSession) -> set[str]:
        """Distinct grade codes on revision lines, active employees and active job items."""
        codes: set[str] = set()
        for stmt in (
            select(SalaryRevisionLine.grade_code).distinct(),
            select(Employee.grade_code).where(Employee.is_active.is_(True)).distinct(),
            select(JobItem.planned_grade_code).where(JobItem.is_active.is_(True)).distinct(),
        ):
            codes.update(v for v in (await session.execute(stmt)).scalars().all() if v)
        return codes

    @staticmethod
    async def active_revision_grade_codes(session: AsyncSession) -> list[str]:
        """Distinct grade codes of the lines of ACTIVE revisions (any country)."""
        stmt = (
            select(SalaryRevisionLine.grade_code)
            .join(SalaryRevision, SalaryRevision.id == SalaryRevisionLine.revision_id)
            .where(SalaryRevision.status == "ACTIVE")
            .distinct()
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def get_revision_by_code(
        session: AsyncSession,
        code: str,
    ) -> SalaryRevision | None:
        stmt = (
            select(SalaryRevision)
            .where(SalaryRevision.code == code)
            .options(selectinload(SalaryRevision.lines))
        )
        res = await session.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    async def get_revision_by_id(
        session: AsyncSession,
        revision_id: UUID,
    ) -> SalaryRevision | None:
        stmt = (
            select(SalaryRevision)
            .where(SalaryRevision.id == revision_id)
            .options(selectinload(SalaryRevision.lines))
        )
        res = await session.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    async def list_revisions(
        session: AsyncSession,
        country: str | None = None,
    ) -> list[SalaryRevision]:
        stmt = select(SalaryRevision).options(selectinload(SalaryRevision.lines))
        if country:
            stmt = stmt.where(SalaryRevision.country == country)
        stmt = stmt.order_by(SalaryRevision.effective_from.desc(), SalaryRevision.code.asc())
        res = await session.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def get_active_revision_for_worksite(
        session: AsyncSession,
        country: str,
        revision_code: str | None = None,
    ) -> SalaryRevision | None:
        """Find the active salary revision.

        Precedence:
        1. Explicit worksite revision_code
        2. Company setting 'default_salary_revision_code' for country
        3. Latest active revision for country
        """
        # 1. Worksite-specific revision code
        if revision_code:
            rev = await PayrollRepository.get_revision_by_code(session, revision_code)
            if rev and rev.status == "ACTIVE":
                return rev

        # 2. Company setting default_salary_revision_code
        from fw.modules.settings.service import SettingsService

        def_rev_code = await SettingsService.get_setting(
            session, "default_salary_revision_code", country=country
        )
        if def_rev_code and isinstance(def_rev_code, str):
            rev = await PayrollRepository.get_revision_by_code(session, def_rev_code.strip())
            if rev and rev.status == "ACTIVE":
                return rev

        # 3. Latest active revision for country
        stmt = (
            select(SalaryRevision)
            .where(SalaryRevision.country == country, SalaryRevision.status == "ACTIVE")
            .options(selectinload(SalaryRevision.lines))
            .order_by(SalaryRevision.effective_from.desc())
            .limit(1)
        )
        res = await session.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    async def create_revision(
        session: AsyncSession,
        revision: SalaryRevision,
    ) -> SalaryRevision:
        session.add(revision)
        await session.flush()
        return revision

    # --- Payroll Runs ---

    @staticmethod
    async def get_run_by_id(
        session: AsyncSession,
        run_id: UUID,
    ) -> PayrollRun | None:
        stmt = (
            select(PayrollRun)
            .where(PayrollRun.id == run_id)
            .options(
                selectinload(PayrollRun.records).selectinload(PayrollRecord.employee),
                selectinload(PayrollRun.records).selectinload(PayrollRecord.cost_allocations),
            )
        )
        res = await session.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    async def get_latest_run_for_period(
        session: AsyncSession,
        period_start: date,
        period_end: date,
        country: str,
    ) -> PayrollRun | None:
        """The latest run for exactly this period and country; cancelled runs don't count."""
        stmt = (
            select(PayrollRun)
            .where(
                PayrollRun.period_start == period_start,
                PayrollRun.period_end == period_end,
                PayrollRun.country == country,
                PayrollRun.status != RUN_CANCELLED,
            )
            .order_by(PayrollRun.run_no.desc(), PayrollRun.created_at.desc())
            .limit(1)
            .options(
                selectinload(PayrollRun.records).selectinload(PayrollRecord.employee),
            )
        )
        res = await session.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    async def overlapping_runs(
        session: AsyncSession, period_start: date, period_end: date, country: str
    ) -> list[PayrollRun]:
        """Runs of the country (not cancelled) sharing at least one day with the period,
        latest first (DEC-79)."""
        stmt = (
            select(PayrollRun)
            .where(
                PayrollRun.country == country,
                PayrollRun.status != RUN_CANCELLED,
                PayrollRun.period_start <= period_end,
                PayrollRun.period_end >= period_start,
            )
            .order_by(PayrollRun.period_start.desc(), PayrollRun.run_no.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def max_run_no(
        session: AsyncSession, period_start: date, period_end: date, country: str
    ) -> int:
        """The highest run number used for this period and country, cancelled runs included."""
        value = await session.scalar(
            select(func.max(PayrollRun.run_no)).where(
                PayrollRun.period_start == period_start,
                PayrollRun.period_end == period_end,
                PayrollRun.country == country,
            )
        )
        return int(value or 0)

    @staticmethod
    async def get_public_holidays(
        session: AsyncSession, period_start: date, period_end: date, country: str
    ) -> set[date]:
        """The country's public holiday dates in the period (leave days skip them, DEC-80)."""
        return set(
            (
                await session.execute(
                    select(PublicHoliday.holiday_date).where(
                        PublicHoliday.country == country,
                        PublicHoliday.holiday_date >= period_start,
                        PublicHoliday.holiday_date <= period_end,
                    )
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def list_runs(
        session: AsyncSession,
        country: str | None = None,
        status: str | None = None,
    ) -> list[PayrollRun]:
        stmt = (
            select(PayrollRun)
            .options(selectinload(PayrollRun.records))
            .order_by(PayrollRun.period_start.desc(), PayrollRun.run_no.desc())
        )
        if country:
            stmt = stmt.where(PayrollRun.country == country)
        if status:
            stmt = stmt.where(PayrollRun.status == status)
        res = await session.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def create_run(
        session: AsyncSession,
        run: PayrollRun,
    ) -> PayrollRun:
        session.add(run)
        await session.flush()
        return run

    @staticmethod
    async def delete_draft_run(
        session: AsyncSession,
        run_id: UUID,
    ) -> None:
        """Delete earlier draft run records before re-run."""
        await session.execute(delete(PayrollRun).where(PayrollRun.id == run_id))
        await session.flush()

    # --- Payroll Records & Queries ---

    @staticmethod
    async def list_records_for_run(
        session: AsyncSession,
        run_id: UUID,
        scoped_employee_ids: list[UUID] | None = None,
    ) -> list[PayrollRecord]:
        stmt = (
            select(PayrollRecord)
            .where(PayrollRecord.payroll_run_id == run_id)
            .options(selectinload(PayrollRecord.employee))
            .order_by(PayrollRecord.created_at.asc())
        )
        if scoped_employee_ids is not None:
            stmt = stmt.where(PayrollRecord.employee_id.in_(scoped_employee_ids))
        res = await session.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def get_worker_approved_records(
        session: AsyncSession,
        employee_id: UUID,
        period: str | None = None,
    ) -> list[PayrollRecord]:
        """Fetch all approved monthly payroll records for a worker, optionally filtered by period YYYY-MM."""
        stmt = (
            select(PayrollRecord)
            .join(PayrollRun, PayrollRecord.payroll_run_id == PayrollRun.id)
            .where(
                PayrollRecord.employee_id == employee_id,
                PayrollRun.status == "APPROVED",
            )
            .options(
                selectinload(PayrollRecord.payroll_run),
                selectinload(PayrollRecord.employee),
            )
            .order_by(PayrollRun.period_start.desc())
        )
        if period:
            try:
                parts = period.split("-")
                p_year = int(parts[0])
                p_month = int(parts[1])
                stmt = stmt.where(
                    extract("year", PayrollRun.period_start) == p_year,
                    extract("month", PayrollRun.period_start) == p_month,
                )
            except (ValueError, IndexError):
                pass

        res = await session.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def lock_attendance_records(
        session: AsyncSession,
        period_start: date,
        period_end: date,
        country: str,
    ) -> int:
        """Lock attendance records for the month upon payroll approval.

        Prevents any further daily recalculations from overwriting finalized versions.
        """
        in_country = (
            select(AttendanceRecord.id)
            .join(Employee, AttendanceRecord.employee_id == Employee.id)
            .where(
                AttendanceRecord.work_date >= period_start,
                AttendanceRecord.work_date <= period_end,
                # The country on each day: a later move doesn't take the day along (DEC-86).
                employee_country_on(AttendanceRecord.work_date) == country,
            )
            .correlate(None)
        )
        stmt = (
            update(AttendanceRecord).where(AttendanceRecord.id.in_(in_country)).values(locked=True)
        )
        res = await session.execute(stmt)
        return int(getattr(res, "rowcount", 0) or 0)

    # --- Payroll Engine Aggregations ---

    @staticmethod
    async def get_supervision_links(
        session: AsyncSession,
    ) -> tuple[dict[UUID, set[UUID]], dict[UUID, set[UUID]], dict[UUID, set[UUID]]]:
        """Who answers for which worksites (DEC-77), from the active links only.

        Returns (active worksites per supervisor, crew per supervisor, supervisors per
        superintendent or engineer).
        """
        sites: dict[UUID, set[UUID]] = defaultdict(set)
        for sup_id, ws_id in (
            await session.execute(
                select(WorksiteSupervisor.supervisor_id, WorksiteSupervisor.worksite_id)
                .join(Worksite, Worksite.id == WorksiteSupervisor.worksite_id)
                .where(WorksiteSupervisor.is_active.is_(True), Worksite.is_active.is_(True))
            )
        ).all():
            sites[sup_id].add(ws_id)
        crew: dict[UUID, set[UUID]] = defaultdict(set)
        supervisors: dict[UUID, set[UUID]] = defaultdict(set)
        for emp_id, manager_id, relationship in (
            await session.execute(
                select(
                    EmployeeReportingLine.employee_id,
                    EmployeeReportingLine.manager_id,
                    EmployeeReportingLine.relationship,
                ).where(EmployeeReportingLine.is_active.is_(True))
            )
        ).all():
            if relationship == "SUPERVISOR":
                crew[manager_id].add(emp_id)
            else:  # SUPERINTENDENT or ENGINEER: attached to a supervisor (DEC-10)
                supervisors[manager_id].add(emp_id)
        return dict(sites), dict(crew), dict(supervisors)

    @staticmethod
    async def get_employees_for_month(
        session: AsyncSession,
        country: str,
        period_start: date,
        period_end: date,
    ) -> list[Employee]:
        """Everyone employed for at least one day of the month who belonged to ``country`` on
        its first day (a move takes effect on the 1st, so the whole month, DEC-86).

        Employed (DEC-90, owner answer O11): joined on or before the month's last day, and
        either their last working day (``employment_end_date``) is in the month or later, or
        they have none and are active. So a worker deactivated before the draft is still in it
        for the days they worked; an inactive worker with no last working day is not (when they
        left is unknown), nor is an active one whose last working day is before the month."""
        stmt = (
            select(Employee)
            .where(
                employee_country_on(period_start) == country,
                or_(Employee.join_date.is_(None), Employee.join_date <= period_end),
                or_(
                    Employee.employment_end_date >= period_start,
                    and_(
                        Employee.employment_end_date.is_(None),
                        Employee.is_active == True,  # noqa: E712
                    ),
                ),
                # A last working day before the join date is not a day employed.
                or_(
                    Employee.join_date.is_(None),
                    Employee.employment_end_date.is_(None),
                    Employee.join_date <= Employee.employment_end_date,
                ),
            )
            .order_by(Employee.tally_id.asc())
        )
        res = await session.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def get_inactive_without_end_date(
        session: AsyncSession,
        country: str,
        period_start: date,
        period_end: date,
    ) -> list[Employee]:
        """Inactive workers of ``country`` (on the month's 1st) with no last working day, who
        joined on or before the month's last day. ``get_employees_for_month`` leaves them out,
        since when they left is unknown, so the draft's issues list them (DEC-90, owner 16 Dec
        2026). Anonymised records are not listed: they can't be edited."""
        stmt = (
            select(Employee)
            .where(
                employee_country_on(period_start) == country,
                Employee.is_active == False,  # noqa: E712
                Employee.employment_end_date.is_(None),
                Employee.anonymised_at.is_(None),
                or_(Employee.join_date.is_(None), Employee.join_date <= period_end),
            )
            .order_by(Employee.tally_id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def get_latest_salary_for_employee(
        session: AsyncSession,
        employee_id: UUID,
        as_of_date: date,
    ) -> EmployeeSalary | None:
        stmt = (
            select(EmployeeSalary)
            .where(
                EmployeeSalary.employee_id == employee_id,
                EmployeeSalary.effective_from <= as_of_date,
            )
            .order_by(EmployeeSalary.effective_from.desc(), EmployeeSalary.created_at.desc())
            .limit(1)
        )
        res = await session.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    async def get_latest_salaries_for_employees(
        session: AsyncSession,
        employee_ids: list[UUID],
        as_of_date: date,
    ) -> dict[UUID, EmployeeSalary]:
        """``get_latest_salary_for_employee`` for many employees in one query per 5,000 ids
        (Batch 9 step 4): the latest structure effective on or before the date, ties broken by
        the newest ``created_at``, exactly as the single-employee lookup."""
        out: dict[UUID, EmployeeSalary] = {}
        ids = list(dict.fromkeys(employee_ids))
        for i in range(0, len(ids), _ID_CHUNK):
            stmt = (
                select(EmployeeSalary)
                .where(
                    EmployeeSalary.employee_id.in_(ids[i : i + _ID_CHUNK]),
                    EmployeeSalary.effective_from <= as_of_date,
                )
                .ext(distinct_on(EmployeeSalary.employee_id))
                .order_by(
                    EmployeeSalary.employee_id,
                    EmployeeSalary.effective_from.desc(),
                    EmployeeSalary.created_at.desc(),
                )
            )
            for sal in (await session.execute(stmt)).scalars().all():
                out[sal.employee_id] = sal
        return out

    @staticmethod
    async def get_attendance_calculations_for_period(
        session: AsyncSession,
        period_start: date,
        period_end: date,
        country: str,
    ) -> list[tuple[AttendanceRecord, AttendanceCalculation]]:
        """Fetch all current daily attendance calculations for the period."""
        stmt = (
            select(AttendanceRecord, AttendanceCalculation)
            .join(
                AttendanceCalculation,
                AttendanceRecord.current_calculation_id == AttendanceCalculation.id,
            )
            .join(Employee, AttendanceRecord.employee_id == Employee.id)
            .where(
                AttendanceRecord.work_date >= period_start,
                AttendanceRecord.work_date <= period_end,
                employee_country_on(AttendanceRecord.work_date) == country,
            )
        )
        # In parts, so the API keeps answering while 14,000 rows load (Batch 9 step 4).
        return [(row[0], row[1]) for row in await fetch_rows_in_parts(session, stmt)]

    @staticmethod
    async def attendance_changed_since(
        session: AsyncSession,
        period_start: date,
        period_end: date,
        country: str,
        since: datetime,
    ) -> list[tuple[str, date, datetime]]:
        """The month's attendance days that changed after ``since`` (PAY-3): a new calculation
        (recalculation, manual time, overtime or absence decision), a review decision, a manual
        time entry, or any edit of the day's record. Returns (tally ID, work date, last change),
        newest first. Same days and country rule as the draft reads."""
        calc_at = (
            select(func.max(AttendanceCalculation.calculated_at))
            .where(AttendanceCalculation.attendance_record_id == AttendanceRecord.id)
            .scalar_subquery()
        )
        approval_at = (
            select(func.max(AttendanceApproval.created_at))
            .where(AttendanceApproval.attendance_id == AttendanceRecord.id)
            .scalar_subquery()
        )
        manual_at = (
            select(func.max(AttendanceManualTime.created_at))
            .where(
                AttendanceManualTime.employee_id == AttendanceRecord.employee_id,
                AttendanceManualTime.work_date == AttendanceRecord.work_date,
            )
            .scalar_subquery()
        )
        last_change = func.greatest(
            AttendanceRecord.updated_at,
            func.coalesce(calc_at, AttendanceRecord.updated_at),
            func.coalesce(approval_at, AttendanceRecord.updated_at),
            func.coalesce(manual_at, AttendanceRecord.updated_at),
        )
        stmt = (
            select(Employee.tally_id, AttendanceRecord.work_date, last_change.label("changed_at"))
            .join(Employee, AttendanceRecord.employee_id == Employee.id)
            .where(
                AttendanceRecord.work_date >= period_start,
                AttendanceRecord.work_date <= period_end,
                employee_country_on(AttendanceRecord.work_date) == country,
                last_change > since,
            )
            .order_by(last_change.desc(), Employee.tally_id, AttendanceRecord.work_date)
        )
        return [(r[0], r[1], r[2]) for r in (await session.execute(stmt)).all()]

    @staticmethod
    async def salary_and_country_changed_since(
        session: AsyncSession,
        period_start: date,
        period_end: date,
        country: str,
        since: datetime,
    ) -> dict[str, int]:
        """Pay inputs other than attendance and leave changed after ``since`` (PAY-3, owner
        15 Dec 2026), as counts:

        - ``salaries``: salary rows effective by the month's end (so in force in the month, or
          before it) added or edited, for workers of the month's country;
        - ``salary_rollbacks``: import rollbacks that removed salary rows (the rows are gone,
          so the rollback's audit entry is what shows it);
        - ``country_moves``: moves into or out of the country taking effect in the month;
        - ``country_corrections``: corrections from or to the country (DEC-87), which change
          every month of the worker.
        """
        salaries = await session.scalar(
            select(func.count(EmployeeSalary.id))
            .join(Employee, EmployeeSalary.employee_id == Employee.id)
            .where(
                EmployeeSalary.effective_from <= period_end,
                or_(
                    employee_country_on(period_start) == country,
                    employee_country_on(period_end) == country,
                ),
                or_(EmployeeSalary.created_at > since, EmployeeSalary.updated_at > since),
            )
        )
        h = EmployeeAttributeHistory
        moves = await session.scalar(
            select(func.count(h.id)).where(
                h.attribute_name == COUNTRY_ATTRIBUTE,
                h.effective_from >= period_start,
                h.effective_from <= period_end,
                or_(h.old_value == country, h.new_value == country),
                h.created_at > since,
            )
        )
        country_diff = AuditLog.diff["country"]
        corrections = await session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.action == "CORRECT_EMPLOYEE_COUNTRY",
                AuditLog.created_at > since,
                or_(
                    country_diff["old"].astext == country,
                    country_diff["new"].astext == country,
                ),
            )
        )
        rollbacks = await session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.action == "IMPORT_ROLLED_BACK",
                AuditLog.created_at > since,
                func.coalesce(AuditLog.diff["salaries_removed"].astext.cast(Integer), 0) > 0,
            )
        )
        return {
            "salaries": int(salaries or 0),
            "salary_rollbacks": int(rollbacks or 0),
            "country_moves": int(moves or 0),
            "country_corrections": int(corrections or 0),
        }

    @staticmethod
    async def leave_changed_since(
        session: AsyncSession,
        period_start: date,
        period_end: date,
        country: str,
        since: datetime,
    ) -> int:
        """Leave overlapping the month that was approved, or changed after approval, since
        ``since`` (PAY-3). Leave still requested or rejected doesn't change the draft."""
        stmt = (
            select(func.count(LeaveRequest.id))
            .join(Employee, LeaveRequest.employee_id == Employee.id)
            .where(
                employee_country_on(period_start) == country,
                LeaveRequest.from_date <= period_end,
                LeaveRequest.to_date >= period_start,
                # approved now, or approved before and since cancelled or edited
                or_(LeaveRequest.status == "APPROVED", LeaveRequest.approved_at.is_not(None)),
                or_(LeaveRequest.updated_at > since, LeaveRequest.approved_at > since),
            )
        )
        return int(await session.scalar(stmt) or 0)

    @staticmethod
    async def get_leave_requests_for_period(
        session: AsyncSession,
        period_start: date,
        period_end: date,
        country: str,
    ) -> list[LeaveRequest]:
        """Fetch approved leave requests intersecting the period."""
        stmt = (
            select(LeaveRequest)
            .join(Employee, LeaveRequest.employee_id == Employee.id)
            .where(
                employee_country_on(period_start) == country,
                LeaveRequest.status == "APPROVED",
                LeaveRequest.from_date <= period_end,
                LeaveRequest.to_date >= period_start,
            )
        )
        res = await session.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def get_scheduled_work_for_period(
        session: AsyncSession,
        period_start: date,
        period_end: date,
        country: str,
    ) -> list[ScheduledWork]:
        stmt = (
            select(ScheduledWork)
            .join(Employee, ScheduledWork.employee_id == Employee.id)
            .where(
                employee_country_on(ScheduledWork.work_date) == country,
                ScheduledWork.work_date >= period_start,
                ScheduledWork.work_date <= period_end,
                ScheduledWork.status == "ACTIVE",
            )
            .options(selectinload(ScheduledWork.occurrence))
        )
        return [row[0] for row in await fetch_rows_in_parts(session, stmt)]

    @staticmethod
    async def get_allocated_minutes_per_worksite_for_employees(
        session: AsyncSession,
        employee_ids: list[UUID],
        period_start: date,
        period_end: date,
    ) -> dict[UUID, dict[UUID, int]]:
        """``get_allocated_minutes_per_worksite_for_employee`` for many employees, one query per
        5,000 ids (Batch 9 step 4). Employees with no scheduled hours are absent."""
        out: dict[UUID, dict[UUID, int]] = {}
        ids = list(dict.fromkeys(employee_ids))
        for i in range(0, len(ids), _ID_CHUNK):
            stmt = (
                select(
                    ScheduledWork.employee_id,
                    JobItem.worksite_id,
                    func.sum(ScheduledWork.assigned_hours),
                )
                .join(JobOccurrence, ScheduledWork.occurrence_id == JobOccurrence.id)
                .join(JobItem, JobOccurrence.job_item_id == JobItem.id)
                .where(
                    ScheduledWork.employee_id.in_(ids[i : i + _ID_CHUNK]),
                    ScheduledWork.work_date >= period_start,
                    ScheduledWork.work_date <= period_end,
                    ScheduledWork.status == "ACTIVE",
                )
                .group_by(ScheduledWork.employee_id, JobItem.worksite_id)
            )
            for employee_id, worksite_id, total_hours in (await session.execute(stmt)).all():
                if worksite_id and total_hours:
                    out.setdefault(employee_id, {})[worksite_id] = int(
                        Decimal(str(total_hours)) * Decimal("60")
                    )
        return out

    @staticmethod
    async def get_allocated_minutes_per_worksite_for_employee(
        session: AsyncSession,
        employee_id: UUID,
        period_start: date,
        period_end: date,
    ) -> dict[UUID, int]:
        """Aggregate worked minutes per worksite from scheduled work and attendance visits."""
        stmt = (
            select(
                JobItem.worksite_id,
                func.sum(ScheduledWork.assigned_hours),
            )
            .join(JobOccurrence, ScheduledWork.occurrence_id == JobOccurrence.id)
            .join(JobItem, JobOccurrence.job_item_id == JobItem.id)
            .where(
                ScheduledWork.employee_id == employee_id,
                ScheduledWork.work_date >= period_start,
                ScheduledWork.work_date <= period_end,
                ScheduledWork.status == "ACTIVE",
            )
            .group_by(JobItem.worksite_id)
        )
        res = await session.execute(stmt)
        allocations: dict[UUID, int] = {}
        for worksite_id, total_hours in res.all():
            if worksite_id and total_hours:
                allocations[worksite_id] = int(Decimal(str(total_hours)) * Decimal("60"))
        return allocations
