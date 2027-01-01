"""Gratuity and leave salary follow the country's settings (release 2, Settings › Countries, step 1).

The owner's brief: "First check no payroll rule is hard-coded per country; make any that are into
settings." The settings ``gratuity_days_per_year`` (30) and ``leave_salary_divisor`` (12) existed
but payroll, the salary list, salary revisions and the job budget used fixed 30 and 12 (and the
salary list a fixed 5% HR overhead). Now each reads the country's values; the defaults give the
same amounts as before.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.payroll.models import EmployeeSalary
from fw.modules.settings.models import CompanySettingValue
from fw.rules.jobs.budget import GradeLine, grade_monthly_cost
from fw.rules.payroll import calculate_gratuity, calculate_leave_salary
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user

MONTH = {"period_start": "2026-05-01", "period_end": "2026-05-31", "country": "AE"}
START, END = date(2026, 5, 1), date(2026, 5, 31)


def test_the_defaults_are_the_old_fixed_values() -> None:
    assert calculate_gratuity(Decimal("1100")) == Decimal("90.41")  # 1100 / 365 * 30
    assert calculate_leave_salary(Decimal("1100")) == Decimal("91.67")  # 1100 / 12


def test_other_bases() -> None:
    assert calculate_gratuity(Decimal("1100"), Decimal("21")) == Decimal("63.29")
    assert calculate_leave_salary(Decimal("1100"), Decimal("11")) == Decimal("100.00")
    with pytest.raises(ValueError):
        calculate_leave_salary(Decimal("1100"), Decimal("0"))
    line = GradeLine(basic_salary=Decimal("1100"))
    default = grade_monthly_cost(line, Decimal("0.05"))
    other = grade_monthly_cost(line, Decimal("0.05"), Decimal("21"), Decimal("11"))
    assert (default.gratuity, default.leave_salary) == (Decimal("90.41"), Decimal("91.67"))
    assert (other.gratuity, other.leave_salary) == (Decimal("63.29"), Decimal("100.00"))


@pytest.mark.asyncio
async def test_a_countrys_own_values_change_its_payroll(db_session: AsyncSession) -> None:
    await _cleanup_period(db_session, START, END)
    _, admin = await _create_test_user(db_session, None, "ADMIN")
    emp = await _create_test_employee(db_session, f"PB{uuid4().hex[:6]}", "Provision Base Worker")
    db_session.add(
        EmployeeSalary(
            employee_id=emp.id,
            effective_from=date(2026, 1, 1),
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("1100.00"),
        )
    )
    await db_session.commit()
    h = {"Authorization": f"Bearer {admin}"}
    keys = ("gratuity_days_per_year", "leave_salary_divisor")
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            run = (await c.post("/api/v1/payroll/runs", headers=h, json=MONTH)).json()
            row = next(r for r in run["records"] if r["employee_id"] == str(emp.id))
            assert Decimal(str(row["gratuity"])) == Decimal("90.41")
            assert Decimal(str(row["leave_salary"])) == Decimal("91.67")

            # The UAE's own values (a country row wins over the global one).
            db_session.add_all(
                [
                    CompanySettingValue(
                        setting_key="gratuity_days_per_year",
                        country="AE",
                        value=21,
                        effective_from=date(2026, 1, 1),
                    ),
                    CompanySettingValue(
                        setting_key="leave_salary_divisor",
                        country="AE",
                        value=11,
                        effective_from=date(2026, 1, 1),
                    ),
                ]
            )
            await db_session.commit()
            run = (await c.post("/api/v1/payroll/runs", headers=h, json=MONTH)).json()
            row = next(r for r in run["records"] if r["employee_id"] == str(emp.id))
            assert Decimal(str(row["gratuity"])) == Decimal("63.29")
            assert Decimal(str(row["leave_salary"])) == Decimal("100.00")
    finally:
        await db_session.execute(
            delete(CompanySettingValue).where(
                CompanySettingValue.setting_key.in_(keys), CompanySettingValue.country == "AE"
            )
        )
        await db_session.commit()
        await _cleanup_period(db_session, START, END)
