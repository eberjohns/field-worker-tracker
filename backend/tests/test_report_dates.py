"""Report dates: a clear 422, never a 500 (client feedback, 22 Dec 2026).

The client's Daily Attendance Excel download answered "An unexpected error occurred". An export
with a date it couldn't read failed inside the job as a 500 (every date report, every format).
Now: an unreadable date, From after To, more than 366 days, or (for attendance history) a From
date after today answers 422 with a message the Reports page shows. Valid dates with no data
(before any data, today before day close) still give a file.
"""

from datetime import date, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.identity import AuthService
from fw.modules.reports.checks import report_today
from fw.modules.reports.models import ReportExport
from fw.modules.reports.registry import FUTURE_DATE_REPORT_KEYS, REPORTS_REGISTRY
from tests.system_admin import get_or_create_system_admin
from tests.test_batch6_features import db_required

pytestmark = [db_required, pytest.mark.asyncio]

DATE_REPORTS = [k for k, s in REPORTS_REGISTRY.items() if "date_from" in s.filter_schema]


async def _client_headers() -> dict[str, str]:
    async with async_session_factory() as s:
        admin = await get_or_create_system_admin(s)
        await s.commit()
        return {"Authorization": f"Bearer {AuthService.create_access_token(admin)}"}


async def _exports() -> int:
    async with async_session_factory() as s:
        return (await s.execute(select(func.count()).select_from(ReportExport))).scalar_one()


def _app() -> AsyncClient:
    transport = ASGITransport(app=create_app(), raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test")


async def test_daily_attendance_every_format_with_edge_dates() -> None:
    """The owner's list: before any data, today before day close, no attendance: a file each."""
    h = await _client_headers()
    today = report_today(None)
    ok_ranges = {
        "before any data": (date(2001, 1, 1), date(2001, 1, 31)),
        "today": (today, today),
        "starts today, ends next week": (today, today + timedelta(days=7)),
    }
    async with _app() as c:
        for name, (d_from, d_to) in ok_ranges.items():
            params = {"date_from": d_from.isoformat(), "date_to": d_to.isoformat()}
            res = await c.get("/api/v1/reports/daily-attendance", headers=h, params=params)
            assert res.status_code == 200, (name, res.text)
            for fmt in ("xlsx", "csv", "pdf"):
                res = await c.post(
                    "/api/v1/reports/daily-attendance/export",
                    headers=h,
                    json={"format": fmt, "params": params},
                )
                assert res.status_code == 202, (name, fmt, res.text)
                assert res.json()["status"] == "COMPLETED"


@pytest.mark.parametrize("key", DATE_REPORTS)
async def test_bad_dates_are_a_clear_422_on_every_date_report(key: str) -> None:
    h = await _client_headers()
    today = report_today(None)
    spec = REPORTS_REGISTRY[key]
    bad = {
        "unreadable": (
            {"date_from": "31/12/2026", "date_to": "x"},
            "From date: enter a valid date",
        ),
        "reversed": (
            {"date_from": today.isoformat(), "date_to": (today - timedelta(days=3)).isoformat()},
            "is after the To date",
        ),
        "too long": (
            {"date_from": "2020-01-01", "date_to": "2026-01-01"},
            "Choose at most 366 days",
        ),
    }
    future = {
        "date_from": (today + timedelta(days=30)).isoformat(),
        "date_to": (today + timedelta(days=31)).isoformat(),
    }
    if key not in FUTURE_DATE_REPORT_KEYS:
        bad["future"] = (future, "There is no attendance yet")

    before = await _exports()
    async with _app() as c:
        for name, (params, words) in bad.items():
            for fmt in spec.supported_formats:
                res = await c.post(
                    f"/api/v1/reports/{key}/export",
                    headers=h,
                    json={"format": fmt, "params": params},
                )
                assert res.status_code == 422, (name, fmt, res.text)
                body = res.json()
                assert body["code"] == "INVALID_REPORT_FILTERS", body
                assert words in body["detail"], body
                assert body["invalid_params"][0]["field"] in ("date_from", "date_to"), body
            res = await c.get(f"/api/v1/reports/{key}", headers=h, params=params)
            assert res.status_code == 422, (name, res.text)
        if key in FUTURE_DATE_REPORT_KEYS:
            # The plan's reports may look ahead.
            res = await c.get(f"/api/v1/reports/{key}", headers=h, params=future)
            assert res.status_code == 200, res.text
    # A refused export leaves no FAILED job behind.
    assert await _exports() == before


async def test_bad_month_is_a_422() -> None:
    h = await _client_headers()
    async with _app() as c:
        res = await c.post(
            "/api/v1/reports/monthly-attendance/export",
            headers=h,
            json={"format": "xlsx", "params": {"year": 2026, "month": 13}},
        )
    assert res.status_code == 422, res.text
    assert res.json()["code"] == "INVALID_REPORT_FILTERS"
    assert res.json()["detail"].startswith("Month:")


async def test_monthly_reports_ignore_the_page_dates() -> None:
    """The Reports page always sends its date range; a monthly report doesn't use it."""
    h = await _client_headers()
    today = report_today(None)
    params = {
        "year": today.year,
        "month": today.month,
        "date_from": (today + timedelta(days=5)).isoformat(),
        "date_to": today.isoformat(),
    }
    async with _app() as c:
        res = await c.get("/api/v1/reports/monthly-attendance", headers=h, params=params)
    assert res.status_code == 200, res.text
