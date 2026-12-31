"""Attendance is decided only after the scheduled end plus grace (client feedback, 22 Dec 2026).

"Attendance approval should become available only after the scheduled working hours and
applicable grace period are completed." The end is the planned return to accommodation (else
the last site end), in the employee's country time; an end at or before the start is the next
morning; a day with no scheduled times opens when its date is over.
"""

from datetime import UTC, date, datetime, time
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from fw.core.clock import FrozenClock, SystemClock, set_system_clock
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.attendance.decision_window import decision_opens_at
from fw.modules.attendance.models import AttendanceCalculation
from tests.test_batch6_features import db_required
from tests.test_dec57_scope import _build

D = date(2026, 12, 30)


def _calc(start: time | None, end: time | None, grace: int = 10) -> Any:
    return cast(
        Any,
        SimpleNamespace(
            planned_accommodation_departure=start,
            planned_first_site_start=None,
            planned_accommodation_return=end,
            planned_last_site_end=None,
            grace_minutes=grace,
        ),
    )


def test_day_shift_opens_at_the_end_plus_grace_in_country_time() -> None:
    # 17:00 + 10 min in Dubai (UTC+4) is 13:10 UTC; in Riyadh (UTC+3) 14:10 UTC.
    calc = _calc(time(6, 0), time(17, 0))
    assert decision_opens_at(D, calc, "AE") == datetime(2026, 12, 30, 13, 10, tzinfo=UTC)
    assert decision_opens_at(D, calc, "SA") == datetime(2026, 12, 30, 14, 10, tzinfo=UTC)


def test_overnight_shift_opens_the_next_morning() -> None:
    calc = _calc(time(20, 0), time(5, 0), grace=15)
    assert decision_opens_at(D, calc, "AE") == datetime(2026, 12, 31, 1, 15, tzinfo=UTC)


def test_last_site_end_when_there_is_no_return_time() -> None:
    calc = _calc(time(6, 0), None)
    calc.planned_last_site_end = time(15, 30)
    assert decision_opens_at(D, calc, "AE") == datetime(2026, 12, 30, 11, 40, tzinfo=UTC)


def test_no_scheduled_times_opens_when_the_date_is_over() -> None:
    # Midnight in Dubai is 20:00 UTC the day before.
    assert decision_opens_at(D, None, "AE") == datetime(2026, 12, 30, 20, 0, tzinfo=UTC)
    assert decision_opens_at(D, _calc(None, None), "SA") == datetime(
        2026, 12, 30, 21, 0, tzinfo=UTC
    )


@db_required
@pytest.mark.asyncio
async def test_a_decision_before_the_end_plus_grace_is_refused() -> None:
    s = await _build()
    today = s.rec_wa.work_date
    async with async_session_factory() as session:
        calc = AttendanceCalculation(
            attendance_record_id=s.rec_wa.id,
            version_no=1,
            input_hash=uuid4().hex,
            review_reasons=["LATE_ARRIVAL"],
            planned_accommodation_departure=time(6, 0),
            planned_accommodation_return=time(17, 0),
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

    opens = datetime.combine(today, time(13, 10), tzinfo=UTC)  # 17:10 Dubai
    auth = {"Authorization": f"Bearer {s.eng_token}"}
    url = f"/api/v1/attendance/{s.rec_wa.id}/decisions"
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        try:
            set_system_clock(FrozenClock(datetime.combine(today, time(13, 9), tzinfo=UTC)))
            day = await c.get(f"/api/v1/attendance/{s.rec_wa.id}", headers=auth)
            assert day.status_code == 200, day.text
            assert datetime.fromisoformat(day.json()["decision_opens_at"]) == opens

            early = await c.post(url, headers=auth, json={"decision": "APPROVED"})
            assert early.status_code == 409, early.text
            body = early.json()
            assert body["code"] == "DAY_NOT_OVER"
            assert "17:10 Dubai time" in body["detail"]
            assert datetime.fromisoformat(body["decision_opens_at"]) == opens
            # Rejecting early is refused the same way.
            reject = await c.post(
                url, headers=auth, json={"decision": "REJECTED", "comment": "too early"}
            )
            assert reject.status_code == 409, reject.text

            inbox = await c.get("/api/v1/approvals", headers=auth, params={"type": "attendance"})
            rows = [r for r in inbox.json()["attendance_rows"] if r["id"] == str(s.rec_wa.id)]
            assert rows and datetime.fromisoformat(rows[0]["decision_opens_at"]) == opens

            set_system_clock(FrozenClock(opens))
            ok = await c.post(url, headers=auth, json={"decision": "APPROVED"})
            assert ok.status_code == 200, ok.text
        finally:
            set_system_clock(SystemClock())
