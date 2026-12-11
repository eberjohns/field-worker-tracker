"""Day close waits ``day_close_delay_minutes`` after each country's midnight (owner, 11 Dec 2026).

Until the wait is over, the day that just ended stays open, so a phone can upload the evening
(a night shift running past midnight) before planned days with no attendance become ABSENT.
Each country waits after its own midnight, with its own value; pending visits are unchanged.
"""

import io
from datetime import UTC, date, datetime, timedelta
from typing import Any

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from fw.core.clock import FrozenClock, SystemClock, set_system_clock
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.imports import generate_import_template_bytes
from fw.modules.imports.service import ImportService
from fw.modules.settings.models import CompanySettingValue
from fw.modules.tasks import ScheduledJobRun
from fw.rules.attendance.day_close import (
    last_closable_day,
    parse_day_close_delay,
)
from fw.worker import WorkerScheduler
from tests.test_batch6_features import db_required, get_admin_user_and_token

D = date(2031, 2, 2)


def _utc(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)


def test_the_value_is_whole_minutes_from_0_to_720() -> None:
    for ok, want in ((0, 0), (120, 120), ("90", 90), (" 45 ", 45), (720, 720), (60.0, 60)):
        assert parse_day_close_delay(ok) == want
    for bad in (-1, 721, "abc", "", True, 1.5, None, [120]):
        with pytest.raises(ValueError):
            parse_day_close_delay(bad)


def test_yesterday_is_closable_once_the_wait_is_over() -> None:
    def local(hour: int, minute: int) -> datetime:  # a local time on 3 Feb
        return datetime(2031, 2, 3, hour, minute)

    assert last_closable_day(local(1, 59), 120) == date(2031, 2, 1)
    assert last_closable_day(local(2, 0), 120) == D
    assert last_closable_day(local(0, 0), 0) == D
    assert last_closable_day(local(11, 59), 720) == date(2031, 2, 1)
    assert last_closable_day(local(12, 0), 720) == D


def _covered(day: date) -> dict[str, ScheduledJobRun]:
    """Every country's day close and pending visits have covered ``day``."""
    runs: dict[str, ScheduledJobRun] = {}
    for c in ("AE", "SA"):
        for name in (f"day_close_{c}", f"pending_visits_{c}"):
            runs[name] = ScheduledJobRun(job_name=name, last_covered_date=day)
    return runs


def test_each_country_waits_after_its_own_midnight() -> None:
    runs = _covered(D - timedelta(days=1))  # 1 Feb done; 2 Feb ended at each midnight
    try:
        # 22:30 UTC on 2 Feb: 02:30 on the 3rd in Dubai, 01:30 in Riyadh.
        set_system_clock(FrozenClock(_utc(D, 22, 30)))
        due = WorkerScheduler.due_jobs(runs, "AE", {"AE": 120, "SA": 120})
        assert due["day_close_AE"] == [D]
        assert "day_close_SA" not in due  # Riyadh's wait ends at 02:00
        # Pending visits don't wait.
        assert due["pending_visits_AE"] == [D] and due["pending_visits_SA"] == [D]

        # Riyadh's own, shorter value closes it now.
        due = WorkerScheduler.due_jobs(runs, "AE", {"AE": 120, "SA": 90})
        assert due["day_close_SA"] == [D]
        # 0: at midnight, as before the setting was used.
        set_system_clock(FrozenClock(_utc(D, 20, 1)))  # 00:01 in Dubai
        assert WorkerScheduler.due_jobs(runs, "AE", {"AE": 0})["day_close_AE"] == [D]
        assert "day_close_AE" not in WorkerScheduler.due_jobs(runs, "AE", {"AE": 120})
        # A country not given waits the default (120).
        set_system_clock(FrozenClock(_utc(D, 21, 59)))  # 01:59 in Dubai
        assert "day_close_AE" not in WorkerScheduler.due_jobs(runs, "AE")
        set_system_clock(FrozenClock(_utc(D, 22, 0)))  # 02:00 in Dubai
        assert WorkerScheduler.due_jobs(runs, "AE")["day_close_AE"] == [D]
    finally:
        set_system_clock(SystemClock())


@pytest.mark.asyncio
@db_required
async def test_the_setting_decides_and_a_bad_value_is_refused() -> None:
    async with async_session_factory() as session:
        _, token = await get_admin_user_and_token(session)
    admin = {"Authorization": f"Bearer {token}"}
    eff = "2031-01-01"  # far ahead: only this test's frozen clock reads it
    try:
        async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
            for bad in (721, -5, "two hours", 1.5):
                r = await c.put(
                    "/api/v1/settings/day_close_delay_minutes",
                    headers=admin,
                    json={"value": bad, "country": "SA", "effective_from": eff},
                )
                assert (r.status_code, r.json()["code"]) == (422, "INVALID_SETTING_VALUE"), bad
            r = await c.put(
                "/api/v1/settings/day_close_delay_minutes",
                headers=admin,
                json={"value": "90", "country": "SA", "effective_from": eff},
            )
            assert r.status_code == 200, r.text
            assert r.json()["value"] == 90

        set_system_clock(FrozenClock(_utc(D, 10, 0)))
        delays = await WorkerScheduler.load_day_close_delays()
        assert delays["SA"] == 90  # Saudi Arabia's own value
        assert delays["AE"] == 120  # the global one

        # The worker uses them: the UAE waits 120 minutes, Saudi Arabia 90.
        runs = _covered(D - timedelta(days=1))
        set_system_clock(FrozenClock(_utc(D, 22, 15)))  # Riyadh 01:15, Dubai 02:15
        due = WorkerScheduler.due_jobs(runs, "AE", await WorkerScheduler.load_day_close_delays())
        assert due["day_close_AE"] == [D]  # 120 min: over at 02:00
        assert "day_close_SA" not in due  # 90 min: over at 01:30
        set_system_clock(FrozenClock(_utc(D, 22, 30)))  # Riyadh 01:30
        due = WorkerScheduler.due_jobs(runs, "AE", await WorkerScheduler.load_day_close_delays())
        assert due["day_close_SA"] == [D]
    finally:
        set_system_clock(SystemClock())
        async with async_session_factory() as session:
            await session.execute(
                delete(CompanySettingValue).where(
                    CompanySettingValue.setting_key == "day_close_delay_minutes",
                    CompanySettingValue.effective_from == date(2031, 1, 1),
                )
            )
            await session.commit()


def _settings_workbook(rows: list[dict[str, str]]) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
    ws = wb["Company_Settings"]
    headers = {ws.cell(4, c).value: c for c in range(2, ws.max_column + 1)}
    for r in range(5, ws.max_row + 1):
        ws.cell(r, 1, value="#")
    for i, values in enumerate(rows):
        for col in range(1, ws.max_column + 1):
            ws.cell(5 + i, col).value = None
        for key, val in values.items():
            ws.cell(5 + i, headers[key], value=val)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


@pytest.mark.asyncio
@db_required
async def test_the_import_refuses_a_bad_value() -> None:
    def row(value: str, eff: str) -> dict[str, Any]:
        return {
            "setting_key": "day_close_delay_minutes",
            "value": value,
            "unit": "min",
            "country": "SA",
            "effective_from": eff,
        }

    content = _settings_workbook([row("1000", "2031-03-01"), row("90", "2031-04-01")])
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        prev = await ImportService.parse_and_preview(
            session, content, "settings.xlsx", admin.id, selected_sheets=["Company_Settings"]
        )
        await session.commit()
    rows = sorted(
        (r for r in prev.rows if r.sheet == "Company_Settings"), key=lambda r: r.row_number
    )
    assert rows[0].status == "ERROR" and "INVALID_SETTING_VALUE" in rows[0].codes
    assert "INVALID_SETTING_VALUE" not in rows[1].codes
