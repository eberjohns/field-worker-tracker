"""Pydantic schemas for employee salary structures and history."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fw.core.countries import CountryCode
from fw.rules.countries import COUNTRIES, currency_for


class EmployeeSalaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    tally_id: str | None = None
    employee_name: str | None = None
    effective_from: date
    standard_hours: Decimal
    basic_salary: Decimal
    special_allowance: Decimal
    fixed_ot_amount: Decimal
    break_minutes: int | None = None
    bonus: Decimal
    telephone_allowance: Decimal
    housing_transport_allowance: Decimal
    change_source: str | None = None
    salary_portion: Decimal
    difference: Decimal = Decimal("0.00")
    created_at: datetime


class EmployeeSalaryCreate(BaseModel):
    effective_from: date | None = None
    standard_hours: Decimal = Field(default=Decimal("8.0"), ge=Decimal("1.0"), le=Decimal("24.0"))
    basic_salary: Decimal = Field(..., ge=Decimal("0.00"))
    special_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    fixed_ot_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    break_minutes: int | None = None
    bonus: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    telephone_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    housing_transport_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    change_source: str | None = None


class EmployeeSalaryUpdate(BaseModel):
    effective_from: date | None = None
    standard_hours: Decimal | None = Field(default=None, ge=Decimal("1.0"), le=Decimal("24.0"))
    basic_salary: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    special_allowance: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    fixed_ot_amount: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    break_minutes: int | None = None
    bonus: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    telephone_allowance: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    housing_transport_allowance: Decimal | None = Field(default=None, ge=Decimal("0.00"))


class EmployeeSalaryHistoryResponse(BaseModel):
    employee_id: UUID
    tally_id: str
    employee_name: str
    current_salary: EmployeeSalaryRead | None = None
    last_change_date: date | None = None
    last_change_difference: Decimal | None = None
    history: list[EmployeeSalaryRead] = Field(default_factory=list)


class SalaryStructureListItem(BaseModel):
    employee_id: UUID
    tally_id: str
    name: str
    role: str
    country: str
    standard_hours: Decimal
    salary_portion: Decimal
    basic_salary: Decimal
    special_allowance: Decimal = Decimal("0.00")
    fixed_ot_amount: Decimal = Decimal("0.00")
    bonus: Decimal = Decimal("0.00")
    telephone_allowance: Decimal = Decimal("0.00")
    housing_transport_allowance: Decimal = Decimal("0.00")
    gratuity: Decimal = Decimal("0.00")
    leave_salary: Decimal = Decimal("0.00")
    per_month_provision: Decimal = Decimal("0.00")
    total_staff_cost: Decimal = Decimal("0.00")
    hr_oh: Decimal = Decimal("0.00")
    final_cost: Decimal = Decimal("0.00")
    break_minutes: int | None = None
    effective_from: date
    last_change_date: date | None = None
    difference: Decimal = Decimal("0.00")


# --- Salary Revisions ---


class SalaryRevisionLineCreate(BaseModel):
    grade_code: str
    grade_group_title: str | None = None
    basic_salary: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    special_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    fixed_ot_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    break_minutes: int | None = None
    bonus: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    visa_provision: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    air_ticket_provision: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    uniform_provision: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    medical_provision: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    accommodation_provision: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    transportation_provision: Decimal | None = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    telephone_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    housing_transport_allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class SalaryRevisionLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    grade_code: str
    grade_group_title: str | None = None
    basic_salary: Decimal
    special_allowance: Decimal
    fixed_ot_amount: Decimal
    break_minutes: int | None = None
    bonus: Decimal
    visa_provision: Decimal
    air_ticket_provision: Decimal
    uniform_provision: Decimal
    medical_provision: Decimal
    accommodation_provision: Decimal
    transportation_provision: Decimal | None = None
    telephone_allowance: Decimal = Decimal("0.00")
    housing_transport_allowance: Decimal = Decimal("0.00")
    total_provisions: Decimal = Decimal("0.00")
    total_salary_portion: Decimal = Decimal("0.00")
    planned_hourly_cost: Decimal = Decimal("0.00")
    # Display form (DEC-58): base grade_code + the revision's suffix_label, e.g. "G3C-2026".
    display_grade_code: str | None = None


class SalaryRevisionCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=255)
    country: CountryCode = "AE"
    effective_from: date
    effective_to: date | None = None
    notes: str | None = None
    # Display suffix for grade lines (DEC-58); defaults to the year of effective_from.
    suffix_label: str | None = Field(default=None, max_length=20)
    lines: list[SalaryRevisionLineCreate] = Field(default_factory=list)


class SalaryRevisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    country: str
    effective_from: date
    effective_to: date | None = None
    status: str
    notes: str | None = None
    suffix_label: str | None = None
    line_count: int = 0
    created_at: datetime
    updated_at: datetime


class SalaryRevisionDetailRead(SalaryRevisionRead):
    lines: list[SalaryRevisionLineRead] = Field(default_factory=list)


class SalaryRevisionLineDiff(BaseModel):
    grade_code: str
    field_name: str
    old_value: Decimal | str | None
    new_value: Decimal | str | None
    is_changed: bool


class SalaryRevisionImportDiffResponse(BaseModel):
    target_revision_code: str
    base_revision_code: str | None = None
    new_grades_count: int
    updated_grades_count: int
    unchanged_grades_count: int
    diffs: list[SalaryRevisionLineDiff] = Field(default_factory=list)
    preview_lines: list[SalaryRevisionLineCreate] = Field(default_factory=list)


# --- Payroll Runs & Records ---


class PayrollRunCreate(BaseModel):
    period_start: date
    period_end: date
    country: CountryCode = "AE"
    notes: str | None = None
    treat_leaves_as_paid: bool = False


class PayrollRunCancel(BaseModel):
    """Cancel a DRAFT run (DEC-79). The reason goes to the audit log."""

    reason: str | None = Field(default=None, max_length=500)


class PayrollRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID
    tally_id: str | None = None
    employee_tally_id: str | None = None
    employee_name: str | None = None
    employee_role: str | None = None
    role: str | None = None
    # A non-worker with no scheduled work and no attendance in the month (owner, 7 Dec 2026).
    not_tracked: bool = False
    # No salary structure: the costs are zero and left out of the run's totals.
    missing_salary_structure: bool = False
    standard_hours: Decimal
    standard_monthly_hours: Decimal | None = None
    scheduled_hours: Decimal
    worked_hours: Decimal
    actual_worked_hours: Decimal | None = None
    paid_leave_hours: Decimal
    unpaid_leave_hours: Decimal
    shortfall_hours: Decimal
    missed_hours: Decimal | None = None
    missed_hours_deduction: Decimal
    ot1_hours: Decimal
    ot2_hours: Decimal
    salary_portion: Decimal
    basic_salary: Decimal | None = None
    special_allowance: Decimal | None = None
    fixed_ot_amount: Decimal | None = None
    bonus: Decimal | None = None
    telephone_allowance: Decimal | None = None
    housing_transport_allowance: Decimal | None = None
    ot1_rate: Decimal | None = None
    ot2_rate: Decimal | None = None
    ot1_amount: Decimal
    ot2_amount: Decimal
    gross_pay: Decimal
    total_deductions: Decimal | None = None
    net_pay: Decimal
    gratuity: Decimal
    gratuity_provision: Decimal | None = None
    leave_salary: Decimal
    leave_salary_provision: Decimal | None = None
    provisions: Decimal
    company_provisions_total: Decimal | None = None
    per_month_provision: Decimal
    total_staff_cost: Decimal
    hr_oh_amount: Decimal
    hr_overhead_amount: Decimal | None = None
    final_total_staff_cost: Decimal
    snapshot: dict = Field(default_factory=dict)
    created_at: datetime


COUNTRY_CURRENCY = {c.code: c.currency for c in COUNTRIES}  # fw.rules.countries (DEC-73)


class PayrollTotalsSnapshot(BaseModel):
    worker_count: int = 0
    scheduled_hours_total: Decimal = Decimal("0.00")
    worked_hours_total: Decimal = Decimal("0.00")
    ot1_hours_total: Decimal = Decimal("0.00")
    ot2_hours_total: Decimal = Decimal("0.00")
    ot1_amount_total: Decimal = Decimal("0.00")
    ot2_amount_total: Decimal = Decimal("0.00")
    gross_pay_total: Decimal = Decimal("0.00")
    net_pay_total: Decimal = Decimal("0.00")
    provisions_total: Decimal = Decimal("0.00")
    total_staff_cost_total: Decimal = Decimal("0.00")
    final_total_staff_cost_total: Decimal = Decimal("0.00")
    treat_leaves_as_paid: bool = False
    currency: str | None = None
    not_tracked_count: int = 0
    missing_salary_structure_count: int = 0
    # Joiners and leavers, prorated by calendar days (DEC-90).
    joiners_count: int = 0
    leavers_count: int = 0


class PayrollRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    period_start: date
    period_end: date
    country: str
    status: str
    run_no: int
    created_by: str
    created_by_user_id: UUID | None = None
    approved_by_user_id: UUID | None = None
    approved_at: datetime | None = None
    calculation_version: str
    totals_snapshot: PayrollTotalsSnapshot | dict | None = None
    notes: str | None = None
    record_count: int = 0
    created_at: datetime
    updated_at: datetime
    # The run's currency (the country's `currency` setting when the run was made); runs made
    # before v1.16.0 fall back to the country's default (AE -> AED, SA -> SAR).
    currency: str | None = None

    @model_validator(mode="after")
    def _fill_currency(self) -> "PayrollRunRead":
        if not self.currency:
            snap = self.totals_snapshot
            stored = (
                snap.get("currency") if isinstance(snap, dict) else getattr(snap, "currency", None)
            )
            self.currency = str(stored) if stored else currency_for(self.country)
        return self


class PayrollRunDetailRead(PayrollRunRead):
    records: list[PayrollRecordRead] = Field(default_factory=list)


class PayrollIssueItem(BaseModel):
    issue_type: str  # UNAPPROVED_OVERTIME, PENDING_ABSENCE, PENDING_SHORTFALL, MISSING_SALARY_STRUCTURE, MISSING_STANDARD_HOURS, COST_BY_SCHEDULE, COST_NOT_ALLOCATED, COST_BY_POOL, NO_SCHEDULED_WORK, JOINED_IN_MONTH, LEFT_IN_MONTH, INACTIVE_NO_LAST_WORKING_DAY, NO_JOIN_DATE
    employee_id: UUID
    tally_id: str
    employee_name: str
    details: str
    work_date: date | None = None


class PayrollRunIssuesResponse(BaseModel):
    run_id: UUID
    total_issues: int
    unapproved_overtime_count: int
    pending_absence_count: int = 0
    # Short days in review: their shortfall is deducted only once approved (DEC-85).
    pending_shortfall_count: int = 0
    missing_salary_structure_count: int
    missing_standard_hours_count: int
    # Workers whose cost was allocated by scheduled hours (nothing approved attended) or not at all.
    cost_by_schedule_count: int = 0
    cost_not_allocated_count: int = 0
    # Supervision cost spread by the overhead pool: no worksites to answer for (DEC-77).
    cost_by_pool_count: int = 0
    # Workers (role WORKER) with no scheduled work in the run's month.
    no_scheduled_work_count: int = 0
    # Information (DEC-90): joiners and leavers, paid for their days employed. A worker who
    # joined and left in the month is a leaver.
    joined_in_month_count: int = 0
    left_in_month_count: int = 0
    # Inactive workers with no last working day: left out of the draft until it is set (DEC-90).
    inactive_no_last_working_day_count: int = 0
    # Employees with no join date (owner, 22 Dec 2026): paid the whole month until it is set.
    no_join_date_count: int = 0
    issues: list[PayrollIssueItem] = Field(default_factory=list)


class WorkerMobilePayrollSlip(BaseModel):
    payroll_record_id: UUID
    payroll_run_id: UUID
    month_label: str  # e.g. "October 2026"
    period: str | None = None  # e.g. "2026-10"
    period_start: date
    period_end: date
    status: str
    employee_tally_id: str | None = None
    employee_name: str | None = None
    currency: str | None = "AED"
    standard_hours: Decimal
    worked_hours: Decimal
    paid_leave_hours: Decimal
    unpaid_leave_hours: Decimal
    salary_portion: Decimal
    missed_hours_deduction: Decimal
    ot1_hours: Decimal
    ot1_amount: Decimal
    ot2_hours: Decimal
    ot2_amount: Decimal
    gross_pay: Decimal
    net_pay: Decimal
    approved_at: datetime | None = None
