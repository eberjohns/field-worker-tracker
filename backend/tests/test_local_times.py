"""Times of an employee's day in their own country time (client feedback, 11 Dec 2026).

The database keeps instants (UTC). The attendance API names the employee's zone, and the daily
attendance, site visits and employee movement reports print each row in its employee's local
time with a Time Zone column. Reports run for all countries unless one is chosen; a money report
always has one country (its currency).
"""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import local_clock, zone_city
from fw.main import app
from fw.modules.attendance import AttendanceCalculation, AttendanceRecord, SiteVisit
from fw.modules.attendance.models import TrackingGap
from fw.modules.events import MobileEventLog
from fw.modules.org.models import RegisteredDevice
from fw.modules.reports.registry import get_report_definition
from fw.modules.reports.schemas import ReportFilterParams
from fw.modules.reports.service import with_report_country
from tests.test_payroll_api import _create_test_employee, _create_test_user

DAY = date(2026, 12, 7)
# 04:00 UTC is 07:00 in Riyadh (UTC+3) and 08:00 in Dubai (UTC+4).
AT = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)


def test_local_clock_and_zone_city() -> None:
    assert local_clock(AT, "SA") == "07:00"
    assert local_clock(AT, "AE") == "08:00"
    assert local_clock(AT, "SA", "%H:%M:%S") == "07:00:00"
    assert local_clock(None, "SA") is None
    assert zone_city("SA") == "Riyadh"
    assert zone_city("AE") == "Dubai"
    assert zone_city(None) == "Dubai"  # the default country's


def test_money_reports_keep_one_country() -> None:
    none = ReportFilterParams()
    assert none.country is None  # all countries by default
    assert with_report_country(get_report_definition("daily-attendance"), none).country is None
    for key in ("payroll", "provisions-staff-cost", "job-costing"):
        assert with_report_country(get_report_definition(key), none).country == "AE"
    sa = ReportFilterParams(country="SA")
    assert with_report_country(get_report_definition("payroll"), sa).country == "SA"


async def _day(session: AsyncSession, country: str) -> tuple[str, str]:
    """An employee with one recorded day: site 04:00-12:00 UTC and a 30-minute gap at 08:00 UTC."""
    tally = f"LT{country}{uuid4().hex[:5]}"
    emp = await _create_test_employee(session, tally, f"Local {country}", country=country)
    dev = RegisteredDevice(
        employee_id=emp.id,
        device_identifier=f"d{uuid4().hex[:8]}",
        platform="ANDROID",
        is_active=True,
    )
    session.add(dev)
    await session.flush()
    entry, off = uuid4(), uuid4()
    session.add_all(
        [
            MobileEventLog(
                event_id=entry,
                employee_id=emp.id,
                device_id=dev.id,
                event_type="ENTRY",
                event_timestamp_utc=AT,
            ),
            MobileEventLog(
                event_id=off,
                employee_id=emp.id,
                device_id=dev.id,
                event_type="LOCATION_DISABLED",
                event_timestamp_utc=AT + timedelta(hours=4),
            ),
        ]
    )
    await session.flush()
    rec = AttendanceRecord(employee_id=emp.id, work_date=DAY, review_status="AUTO")
    session.add(rec)
    await session.flush()
    calc = AttendanceCalculation(
        attendance_record_id=rec.id,
        version_no=1,
        input_hash=uuid4().hex,
        review_reasons=[],
        flags=[],
        first_site_entry_at=AT,
        last_site_exit_at=AT + timedelta(hours=8),
        business_status="PRESENT",
    )
    session.add(calc)
    await session.flush()
    rec.current_calculation_id = calc.id
    session.add_all(
        [
            SiteVisit(
                employee_id=emp.id,
                work_date=DAY,
                place_type="SITE",
                entry_event_id=entry,
                entry_at=AT,
                exit_at=AT + timedelta(hours=8),
                last_inside_at=AT + timedelta(hours=8),
                counts_as_completed=True,
                duration_minutes=480,
            ),
            TrackingGap(
                employee_id=emp.id,
                work_date=DAY,
                disabled_event_id=off,
                started_at=AT + timedelta(hours=4),
                ended_at=AT + timedelta(hours=4, minutes=30),
                duration_minutes=30,
            ),
        ]
    )
    await session.commit()
    return tally, str(rec.id)


@pytest.mark.asyncio
async def test_attendance_and_reports_use_the_employees_own_time(db_session: AsyncSession) -> None:
    session = db_session
    sa_tally, sa_rec = await _day(session, "SA")
    ae_tally, ae_rec = await _day(session, "AE")
    _, token = await _create_test_user(session, None, "ADMIN")
    h = {"Authorization": f"Bearer {token}"}
    day = {"date_from": str(DAY), "date_to": str(DAY), "page_size": 1000}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        # The API names each employee's zone; the web shows every time in it.
        for rec_id, country, zone in ((sa_rec, "SA", "Asia/Riyadh"), (ae_rec, "AE", "Asia/Dubai")):
            r = await c.get(f"/api/v1/attendance/{rec_id}", headers=h)
            assert r.status_code == 200, r.text
            assert (r.json()["employee_country"], r.json()["time_zone"]) == (country, zone)
            t = await c.get(f"/api/v1/attendance/{rec_id}/timeline", headers=h)
            assert t.json()["time_zone"] == zone

        # Daily attendance: all countries by default, each row in its own local time.
        rows = (await c.get("/api/v1/reports/daily-attendance", headers=h, params=day)).json()[
            "data"
        ]
        mine = {r["worker_id"]: r for r in rows if r["worker_id"] in (sa_tally, ae_tally)}
        assert mine[sa_tally]["actual_first_site"] == "07:00"
        assert mine[sa_tally]["actual_last_site"] == "15:00"
        assert mine[sa_tally]["time_zone"] == "Riyadh"
        assert mine[ae_tally]["actual_first_site"] == "08:00"
        assert mine[ae_tally]["time_zone"] == "Dubai"
        # One country when chosen.
        only_sa = (
            await c.get(
                "/api/v1/reports/daily-attendance", headers=h, params={**day, "country": "SA"}
            )
        ).json()["data"]
        tallies = {r["worker_id"] for r in only_sa}
        assert sa_tally in tallies and ae_tally not in tallies

        # Site visits.
        rows = (await c.get("/api/v1/reports/site-visits", headers=h, params=day)).json()["data"]
        mine = {r["worker_id"]: r for r in rows if r["worker_id"] in (sa_tally, ae_tally)}
        assert (mine[sa_tally]["entry_time"], mine[sa_tally]["exit_time"]) == (
            "07:00:00",
            "15:00:00",
        )
        assert (mine[ae_tally]["entry_time"], mine[ae_tally]["time_zone"]) == ("08:00:00", "Dubai")
        only_sa = (
            await c.get("/api/v1/reports/site-visits", headers=h, params={**day, "country": "SA"})
        ).json()["data"]
        assert ae_tally not in {r["worker_id"] for r in only_sa}

        # Employee movement: the visit and the gap (its own start and end, not when it was saved).
        rows = (await c.get("/api/v1/reports/employee-movement", headers=h, params=day)).json()[
            "data"
        ]
        sa_rows = [r for r in rows if r["worker_id"] == sa_tally]
        site = next(r for r in sa_rows if r["segment_type"] == "SITE")
        gap = next(r for r in sa_rows if r["segment_type"] == "TRACKING_GAP")
        assert (site["start_time"], site["end_time"], site["time_zone"]) == (
            "07:00:00",
            "15:00:00",
            "Riyadh",
        )
        assert (gap["start_time"], gap["end_time"], gap["duration_minutes"]) == (
            "11:00:00",
            "11:30:00",
            30,
        )
        ae_site = next(
            r for r in rows if r["worker_id"] == ae_tally and r["segment_type"] == "SITE"
        )
        assert ae_site["start_time"] == "08:00:00"
