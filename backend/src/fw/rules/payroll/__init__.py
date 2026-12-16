"""Pure payroll and salary business rules."""

from fw.rules.payroll.allocation import (
    ATTENDED,
    NONE,
    SCHEDULED,
    SUPERVISION,
    SUPERVISION_POOL,
    allocation_minutes,
    responsibility_weights,
    supervision_weights,
)
from fw.rules.payroll.employment import days_in, employed_period, prorated
from fw.rules.payroll.formulas import (
    DEFAULT_HR_OH_RATE,
    DEFAULT_OT1_MULTIPLIER,
    DEFAULT_OT2_MULTIPLIER,
    DEFAULT_OT_DIVISOR,
    calculate_final_total_staff_cost,
    calculate_gratuity,
    calculate_gross_pay,
    calculate_hourly_ot_rate,
    calculate_hr_overhead,
    calculate_leave_salary,
    calculate_missed_hours_deduction,
    calculate_per_month_provision,
    calculate_provisions,
    calculate_total_staff_cost,
)
from fw.rules.payroll.leave import capped_unpaid_leave_hours, leave_working_days
from fw.rules.payroll.period import is_calendar_month, month_bounds, periods_overlap
from fw.rules.payroll.salary import (
    calculate_salary_difference,
    calculate_salary_portion,
    compute_next_payroll_month_start,
    round_money,
)
from fw.rules.payroll.shortfall import deductible_shortfall_minutes, regular_shortfall_minutes

__all__ = [
    "ATTENDED",
    "NONE",
    "SCHEDULED",
    "allocation_minutes",
    "SUPERVISION",
    "SUPERVISION_POOL",
    "responsibility_weights",
    "supervision_weights",
    "DEFAULT_HR_OH_RATE",
    "DEFAULT_OT1_MULTIPLIER",
    "DEFAULT_OT2_MULTIPLIER",
    "DEFAULT_OT_DIVISOR",
    "calculate_final_total_staff_cost",
    "calculate_gratuity",
    "calculate_gross_pay",
    "calculate_hourly_ot_rate",
    "calculate_hr_overhead",
    "calculate_leave_salary",
    "calculate_missed_hours_deduction",
    "calculate_per_month_provision",
    "calculate_provisions",
    "calculate_salary_difference",
    "calculate_salary_portion",
    "is_calendar_month",
    "month_bounds",
    "periods_overlap",
    "capped_unpaid_leave_hours",
    "days_in",
    "employed_period",
    "prorated",
    "leave_working_days",
    "calculate_total_staff_cost",
    "compute_next_payroll_month_start",
    "deductible_shortfall_minutes",
    "regular_shortfall_minutes",
    "round_money",
]
