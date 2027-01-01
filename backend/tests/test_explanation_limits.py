"""A day beyond a permitted limit waits for the supervisor's explanation (owner, 2 Jan 2027).

Client feedback, 22 Dec 2026: "Require supervisors to provide explanations whenever planned and
actual working hours, start time, end time or break duration vary beyond permitted limits."
Four per-country settings, 15 minutes each way by default; the supervisor or anyone above writes
an Explanation comment; until then the day can be rejected but not approved.
"""

from datetime import UTC, date, datetime, time
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from fw.core.clock import FrozenClock, SystemClock, set_system_clock
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.attendance.models import AttendanceCalculation
from fw.modules.settings.defaults import DEFAULT_COMPANY_SETTINGS
from fw.rules.attendance.explanation import (
    LIMIT_KEYS,
    DayTimes,
    ExplanationLimits,
    explanation_reasons,
    has_explanation,
    limits_from_settings,
)
from tests.test_batch6_features import db_required
from tests.test_dec57_scope import _build

DXB = ZoneInfo("Asia/Dubai")
D = date(2026, 12, 30)


def _day(**kw: object) -> DayTimes:
    base: dict[str, object] = {
        "work_date": D,
        "is_driver": False,
        "worked_minutes": 480,
        "required_minutes": 480,
        "planned_break_minutes": 60,
        "break_minutes_used": 60,
        "planned_start": time(7, 0),
        "planned_end": time(16, 0),
        "actual_start": datetime(2026, 12, 30, 7, 0, tzinfo=DXB),
        "actual_end": datetime(2026, 12, 30, 16, 0, tzinfo=DXB),
    }
    base.update(kw)
    return DayTimes(**base)  # type: ignore[arg-type]


def _kinds(day: DayTimes, limits: ExplanationLimits | None = None) -> dict[str, int]:
    return {r.kind: r.minutes for r in explanation_reasons(day, limits or ExplanationLimits(), DXB)}


def test_a_day_to_plan_needs_nothing_and_15_minutes_is_within() -> None:
    assert _kinds(_day()) == {}
    assert (
        _kinds(
            _day(
                worked_minutes=465,
                break_minutes_used=75,
                actual_start=datetime(2026, 12, 30, 7, 15, tzinfo=DXB),
                actual_end=datetime(2026, 12, 30, 15, 45, tzinfo=DXB),
            )
        )
        == {}
    )


def test_each_limit_either_way() -> None:
    assert _kinds(_day(worked_minutes=464)) == {"WORKED": -16}
    assert _kinds(_day(worked_minutes=500)) == {"WORKED": 20}
    assert _kinds(_day(actual_start=datetime(2026, 12, 30, 7, 25, tzinfo=DXB))) == {"START": 25}
    assert _kinds(_day(actual_start=datetime(2026, 12, 30, 6, 40, tzinfo=DXB))) == {"START": -20}
    assert _kinds(_day(actual_end=datetime(2026, 12, 30, 15, 30, tzinfo=DXB))) == {"END": -30}
    assert _kinds(_day(break_minutes_used=90)) == {"BREAK": 30}
    assert _kinds(_day(break_minutes_used=30)) == {"BREAK": -30}


def test_an_overnight_end_is_the_next_morning_and_times_are_in_country_time() -> None:
    night = _day(
        planned_start=time(20, 0),
        planned_end=time(5, 0),
        actual_start=datetime(2026, 12, 30, 16, 0, tzinfo=UTC),  # 20:00 Dubai
        actual_end=datetime(2026, 12, 31, 1, 0, tzinfo=UTC),  # 05:00 Dubai next day
    )
    assert _kinds(night) == {}


def test_limits_come_from_settings_and_a_bad_value_is_15() -> None:
    limits = limits_from_settings(
        {LIMIT_KEYS["WORKED"]: 30, LIMIT_KEYS["START"]: "x", LIMIT_KEYS["BREAK"]: -1}
    )
    assert limits == ExplanationLimits(worked=30, start=15, end=15, break_=15)
    assert _kinds(_day(worked_minutes=455), limits) == {}
    seeded = {k: v for k, _, v, _ in DEFAULT_COMPANY_SETTINGS if k in LIMIT_KEYS.values()}
    assert seeded == dict.fromkeys(LIMIT_KEYS.values(), 15)


def test_only_an_explanation_by_a_supervisor_or_above_counts() -> None:
    assert not has_explanation([("GENERAL", "SUPERVISOR")])
    assert not has_explanation([("EXPLANATION", "WORKER")])
    for role in ("SUPERVISOR", "SUPERINTENDENT", "ENGINEER", "ADMIN"):
        assert has_explanation([("EXPLANATION", role)])


@db_required
@pytest.mark.asyncio
async def test_approval_waits_for_the_supervisors_explanation() -> None:
    s = await _build()
    day = s.rec_wa.work_date
    async with async_session_factory() as session:
        calc = AttendanceCalculation(
            attendance_record_id=s.rec_wa.id,
            version_no=1,
            input_hash=uuid4().hex,
            review_reasons=["SHORTFALL_BEYOND_GRACE"],
            planned_first_site_start=time(7, 0),
            planned_last_site_end=time(16, 0),
            planned_break_minutes=60,
            break_minutes_used=60,
            first_site_entry_at=datetime.combine(day, time(3, 30), tzinfo=UTC),  # 07:30 Dubai
            last_site_exit_at=datetime.combine(day, time(12, 0), tzinfo=UTC),  # 16:00 Dubai
            worked_minutes=450,
            required_minutes=480,
            grace_minutes=10,
        )
        session.add(calc)
        await session.flush()
        await session.execute(
            text(
                "UPDATE attendance_records SET current_calculation_id = :c,"
                " review_status = 'PENDING_REVIEW' WHERE id = :r"
            ),
            {"c": calc.id, "r": s.rec_wa.id},
        )
        await session.commit()

    eng = {"Authorization": f"Bearer {s.eng_token}"}
    # WA works on site B today: B's supervisor has the day (DEC-57).
    sup = {"Authorization": f"Bearer {s.sup_b_token}"}
    base = f"/api/v1/attendance/{s.rec_wa.id}"
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        try:
            set_system_clock(FrozenClock(datetime.combine(day, time(20, 0), tzinfo=UTC)))
            got = (await c.get(base, headers=eng)).json()
            assert {r["kind"]: r["minutes"] for r in got["explanation_needed"]} == {
                "WORKED": -30,
                "START": 30,
            }
            assert got["explanation_given"] is False
            assert "started 30 min late" in [r["text"] for r in got["explanation_needed"]]

            refused = await c.post(f"{base}/decisions", headers=eng, json={"decision": "APPROVED"})
            assert refused.status_code == 409, refused.text
            body = refused.json()
            assert body["code"] == "EXPLANATION_REQUIRED"
            assert "started 30 min late" in body["detail"]
            assert {r["kind"] for r in body["reasons"]} == {"WORKED", "START"}

            # A general comment isn't an explanation.
            r = await c.post(
                f"{base}/comments",
                headers=sup,
                json={"comment_type": "GENERAL", "comment_text": "Seen."},
            )
            assert r.status_code == 200, r.text
            again = await c.post(f"{base}/decisions", headers=eng, json={"decision": "APPROVED"})
            assert again.status_code == 409

            r = await c.post(
                f"{base}/comments",
                headers=sup,
                json={"comment_type": "EXPLANATION", "comment_text": "Gate pass delay."},
            )
            assert r.status_code == 200, r.text
            got = (await c.get(base, headers=eng)).json()
            assert got["explanation_given"] is True
            ok = await c.post(f"{base}/decisions", headers=eng, json={"decision": "APPROVED"})
            assert ok.status_code == 200, ok.text
            got = (await c.get(base, headers=eng)).json()
            assert got["explanation_needed"] == []  # decided: nothing pending
        finally:
            set_system_clock(SystemClock())


@db_required
@pytest.mark.asyncio
async def test_rejecting_needs_no_explanation() -> None:
    s = await _build()
    day = s.rec_wa.work_date
    async with async_session_factory() as session:
        calc = AttendanceCalculation(
            attendance_record_id=s.rec_wa.id,
            version_no=1,
            input_hash=uuid4().hex,
            planned_break_minutes=30,
            break_minutes_used=90,
            planned_last_site_end=time(16, 0),
            worked_minutes=480,
            required_minutes=480,
        )
        session.add(calc)
        await session.flush()
        await session.execute(
            text(
                "UPDATE attendance_records SET current_calculation_id = :c,"
                " review_status = 'PENDING_REVIEW' WHERE id = :r"
            ),
            {"c": calc.id, "r": s.rec_wa.id},
        )
        await session.commit()
    eng = {"Authorization": f"Bearer {s.eng_token}"}
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        try:
            set_system_clock(FrozenClock(datetime.combine(day, time(20, 0), tzinfo=UTC)))
            r = await c.post(
                f"/api/v1/attendance/{s.rec_wa.id}/decisions",
                headers=eng,
                json={"decision": "REJECTED", "comment": "Break too long: correct it."},
            )
            assert r.status_code == 200, r.text
        finally:
            set_system_clock(SystemClock())
