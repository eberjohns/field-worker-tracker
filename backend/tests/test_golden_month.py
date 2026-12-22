"""The golden month: one whole payroll month driven through the real API (plan item 0.3,
owner, 22 Dec 2026).

One country (Saudi Arabia), one worksite, one camp, one supervisor, one driver and four workers,
in August 2026 (31 days; 1 August is a Saturday; the weekly off is Friday: 7, 14, 21 and 28).
Every step goes through the HTTP API, as the web and the phones use it:
  setup (Admin) -> phones sign in, change the password, accept the notice -> phone events, day by
  day -> day close (the scheduler's own job, as the worker process runs it) -> approvals ->
  payroll draft -> a change (a short day approved) -> the draft is refused as out of date ->
  re-run -> approve -> the worker's payslip -> every report in every format.
The application clock is pinned to each moment (``tests.clock_helpers``), so the phones' upload
checks and the day close see the dates they would see in production.

The test database is shared with the other tests: every assertion is about this test's own
people, worksite and dates. Nothing else uses Saudi Arabia in August 2026.

Hand-worked expectations
========================
Settings (seeded): OT divisor 208, OT1 x1.25, OT2 x1.50; provisions visa 132 + air ticket 65 +
uniform 30 + accommodation 550 + medical 65 = 842.00; HR overhead 5 %; grace 10 min; deductible
shortfall in whole 15-minute blocks.
Time rule (Worksites, this site, August): camp 05:00, first site 06:00, break 60, last site
15:00, camp 16:00 -> a planned worked day of 8 h; a driver's planned day is camp to camp minus
the break = 10 h (DEC-76).
A normal day (local time): camp exit 05:30, site entry 06:00, site exit 15:00, camp return 15:30
-> 9 h at the site - 1 h break = 480 min worked; 8 h assigned -> variation 0, no review (AUTO).
A driver's normal day: camp exit 05:00 ... camp return 16:00 -> 11 h - 1 h = 600 min = the plan.

Holiday: Thursday 20 August (created through the API). Only W3 is planned on it.

| Who | Days | Special days | Salary (basic + special + housing) | Std h |
|---|---|---|---|---|
| W1 joiner | joins Mon 17 Aug; planned 17-31 except Fri and the holiday: 12 days | Tue 25: no events -> day close ABSENT, approved: 480 min deducted | 2,080 + 520 + 500 | 8 |
| W2 leaver | last working day Wed 12 Aug; planned 1-12 except Fri 7: 11 days | - | 2,080 + 520 + 500 | 8 |
| W3 | planned every day except Fridays: 27 days | Thu 20 (holiday) worked 8 h -> OT2 480, approved; Wed 26 worked 06:00-17:00 -> 600 min, OT1 120, left unapproved | 4,160 | 8 |
| W4 | planned every day except Fridays and the holiday: 26 days | Tue 11 left the site at 13:00 -> 360 min, shortfall 120 (beyond grace), approved only after the first draft | 2,080 + 520 + 500 | 8 |
| Driver | as W4: 26 days | - | 3,120 | 10 |
| Supervisor | not planned, no phone events (not tracked) | - | 6,240 | 8 |

Money (SAR), half-up to the cent at each step as the code does (06 §3, DEC-90):
- W1, 15 of 31 days employed (17-31): salary 3,100 x 15/31 = 1,500.00. Absence 8 h x (2,080/208 =
  10.00) = 80.00 -> gross = net 1,420.00. Gratuity 2,080/365x30 = 170.96 -> x15/31 = 82.72; leave
  salary 2,080/12 = 173.33 -> 83.87; provisions 842 x 15/31 = 407.42 -> 574.01. Staff cost
  1,994.01; HR OH 99.70; final 2,093.71.
- W2, 12 of 31 days (1-12): salary 1,200.00 = gross. Gratuity 170.96 x 12/31 = 66.18; leave
  173.33 x 12/31 = 67.10; provisions 842 x 12/31 = 325.94 -> 459.22. Staff cost 1,659.22; HR OH
  82.96; final 1,742.18.
- W3: salary 4,160.00; OT2 8 h x (4,160/208 x 1.5 = 30.00) = 240.00; the 2 h OT1 on the 26th is
  not approved, so not paid -> gross 4,400.00. Gratuity 341.92; leave 346.67; provisions 842 ->
  1,530.59. Staff cost 5,930.59; HR OH 296.53; final 6,227.12.
- W4, first draft (short day still in review, not deducted): gross 3,100.00; provisions 842 +
  170.96 + 173.33 = 1,186.29; staff cost 4,286.29; HR OH 214.31; final 4,500.60.
  After the short day is approved and the draft re-run: 2 h x 10.00 = 20.00 deducted -> gross
  3,080.00; staff cost 4,266.29; HR OH 213.31; final 4,479.60.
- Driver: salary 3,120.00 = gross. Gratuity 3,120/365x30 = 256.44; leave 260.00 -> 1,358.44.
  Staff cost 4,478.44; HR OH 223.92; final 4,702.36.
- Supervisor: salary 6,240.00 = gross. Gratuity 512.88; leave 520.00 -> 1,874.88. Staff cost
  8,114.88; HR OH 405.74; final 8,520.62.
"""

from __future__ import annotations

import asyncio
import csv
import io
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.main import app
from fw.modules.identity import AuthService
from fw.modules.reports.registry import REPORTS_REGISTRY
from fw.modules.tasks import ScheduledJobRun
from fw.worker import WorkerScheduler
from tests.clock_helpers import pinned_clock
from tests.conftest import db_required
from tests.default_password_helpers import TEST_DEFAULT_PASSWORD, ensure_test_default
from tests.ids import unique_job_number
from tests.system_admin import get_or_create_system_admin

pytestmark = [db_required, pytest.mark.asyncio]

COUNTRY = "SA"
UTC_OFFSET = timedelta(hours=3)  # Asia/Riyadh, no daylight saving
MONTH_START = date(2026, 8, 1)
MONTH_END = date(2026, 8, 31)
HOLIDAY = date(2026, 8, 20)
ADMIN_PASSWORD = "ChangeMe123!"  # the shared system Admin's password (tests/system_admin.py)
PHONE_PASSWORD = "Golden-Phone-1"

# Site and camp: small squares near Riyadh, inside Saudi Arabia's map area.
SITE_IN = (24.705, 46.705)  # (lat, lng)
SITE_OUT = (24.705, 46.720)
CAMP_IN = (24.805, 46.805)
CAMP_OUT = (24.805, 46.820)


def _square(lng: float, lat: float) -> dict[str, Any]:
    ring = [[lng, lat], [lng + 0.01, lat], [lng + 0.01, lat + 0.01], [lng, lat + 0.01], [lng, lat]]
    return {"type": "Polygon", "coordinates": [ring]}


def _days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def _working(first: date, last: date, *, holiday: bool) -> list[date]:
    """Days from first to last except Fridays (the weekly off), and the holiday unless asked."""
    return [d for d in _days(first, last) if d.weekday() != 4 and (holiday or d != HOLIDAY)]


def _utc(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm), tzinfo=UTC) - UTC_OFFSET


# --- The people ---------------------------------------------------------------------------


@dataclass
class Person:
    key: str
    role: str
    basic: str
    special: str = "0"
    housing: str = "0"
    standard_hours: int = 8
    is_driver: bool = False
    join_date: date | None = None
    planned: list[date] = field(default_factory=list)
    # day -> (site exit, camp return) for a non-standard day; None = no events at all.
    special_days: dict[date, tuple[time, time] | None] = field(default_factory=dict)
    id: str = ""
    tally: str = ""
    token: str = ""


W1_ABSENT = date(2026, 8, 25)
W3_OVERTIME = date(2026, 8, 26)
W4_SHORT = date(2026, 8, 11)
W2_LAST_DAY = date(2026, 8, 12)
W1_JOINS = date(2026, 8, 17)

PEOPLE = [
    Person(
        "W1",
        "WORKER",
        "2080",
        "520",
        "500",
        join_date=W1_JOINS,
        planned=_working(W1_JOINS, MONTH_END, holiday=False),
        special_days={W1_ABSENT: None},
    ),
    Person(
        "W2",
        "WORKER",
        "2080",
        "520",
        "500",
        planned=_working(MONTH_START, W2_LAST_DAY, holiday=False),
    ),
    Person(
        "W3",
        "WORKER",
        "4160",
        planned=_working(MONTH_START, MONTH_END, holiday=True),
        special_days={W3_OVERTIME: (time(17, 0), time(17, 30))},
    ),
    Person(
        "W4",
        "WORKER",
        "2080",
        "520",
        "500",
        planned=_working(MONTH_START, MONTH_END, holiday=False),
        special_days={W4_SHORT: (time(13, 0), time(13, 30))},
    ),
    Person(
        "DRV",
        "WORKER",
        "3120",
        standard_hours=10,
        is_driver=True,
        planned=_working(MONTH_START, MONTH_END, holiday=False),
    ),
    Person("SUP", "SUPERVISOR", "6240"),
]
BY_KEY = {p.key: p for p in PEOPLE}

# The hand-worked payroll records (module docstring). Keys are PayrollRecordRead fields.
EXPECTED_FINAL: dict[str, dict[str, str]] = {
    "W1": {
        "salary_portion": "1500.00",
        "ot1_hours": "0",
        "ot2_hours": "0",
        "missed_hours": "8.00",
        "missed_hours_deduction": "80.00",
        "ot1_amount": "0.00",
        "ot2_amount": "0.00",
        "gross_pay": "1420.00",
        "net_pay": "1420.00",
        "gratuity": "82.72",
        "leave_salary": "83.87",
        "per_month_provision": "574.01",
        "total_staff_cost": "1994.01",
        "hr_oh_amount": "99.70",
        "final_total_staff_cost": "2093.71",
    },
    "W2": {
        "salary_portion": "1200.00",
        "missed_hours_deduction": "0.00",
        "ot1_amount": "0.00",
        "ot2_amount": "0.00",
        "gross_pay": "1200.00",
        "net_pay": "1200.00",
        "gratuity": "66.18",
        "leave_salary": "67.10",
        "per_month_provision": "459.22",
        "total_staff_cost": "1659.22",
        "hr_oh_amount": "82.96",
        "final_total_staff_cost": "1742.18",
    },
    "W3": {
        "salary_portion": "4160.00",
        "ot1_hours": "0",
        "ot2_hours": "8.00",
        "ot2_rate": "30.00",
        "ot1_amount": "0.00",
        "ot2_amount": "240.00",
        "missed_hours_deduction": "0.00",
        "gross_pay": "4400.00",
        "net_pay": "4400.00",
        "gratuity": "341.92",
        "leave_salary": "346.67",
        "per_month_provision": "1530.59",
        "total_staff_cost": "5930.59",
        "hr_oh_amount": "296.53",
        "final_total_staff_cost": "6227.12",
    },
    "W4": {
        "salary_portion": "3100.00",
        "shortfall_hours": "2.00",
        "missed_hours": "2.00",
        "missed_hours_deduction": "20.00",
        "gross_pay": "3080.00",
        "net_pay": "3080.00",
        "gratuity": "170.96",
        "leave_salary": "173.33",
        "per_month_provision": "1186.29",
        "total_staff_cost": "4266.29",
        "hr_oh_amount": "213.31",
        "final_total_staff_cost": "4479.60",
    },
    "DRV": {
        "salary_portion": "3120.00",
        "ot1_amount": "0.00",
        "ot2_amount": "0.00",
        "missed_hours_deduction": "0.00",
        "gross_pay": "3120.00",
        "net_pay": "3120.00",
        "gratuity": "256.44",
        "leave_salary": "260.00",
        "per_month_provision": "1358.44",
        "total_staff_cost": "4478.44",
        "hr_oh_amount": "223.92",
        "final_total_staff_cost": "4702.36",
    },
    "SUP": {
        "salary_portion": "6240.00",
        "missed_hours_deduction": "0.00",
        "gross_pay": "6240.00",
        "net_pay": "6240.00",
        "gratuity": "512.88",
        "leave_salary": "520.00",
        "per_month_provision": "1874.88",
        "total_staff_cost": "8114.88",
        "hr_oh_amount": "405.74",
        "final_total_staff_cost": "8520.62",
    },
}
# The first draft differs only for W4: the short day is still in review, so not deducted.
EXPECTED_FIRST_DRAFT_W4 = {
    "missed_hours_deduction": "0.00",
    "gross_pay": "3100.00",
    "net_pay": "3100.00",
    "total_staff_cost": "4286.29",
    "hr_oh_amount": "214.31",
    "final_total_staff_cost": "4500.60",
}

# The hand-worked attendance days (05 §6): (worked, variation, OT1, OT2, business status).
EXPECTED_DAYS: dict[tuple[str, date], tuple[int, int, int, int, str]] = {
    ("W2", date(2026, 8, 3)): (480, 0, 0, 0, "PRESENT"),  # a normal day
    ("DRV", date(2026, 8, 3)): (600, 0, 0, 0, "PRESENT"),  # a driver: camp to camp
    ("W3", HOLIDAY): (480, 480, 0, 480, "PRESENT"),  # holiday worked: all OT2, no requirement
    ("W3", W3_OVERTIME): (600, 120, 120, 0, "PRESENT"),  # 2 h beyond the standard day: OT1
    ("W4", W4_SHORT): (360, -120, 0, 0, "PRESENT"),  # left at 13:00: 2 h short
    ("W1", W1_ABSENT): (0, -480, 0, 0, "ABSENT"),  # no events: day close, the 8 h plan missed
}


# Days whose variation the Daily Attendance report shows differently from the engine (see
# _every_report). Release 1 empties this.
REPORT_VARIATION_KNOWN_WRONG = {("DRV", date(2026, 8, 3)), ("W3", HOLIDAY)}


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _ok(res: Any, status: int = 200) -> Any:
    assert res.status_code == status, f"{res.request.method} {res.request.url}: {res.text[:600]}"
    return res.json() if res.content and "json" in res.headers.get("content-type", "") else res


# --- The test -----------------------------------------------------------------------------


async def test_golden_month() -> None:
    async with async_session_factory() as session:
        admin_user = await get_or_create_system_admin(session, password=ADMIN_PASSWORD)
        await ensure_test_default(session)
        await session.commit()
        admin = _h(AuthService.create_access_token(admin_user))
        saved_runs = {
            r.job_name: r
            for r in (await session.execute(select(ScheduledJobRun))).scalars().all()
            if r.job_name == f"day_close_{COUNTRY}"
        }
        for r in saved_runs.values():
            session.expunge(r)

    tag = uuid4().hex[:6].upper()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            # Setup happens the day before the month starts.
            with pinned_clock(_utc(MONTH_START - timedelta(days=1), 12)):
                site, item_id, camp_id = await _setup(c, admin, tag)
                await _sign_in_phones(c)
            await _upload_the_month(c, camp_id, site)
            await _day_close_every_day()
            with pinned_clock(_utc(MONTH_END + timedelta(days=1), 12)):
                await _check_days(c, admin)
                await _decide_before_the_draft(c, admin)
                await _deactivate_the_leaver(c, admin)
            with pinned_clock(_utc(MONTH_END + timedelta(days=2), 9)):
                run_id = await _payroll(c, admin)
                await _payslip(c)
                known_wrong = await _every_report(c, admin, site, run_id)
    finally:
        await _restore_job_runs(saved_runs)
    assert item_id
    if known_wrong:
        # Everything else passed. Remove this when release 1 fixes the report's variation.
        pytest.xfail("Known bug, release 1: Daily Attendance variation; " + "; ".join(known_wrong))


async def _setup(c: AsyncClient, admin: dict[str, str], tag: str) -> tuple[str, str, str]:
    """Group, zone, camp, holiday, people, salaries, worksite with its job item and supervisor,
    time rule and the month's plan: all through the Admin API."""
    # Group codes are 3 digits (fw.rules.groups); take a free one.
    taken = {g["code"] for g in _ok(await c.get("/api/v1/groups", headers=admin))}
    code = next(f"{n:03d}" for n in range(999, 0, -1) if f"{n:03d}" not in taken)
    group = _ok(
        await c.post(
            "/api/v1/groups", headers=admin, json={"code": code, "name": f"Golden group {tag}"}
        ),
        201,
    )
    zone = _ok(
        await c.post(
            "/api/v1/zones", headers=admin, json={"code": f"GZ{tag}", "name": f"Golden zone {tag}"}
        ),
        201,
    )
    camp = _ok(
        await c.post(
            "/api/v1/accommodations",
            headers=admin,
            json={"accommodation_code": f"GC{tag}", "name": f"Golden camp {tag}"},
        ),
        201,
    )
    _ok(
        await c.put(
            f"/api/v1/accommodations/{camp['id']}/boundary",
            headers=admin,
            json={"boundary": _square(CAMP_IN[1] - 0.005, CAMP_IN[0] - 0.005)},
        ),
        204,
    )
    _ok(
        await c.post(
            "/api/v1/public-holidays",
            headers=admin,
            json={"holiday_date": str(HOLIDAY), "name": "Golden holiday", "country": COUNTRY},
        ),
        201,
    )

    for p in PEOPLE:
        p.tally = f"G{p.key}{tag}"
        body: dict[str, Any] = {
            "tally_id": p.tally,
            "name": f"Golden {p.key}",
            "role": p.role,
            "country": COUNTRY,
            "weekly_off_day": "FRIDAY",
            "is_driver": p.is_driver,
            "join_date": str(p.join_date or date(2026, 1, 1)),
        }
        if p.role == "WORKER":
            body["accommodation_id"] = camp["id"]
            body["staff_grade_description"] = "Gardener Helper"
            body["grade_code"] = "G1A"
        created = _ok(await c.post("/api/v1/employees", headers=admin, json=body), 201)
        p.id = created["id"] if "id" in created else created["employee"]["id"]
        _ok(
            await c.post(
                f"/api/v1/employees/{p.id}/salary",
                headers=admin,
                json={
                    "effective_from": "2026-01-01",
                    "standard_hours": p.standard_hours,
                    "basic_salary": p.basic,
                    "special_allowance": p.special,
                    "housing_transport_allowance": p.housing,
                },
            ),
            201,
        )
    sup = BY_KEY["SUP"]
    for p in PEOPLE:
        if p.role == "WORKER":
            _ok(
                await c.post(
                    f"/api/v1/employees/{p.id}/reporting-lines",
                    headers=admin,
                    json={"manager_id": sup.id, "relationship": "SUPERVISOR"},
                ),
                201,
            )

    ws = _ok(
        await c.post(
            "/api/v1/worksites",
            headers=admin,
            json={
                "job_number": unique_job_number("26A"),
                "job_name": f"Golden site {tag}",
                "group_id": group["id"],
                "zone_id": zone["id"],
                "country": COUNTRY,
                "start_date": "2026-01-01",
                "supervisor_ids": [sup.id],
                "job_items": [
                    {
                        "sub_item_code": "A",
                        "staff_grade_description": "Gardener Helper",
                        "planned_grade_code": "G1A",
                        "frequency_unit": "WEEK",
                        "occurrences_per_period": 6,
                        "period_interval": 1,
                        "weekday_pattern": ["SAT", "SUN", "MON", "TUE", "WED", "THU"],
                        "required_staff_count": 5,
                        "hours_per_occurrence_per_staff": 8,
                        "start_date": "2026-01-01",
                        "deployment_type": "PERMANENT",
                    }
                ],
            },
        ),
        201,
    )
    site_id = ws["id"]
    _ok(
        await c.put(
            f"/api/v1/worksites/{site_id}/boundary",
            headers=admin,
            json={"boundary": _square(SITE_IN[1] - 0.005, SITE_IN[0] - 0.005)},
        )
    )
    detail = _ok(await c.get(f"/api/v1/worksites/{site_id}", headers=admin))
    item_id = detail["job_items"][0]["id"] if "job_items" in detail else detail["items"][0]["id"]

    _ok(
        await c.post(
            "/api/v1/time-rules",
            headers=admin,
            json={
                "name": f"Golden site hours {tag}",
                "country": COUNTRY,
                "level": "WORKSITES",
                "worksite_ids": [site_id],
                "start_date": str(MONTH_START),
                "end_date": str(MONTH_END),
                "accommodation_start": "05:00",
                "first_site_start": "06:00",
                "break_minutes": 60,
                "last_site_end": "15:00",
                "accommodation_end": "16:00",
            },
        ),
        201,
    )

    for day in _days(MONTH_START, MONTH_END):
        ids = [p.id for p in PEOPLE if day in p.planned]
        if ids:
            _ok(
                await c.post(
                    "/api/v1/scheduled-work/batch",
                    headers=admin,
                    json={
                        "employee_ids": ids,
                        "job_item_id": item_id,
                        "work_date": str(day),
                        "assigned_hours": 8,
                        "acknowledge_warnings": True,
                    },
                ),
                201,
            )
    return site_id, item_id, camp["id"]


async def _sign_in_phones(c: AsyncClient) -> None:
    """Each worker signs in on their phone with the company default password, chooses their own,
    signs in again and accepts the location notice (handover-v2 §3)."""
    notice = (await c.get("/api/v1/mobile/policy/location")).json()
    for p in PEOPLE:
        if p.role != "WORKER":
            continue
        device = {"device_identifier": f"phone-{p.tally}", "platform": "ANDROID"}
        first = _ok(
            await c.post(
                "/api/v1/mobile/auth/login",
                json={"tally_id": p.tally, "password": TEST_DEFAULT_PASSWORD, "device": device},
            )
        )
        _ok(
            await c.post(
                "/api/v1/mobile/auth/change-password",
                headers=_h(first["access_token"]),
                json={"old_password": TEST_DEFAULT_PASSWORD, "new_password": PHONE_PASSWORD},
            )
        )
        again = _ok(
            await c.post(
                "/api/v1/mobile/auth/login",
                json={"tally_id": p.tally, "password": PHONE_PASSWORD, "device": device},
            )
        )
        p.token = again["access_token"]
        _ok(
            await c.post(
                "/api/v1/mobile/consent",
                headers=_h(p.token),
                json={
                    "policy_version": notice["version"],
                    "consented_at_utc": _utc(MONTH_START - timedelta(days=1), 12).isoformat(),
                },
            )
        )


def _event(kind: str, at: datetime, where: tuple[float, float], **ids: str) -> dict[str, Any]:
    return {
        "event_id": str(uuid4()),
        "event_type": kind,
        "event_timestamp_utc": at.isoformat(),
        "latitude": where[0],
        "longitude": where[1],
        "accuracy_meters": 10.0,
        **ids,
    }


async def _upload_the_month(c: AsyncClient, camp_id: str, site_id: str) -> None:
    """Each planned day, each phone uploads its day in the evening (the app clock at 20:00)."""
    for day in _days(MONTH_START, MONTH_END):
        uploaded_at = _utc(day, 20)
        with pinned_clock(uploaded_at):
            for p in PEOPLE:
                if day not in p.planned or p.role != "WORKER":
                    continue
                special = p.special_days.get(day, ())
                if special is None:
                    continue  # the phone sent nothing: day close will find the day
                site_exit, camp_return = special or (
                    (time(15, 0), time(16, 0)) if p.is_driver else (time(15, 0), time(15, 30))
                )
                camp_exit = time(5, 0) if p.is_driver else time(5, 30)
                events = [
                    _event(
                        "EXIT",
                        _utc(day, camp_exit.hour, camp_exit.minute),
                        CAMP_OUT,
                        accommodation_id=camp_id,
                    ),
                    _event("ENTRY", _utc(day, 6), SITE_IN, job_id=site_id),
                    _event("PING", _utc(day, 10), SITE_IN, job_id=site_id),
                    _event(
                        "EXIT",
                        _utc(day, site_exit.hour, site_exit.minute),
                        SITE_OUT,
                        job_id=site_id,
                    ),
                    _event(
                        "ENTRY",
                        _utc(day, camp_return.hour, camp_return.minute),
                        CAMP_IN,
                        accommodation_id=camp_id,
                    ),
                ]
                res = _ok(
                    await c.post(
                        "/api/v1/mobile/events/batch",
                        headers=_h(p.token),
                        json={
                            "batch_id": str(uuid4()),
                            "device_clock_utc": uploaded_at.isoformat(),
                            "events": events,
                        },
                    )
                )
                assert [r["status"] for r in res["results"]] == ["ACCEPTED"] * 5, res


async def _day_close_every_day() -> None:
    """The worker process's day close for each site day, run after the day ended (02:00 + a
    margin the next morning), as in production."""
    scheduler = WorkerScheduler()
    for day in _days(MONTH_START, MONTH_END):
        with pinned_clock(_utc(day + timedelta(days=1), 3)):
            await scheduler.run_day_close(COUNTRY, day)


async def _restore_job_runs(saved: dict[str, ScheduledJobRun]) -> None:
    """Put day_close_SA's bookkeeping back as it was, so other tests see real dates."""
    async with async_session_factory() as session:
        row = await session.get(ScheduledJobRun, f"day_close_{COUNTRY}")
        before = saved.get(f"day_close_{COUNTRY}")
        if row is not None and before is None:
            await session.delete(row)
        elif row is not None and before is not None:
            for col in (
                "last_started_at",
                "last_success_at",
                "last_failure_at",
                "last_result",
                "last_error",
                "success_count",
                "last_covered_date",
            ):
                setattr(row, col, getattr(before, col))
        await session.commit()


async def _day(c: AsyncClient, admin: dict[str, str], who: str, day: date) -> dict[str, Any]:
    res = _ok(
        await c.get(
            "/api/v1/attendance",
            headers=admin,
            params={"employee_id": BY_KEY[who].id, "from_date": str(day), "to_date": str(day)},
        )
    )
    assert res["total"] == 1, (who, day, res)
    return res["items"][0]


async def _check_days(c: AsyncClient, admin: dict[str, str]) -> None:
    for (who, day), (worked, variation, ot1, ot2, status) in EXPECTED_DAYS.items():
        rec = await _day(c, admin, who, day)
        calc = rec["current_calculation"]
        got = (
            calc["worked_minutes"],
            calc["variation_minutes"],
            calc["ot1_minutes"],
            calc["ot2_minutes"],
            rec["business_status"],
        )
        assert got == (worked, variation, ot1, ot2, status), (who, day, got)

    # Every normal day is AUTO: no review needed (05 §7).
    month = _ok(
        await c.get(
            "/api/v1/attendance",
            headers=admin,
            params={
                "employee_id": BY_KEY["W2"].id,
                "from_date": str(MONTH_START),
                "to_date": str(MONTH_END),
                "limit": 100,
            },
        )
    )
    assert month["total"] == 11
    assert {r["review_status"] for r in month["items"]} == {"AUTO"}
    # The days needing review are exactly the special ones.
    for who, day in [("W1", W1_ABSENT), ("W3", HOLIDAY), ("W3", W3_OVERTIME), ("W4", W4_SHORT)]:
        assert (await _day(c, admin, who, day))["review_status"] == "PENDING_REVIEW", (who, day)


async def _decide(c: AsyncClient, admin: dict[str, str], who: str, day: date) -> None:
    rec = await _day(c, admin, who, day)
    _ok(
        await c.post(
            f"/api/v1/attendance/{rec['id']}/decisions",
            headers=admin,
            json={"decision": "APPROVED", "comment": "Golden month"},
        )
    )


async def _decide_before_the_draft(c: AsyncClient, admin: dict[str, str]) -> None:
    """Approve W1's absence and W3's holiday; leave W3's overtime and W4's short day pending."""
    await _decide(c, admin, "W1", W1_ABSENT)
    await _decide(c, admin, "W3", HOLIDAY)


async def _deactivate_the_leaver(c: AsyncClient, admin: dict[str, str]) -> None:
    _ok(
        await c.post(
            f"/api/v1/employees/{BY_KEY['W2'].id}/deactivate",
            headers=admin,
            json={
                "confirmation_text": "DEACTIVATE",
                "admin_password": ADMIN_PASSWORD,
                "reason": "Golden month: left the company",
                "last_working_day": str(W2_LAST_DAY),
            },
        )
    )


def _records(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    ids = {p.id: p.key for p in PEOPLE}
    return {ids[r["employee_id"]]: r for r in rows if r["employee_id"] in ids}


def _assert_record(key: str, rec: dict[str, Any], expected: dict[str, str]) -> None:
    for name, want in expected.items():
        assert Decimal(str(rec[name])) == Decimal(want), (key, name, rec[name], want)


async def _generate(c: AsyncClient, admin: dict[str, str]) -> str:
    run = _ok(
        await c.post(
            "/api/v1/payroll/runs",
            headers=admin,
            json={
                "period_start": str(MONTH_START),
                "period_end": str(MONTH_END),
                "country": COUNTRY,
            },
        ),
        201,
    )
    return run["id"]


async def _payroll(c: AsyncClient, admin: dict[str, str]) -> str:
    # 1. The first draft.
    run_id = await _generate(c, admin)
    recs = _records(
        _ok(await c.get("/api/v1/payroll/records", headers=admin, params={"run_id": run_id}))
    )
    assert set(recs) == {"W1", "W2", "W3", "W4", "DRV", "SUP"}
    for key, expected in EXPECTED_FINAL.items():
        if key != "W4":
            _assert_record(key, recs[key], expected)
    _assert_record("W4", recs["W4"], EXPECTED_FIRST_DRAFT_W4)

    issues = _ok(await c.get(f"/api/v1/payroll/runs/{run_id}/issues", headers=admin))
    keys = {p.id: p.key for p in PEOPLE}

    def codes_for(code: str) -> set[str]:
        return {
            keys[i["employee_id"]]
            for i in issues["issues"]
            if i["issue_type"] == code and i.get("employee_id") in keys
        }

    assert codes_for("UNAPPROVED_OVERTIME") == {"W3"}, issues
    assert codes_for("PENDING_SHORTFALL") == {"W4"}, issues
    assert codes_for("JOINED_IN_MONTH") == {"W1"}, issues
    assert codes_for("LEFT_IN_MONTH") == {"W2"}, issues
    # The supervisor has no plan and no attendance: "Not tracked", paid the monthly salary
    # (06 §4), not a NO_SCHEDULED_WORK issue (that one is for workers).
    assert codes_for("NO_SCHEDULED_WORK") == set(), issues
    assert recs["SUP"]["not_tracked"] is True
    assert issues["total_issues"] >= 4

    # 2. The change: W4's short day is approved after the draft. Approving the draft is refused.
    await _decide(c, admin, "W4", W4_SHORT)
    stale = await c.post(f"/api/v1/payroll/runs/{run_id}/approve", headers=admin)
    assert stale.status_code == 409 and stale.json()["code"] == "PAYROLL_DRAFT_STALE", stale.text

    # 3. Re-run, then approve.
    run_id = await _generate(c, admin)
    recs = _records(
        _ok(await c.get("/api/v1/payroll/records", headers=admin, params={"run_id": run_id}))
    )
    for key, expected in EXPECTED_FINAL.items():
        _assert_record(key, recs[key], expected)
    approved = _ok(await c.post(f"/api/v1/payroll/runs/{run_id}/approve", headers=admin))
    assert approved["status"] == "APPROVED"
    return run_id


async def _payslip(c: AsyncClient) -> None:
    """W4 sees the approved payslip on the phone."""
    slip = _ok(
        await c.get(
            "/api/v1/mobile/me/payroll",
            headers=_h(BY_KEY["W4"].token),
            params={"period": "2026-08"},
        )
    )
    assert Decimal(str(slip["net_pay"])) == Decimal("3080.00"), slip
    assert Decimal(str(slip["salary_portion"])) == Decimal("3100.00"), slip


async def _every_report(
    c: AsyncClient, admin: dict[str, str], site_id: str, run_id: str
) -> list[str]:
    """Every report in every format it offers: the export completes and the file opens. The
    payroll report's file carries the hand-worked gross pay."""
    params = {
        "country": COUNTRY,
        "date_from": str(MONTH_START),
        "date_to": str(MONTH_END),
        "month": 8,
        "year": 2026,
        "week_start": "2026-08-01",
        "worksite_id": site_id,
        "payroll_run_id": run_id,
        "page_size": 1000,
    }
    failures: list[str] = []
    for spec in REPORTS_REGISTRY.values():
        # A report that is per worksite gets the site; the others the country and the month.
        for fmt in spec.supported_formats:
            res = await c.post(
                f"/api/v1/reports/{spec.key}/export",
                headers=admin,
                json={"format": fmt, "params": params},
            )
            if res.status_code not in (200, 202) or res.json().get("status") != "COMPLETED":
                failures.append(f"{spec.key}.{fmt}: {res.status_code} {res.text[:200]}")
                continue
            export = res.json()
            # As the page does: follow download_url as it is (release 1.0).
            file = await c.get(export["download_url"], headers=admin)
            if file.status_code != 200 or not file.content:
                failures.append(f"{spec.key}.{fmt}: download {file.status_code}")
                continue
            if fmt == "xlsx":
                load_workbook(io.BytesIO(file.content), read_only=True)
            elif fmt == "csv":
                rows = list(csv.reader(io.StringIO(file.content.decode("utf-8-sig"))))
                assert rows, spec.key
                if spec.key == "payroll":
                    _check_payroll_csv(rows)
            elif fmt == "pdf":
                assert file.content.startswith(b"%PDF"), spec.key
    assert not failures, "\n".join(failures)

    # The daily attendance report shows the engine's figures for the special days.
    daily = _ok(
        await c.get(
            "/api/v1/reports/daily-attendance",
            headers=admin,
            params={**{k: v for k, v in params.items() if k != "payroll_run_id"}},
        )
    )
    by_day = {
        (r["worker_id"], str(r["work_date"])): r
        for r in daily["data"]
        if r["worker_id"] in {p.tally for p in PEOPLE}
    }
    known_wrong: list[str] = []
    for (who, day), (worked, variation, _ot1, _ot2, status) in EXPECTED_DAYS.items():
        row = by_day[(BY_KEY[who].tally, str(day))]
        assert (row["actual_worked_time"], row["status"]) == (worked, status), (who, day, row)
        if row["var_worked_time"] != variation:
            # KNOWN BUG (release 1, client feedback of 22 Dec: "-9 h for an 8 h plan"): the
            # report works the variation out again (actual worked - the time rule's site hours)
            # instead of showing the engine's. A driver (measured camp to camp, DEC-76): report
            # +120, engine 0. A worked holiday (nothing required, DEC-89): report 0, engine +480.
            # Release 1 decides the one definition and shows it everywhere.
            assert (who, day) in REPORT_VARIATION_KNOWN_WRONG, (who, day, row)
            known_wrong.append(f"{who} {day}: report {row['var_worked_time']}, engine {variation}")
    assert by_day[(BY_KEY["W3"].tally, str(HOLIDAY))]["ot2_hours"] == 8
    assert by_day[(BY_KEY["W3"].tally, str(W3_OVERTIME))]["ot1_hours"] == 2
    # The month-end reports stored at approval (DEC-46).
    # They are written after the approval commits (reports/listeners.py), so wait a little.
    stored: list[dict[str, Any]] = []
    for _ in range(50):
        stored = _ok(
            await c.get(
                "/api/v1/generated-reports",
                headers=admin,
                params={
                    "country": COUNTRY,
                    "period": "2026-08",
                    "kind": "MONTH_END",
                    "status": "APPROVED",
                },
            )
        )
        if stored:
            break
        await asyncio.sleep(0.2)
    assert stored, "no approved month-end reports stored for SA 2026-08"
    assert all(r["period_start"] == str(MONTH_START) for r in stored), stored
    for r in stored:
        file = await c.get(r["download_url"], headers=admin)
        assert file.status_code == 200 and file.content, (r["report_key"], file.status_code)
    return known_wrong


def _check_payroll_csv(rows: list[list[str]]) -> None:
    header = rows[0]
    by_tally = {p.tally: p.key for p in PEOPLE}
    col_id = next(i for i, h in enumerate(header) if "Worker ID" in h or "Tally" in h)
    col_gross = next(i for i, h in enumerate(header) if h.strip().lower() == "gross pay")
    seen = {}
    for row in rows[1:]:
        if len(row) > col_gross and row[col_id] in by_tally:
            seen[by_tally[row[col_id]]] = Decimal(row[col_gross].replace(",", ""))
    assert seen == {k: Decimal(v["gross_pay"]) for k, v in EXPECTED_FINAL.items()}, seen
