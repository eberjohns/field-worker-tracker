"""A driver's Sched is their camp-to-camp plan (DEC-76) and leave pay is a setting per leave type
(DEC-78, pending client confirmation, C6). Owner, 8 Dec 2026."""

from datetime import date, time
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.jobs.models import JobItem
from fw.modules.org.models import Accommodation
from fw.modules.payroll.models import EmployeeSalary
from fw.modules.scheduling import ScheduledWork
from fw.modules.scheduling.models import LeaveRequest
from fw.modules.settings.models import CompanySettingValue, TimeRule
from fw.rules.scheduling.leave import (
    DEFAULT_PAID_LEAVE_TYPES,
    normalize_paid_leave_types,
    paid_leave_types_or_default,
)
from fw.rules.time_rules import ResolvedTimeSchedule, driver_planned_minutes
from tests.test_batch54_budget import _item, _worksite
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user

JUNE = (date(2026, 6, 1), date(2026, 6, 30))


def _schedule(**kw) -> ResolvedTimeSchedule:
    base = dict(
        accommodation_start=time(5, 30),
        first_site_start=time(6, 30),
        break_minutes=60,
        last_site_end=time(17, 0),
        accommodation_end=time(18, 30),
        planned_total_minutes=780,
        planned_worked_minutes=570,
        standard_hours_change_minutes=0,
        has_accommodation=True,
        winning_rule_id=None,
        winning_rule_name=None,
    )
    base.update(kw)
    return ResolvedTimeSchedule(**base)  # type: ignore[arg-type]


def test_driver_planned_minutes() -> None:
    assert driver_planned_minutes(_schedule()) == 720  # 05:30-18:30 minus a 60 min break
    assert driver_planned_minutes(_schedule(has_accommodation=False)) is None
    assert driver_planned_minutes(_schedule(accommodation_start=None)) is None
    assert driver_planned_minutes(_schedule(planned_total_minutes=60)) is None


def test_paid_leave_types_setting_values() -> None:
    assert DEFAULT_PAID_LEAVE_TYPES == ("ANNUAL", "SICK")
    assert normalize_paid_leave_types(["sick", " annual ", "SICK"]) == ["ANNUAL", "SICK"]
    assert normalize_paid_leave_types('["EMERGENCY", "annual"]') == ["ANNUAL", "EMERGENCY"]
    assert normalize_paid_leave_types("ANNUAL, sick") == ["ANNUAL", "SICK"]
    assert normalize_paid_leave_types([]) == []
    with pytest.raises(ValueError, match="HOLIDAY"):
        normalize_paid_leave_types(["ANNUAL", "HOLIDAY"])
    with pytest.raises(ValueError):
        normalize_paid_leave_types(5)
    assert paid_leave_types_or_default(None) == {"ANNUAL", "SICK"}
    assert paid_leave_types_or_default(["emergency", "nonsense"]) == {"EMERGENCY"}


@pytest.mark.asyncio
async def test_draft_driver_sched_and_leave_pay_by_type(db_session: AsyncSession) -> None:
    session = db_session
    await _cleanup_period(session, *JUNE, country="SA")
    ws, _ = await _worksite(session, start=date(2026, 1, 1), country="SA")
    item: JobItem = _item(ws, "D", "8")
    session.add(item)
    camp = Accommodation(accommodation_code=f"ACC{uuid4().hex[:6]}", name="Camp D")
    session.add(camp)
    await session.flush()

    driver = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "Driver", country="SA")
    driver.is_driver = True
    driver.accommodation_id = camp.id
    worker = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "Worker", country="SA")
    leaver = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "Leaver", country="SA")
    for emp, std in ((driver, "12.0"), (worker, "8.0"), (leaver, "8.0")):
        session.add(
            EmployeeSalary(
                employee_id=emp.id,
                effective_from=date(2025, 1, 1),
                standard_hours=Decimal(std),
                basic_salary=Decimal("2080.00"),
            )
        )
    # The driver's own rule (an Employee rule wins outright): camp 05:30 to 18:30, break 60.
    rule = TimeRule(
        name=f"Driver {uuid4().hex[:6]}",
        country="SA",
        scope_type="EMPLOYEE",
        scope_employee_id=driver.id,
        start_date=date(2026, 1, 1),
        accommodation_start=time(5, 30),
        first_site_start=time(6, 30),
        break_minutes=60,
        last_site_end=time(17, 0),
        accommodation_end=time(18, 30),
        is_active=True,
    )
    session.add(rule)
    # Two days of an 8 h site job each, for the driver and for an ordinary worker.
    for emp in (driver, worker):
        for d in (8, 9):
            session.add(
                ScheduledWork(
                    employee_id=emp.id,
                    work_date=date(2026, 6, d),
                    job_item_id=item.id,
                    worksite_id=ws.id,
                    assigned_hours=Decimal("8"),
                    status="ACTIVE",
                    source="STANDING",
                    sequence=1,
                )
            )
    admin_user, token = await _create_test_user(session, None, "ADMIN")
    headers = {"Authorization": f"Bearer {token}"}
    # Two approved emergency leave days: unpaid by default.
    session.add(
        LeaveRequest(
            employee_id=leaver.id,
            leave_type="EMERGENCY",
            from_date=date(2026, 6, 15),
            to_date=date(2026, 6, 16),
            status="APPROVED",
            reason="Family emergency",
            recorded_by_user_id=admin_user.id,
        )
    )
    await session.commit()

    async def draft() -> dict[str, dict]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post(
                "/api/v1/payroll/runs",
                headers=headers,
                json={"period_start": str(JUNE[0]), "period_end": str(JUNE[1]), "country": "SA"},
            )
            assert r.status_code == 201, r.text
        return {rec["employee_id"]: rec for rec in r.json()["records"]}

    recs = await draft()
    # Driver: 2 days x (13 h camp to camp - 1 h break) = 24 h, not 2 x 8 h of site job.
    d = recs[str(driver.id)]
    assert Decimal(d["scheduled_hours"]) == Decimal("24.00")
    assert d["snapshot"]["scheduled_hours_basis"] == "DRIVER_PLAN"
    w = recs[str(worker.id)]
    assert Decimal(w["scheduled_hours"]) == Decimal("16")
    assert w["snapshot"]["scheduled_hours_basis"] == "SITE_HOURS"
    # Emergency leave, defaults: unpaid, 16 h deducted at 2080 / 208 = 10 an hour.
    lv = recs[str(leaver.id)]
    assert Decimal(lv["unpaid_leave_hours"]) == Decimal("16")
    assert Decimal(lv["paid_leave_hours"]) == Decimal("0")
    assert Decimal(lv["missed_hours_deduction"]) == Decimal("160.00")
    assert lv["snapshot"]["settings"]["paid_leave_types"] == ["ANNUAL", "SICK"]

    # SA pays emergency leave from 1 June: the same days are paid, nothing deducted.
    setting = CompanySettingValue(
        setting_key="paid_leave_types",
        country="SA",
        value=["ANNUAL", "SICK", "EMERGENCY"],
        unit="list",
        effective_from=JUNE[0],
    )
    session.add(setting)
    await session.commit()
    try:
        lv = (await draft())[str(leaver.id)]
        assert Decimal(lv["paid_leave_hours"]) == Decimal("16")
        assert Decimal(lv["unpaid_leave_hours"]) == Decimal("0")
        assert Decimal(lv["missed_hours_deduction"]) == Decimal("0.00")
        assert lv["snapshot"]["settings"]["paid_leave_types"] == ["ANNUAL", "EMERGENCY", "SICK"]
    finally:
        await session.delete(setting)
        await session.delete(rule)
        await session.execute(delete(LeaveRequest).where(LeaveRequest.employee_id == leaver.id))
        await session.commit()
        await _cleanup_period(session, *JUNE, country="SA")


@pytest.mark.asyncio
async def test_paid_leave_types_setting_api(db_session: AsyncSession) -> None:
    session = db_session
    _, admin_token = await _create_test_user(session, None, "ADMIN")
    sup = await _create_test_employee(session, f"T_{uuid4().hex[:6]}", "Sup", role="SUPERVISOR")
    _, sup_token = await _create_test_user(session, sup, "SUPERVISOR")
    admin = {"Authorization": f"Bearer {admin_token}"}
    eff = "2031-01-01"  # far ahead, so no payroll test reads it
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        bad = await c.put(
            "/api/v1/settings/paid_leave_types",
            headers=admin,
            json={"value": ["ANNUAL", "HOLIDAY"], "country": "SA", "effective_from": eff},
        )
        assert bad.status_code == 422, bad.text
        assert bad.json()["code"] == "INVALID_SETTING_VALUE"

        ok = await c.put(
            "/api/v1/settings/paid_leave_types",
            headers=admin,
            json={"value": ["sick", "annual"], "country": "SA", "effective_from": eff},
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["value"] == ["ANNUAL", "SICK"]

        # A pay rule: Admin only to read.
        denied = await c.get(
            "/api/v1/settings/paid_leave_types/history",
            headers={"Authorization": f"Bearer {sup_token}"},
        )
        assert denied.status_code == 403
    await session.execute(
        delete(CompanySettingValue).where(
            CompanySettingValue.setting_key == "paid_leave_types",
            CompanySettingValue.effective_from == date(2031, 1, 1),
        )
    )
    await session.commit()
