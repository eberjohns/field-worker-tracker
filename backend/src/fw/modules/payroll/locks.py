"""Which dates are locked by an approved payroll (Batch 10 C, public holidays).

A holiday decides OT2 (BR-PY-05), so adding, removing or moving a holiday date changes pay for
the attendance on that date. An approved payroll month is final: a date is locked when an
APPROVED run of the country covers it and an employee in that run has attendance on it (the
same lock ``AttendanceService.is_payroll_locked`` applies per employee-day).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.attendance.models import AttendanceRecord
from fw.modules.payroll.models import PayrollRecord, PayrollRun


async def locked_attendance_dates(
    session: AsyncSession, country: str, dates: Iterable[date]
) -> set[date]:
    """The dates among ``dates`` that have attendance inside an approved payroll of ``country``."""
    wanted = sorted(set(dates))
    if not wanted:
        return set()
    rows = await session.execute(
        select(AttendanceRecord.work_date)
        .join(PayrollRecord, PayrollRecord.employee_id == AttendanceRecord.employee_id)
        .join(PayrollRun, PayrollRun.id == PayrollRecord.payroll_run_id)
        .where(
            PayrollRun.status == "APPROVED",
            PayrollRun.country == country.upper(),
            PayrollRun.period_start <= AttendanceRecord.work_date,
            PayrollRun.period_end >= AttendanceRecord.work_date,
            AttendanceRecord.work_date.in_(wanted),
        )
        .distinct()
    )
    return {d for (d,) in rows.all()}
