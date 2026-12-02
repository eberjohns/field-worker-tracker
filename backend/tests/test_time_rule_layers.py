"""Time rule layers (owner, 1 Dec 2026).

- A company default rule (a Company rule with no end date) must set all five planned points: on
  create, edit and import.
- Each attendance calculation records which rule (or default) supplied each planned point, with
  its level (DEC-71).

The pure layering tests are in ``test_time_rule_levels.py``.
"""

from __future__ import annotations

import io
from datetime import date, time
from uuid import uuid4

import openpyxl
import pytest
from sqlalchemy import select

from fw.core.clock import site_today
from fw.core.errors import AppError
from fw.modules.attendance import AttendanceService
from fw.modules.imports import generate_import_template_bytes
from fw.modules.settings.models import TimeRule
from fw.modules.settings.schemas import TimeRuleCreate, TimeRuleRead, TimeRuleUpdate
from fw.modules.settings.service import SettingsService
from tests.test_day_close_absent import _calcs, _employee, _item, _not_on, _plan

# --- create and edit --------------------------------------------------------------------------


def _create(**kw) -> TimeRuleCreate:
    base = {
        "name": f"Default {uuid4().hex[:6]}",
        "country": "AE",
        "level": "COMPANY_DEFAULT",
        "start_date": date(2030, 1, 1),
    }
    base.update(kw)
    return TimeRuleCreate(**base)


async def test_create_refuses_incomplete_default_rule_and_accepts_narrow_ones(db_session) -> None:
    with pytest.raises(AppError) as exc:
        await SettingsService.create_time_rule(
            db_session,
            _create(first_site_start=time(7, 0), break_minutes=30),
            user_id=None,
        )
    assert exc.value.code == "DEFAULT_RULE_INCOMPLETE" and exc.value.status_code == 422
    assert "accommodation start" in str(exc.value)

    # A season (end date) may set a single point.
    season = await SettingsService.create_time_rule(
        db_session,
        _create(level="COMPANY_SEASON", end_date=date(2030, 3, 1), last_site_end=time(14, 0)),
        user_id=None,
    )
    read = TimeRuleRead.model_validate(season)
    assert read.is_default is False and read.missing_default_times == []

    await db_session.rollback()


async def test_settings_list_flags_an_incomplete_default_rule(db_session) -> None:
    """Rules stored before the check (e.g. the import that dropped the times) are flagged."""
    old = TimeRule(
        name=f"Imported default {uuid4().hex[:6]}",
        country="AE",
        scope_type="COMPANY",
        start_date=date(2030, 1, 1),
        break_minutes=30,
        worksite_links=[],
    )
    db_session.add(old)
    await db_session.flush()
    read = TimeRuleRead.model_validate(old)
    assert read.is_default is True
    assert read.missing_default_times == [
        "accommodation_start",
        "first_site_start",
        "last_site_end",
        "accommodation_end",
    ]
    # Editing it without completing it is refused too.
    with pytest.raises(AppError) as exc:
        await SettingsService.update_time_rule(
            db_session,
            old,
            TimeRuleUpdate.model_validate({"version": old.version, "notes": "still incomplete"}),
            None,
        )
    assert exc.value.code == "DEFAULT_RULE_INCOMPLETE"
    await db_session.rollback()


# --- import -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_import_refuses_incomplete_default_rule() -> None:
    from httpx import ASGITransport, AsyncClient

    from fw.core.db import async_session_factory
    from fw.main import create_app
    from tests.test_batch6_features import get_admin_user_and_token

    async with async_session_factory() as session:
        _, token = await get_admin_user_and_token(session)
    wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
    ws = wb["Time_Rules"]
    header_row = next(r for r in range(1, 10) if any(c.value == "rule_name" for c in ws[r]))
    col: dict[str, int] = {str(c.value): int(c.column or 0) for c in ws[header_row] if c.value}
    for r in range(header_row + 1, ws.max_row + 1):
        for c in ws[r]:
            c.value = None
    row = header_row + 1
    for key, value in {
        "rule_name": f"Default {uuid4().hex[:6]}",
        "country": "AE",
        "level": "COMPANY_DEFAULT",
        "start_date": "2030-01-01",
        "first_site_start": "07:00",
        "break_minutes": 30,
    }.items():
        ws.cell(row=row, column=col[key], value=value)
    buf = io.BytesIO()
    wb.save(buf)

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/imports?sheets=Time_Rules",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("tr.xlsx", buf.getvalue(), "application/octet-stream")},
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["can_commit"] is False
        prev = await client.get(
            f"/api/v1/imports/{resp.json()['batch_id']}/preview?sheet=Time_Rules",
            headers={"Authorization": f"Bearer {token}"},
        )
        (bad,) = [r for r in prev.json()["rows"] if "DEFAULT_RULE_INCOMPLETE" in r["codes"]]
        assert bad["status"] == "ERROR"


# --- attendance records the source of each planned point -----------------------------------


async def test_calculation_records_which_rule_supplied_each_point(db_session) -> None:
    today = site_today("AE")
    item = await _item(db_session)
    emp = await _employee(db_session, _not_on(today))
    await db_session.commit()
    rule = TimeRule(
        name=f"Personal {uuid4().hex[:6]}",
        country="AE",
        scope_type="EMPLOYEE",
        scope_employee_id=emp.id,
        start_date=today,
        last_site_end=time(14, 15),
        break_minutes=0,
    )
    db_session.add(rule)
    await db_session.commit()
    await _plan(db_session, emp, item, today)

    record = await AttendanceService.recalculate_day(db_session, emp.id, today)
    await db_session.commit()
    assert record is not None
    calc = (await _calcs(db_session, record))[-1]
    assert calc.planned_last_site_end == time(14, 15)
    assert calc.planned_break_minutes == 0
    sources = calc.inputs_snapshot["planned_sources"]
    assert sources["last_site_end"] == {
        "kind": "TIME_RULE",
        "label": rule.name,
        "rule_id": str(rule.id),
        "scope_type": "EMPLOYEE",
        "level": "EMPLOYEE",
        "level_label": "Employee",
    }
    assert sources["break_minutes"]["label"] == rule.name
    assert sources["first_site_start"]["kind"] in ("TIME_RULE", "COMPANY_DEFAULT")
    assert sources["first_site_start"]["label"] != rule.name
    # The rule is the test's own; leave other tests a clean rule table.
    rule_row = (
        await db_session.execute(select(TimeRule).where(TimeRule.id == rule.id))
    ).scalar_one()
    rule_row.is_active = False
    await db_session.commit()
