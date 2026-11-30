"""Batch 10 C: worksite schedule calendar (day statuses, windows, covers, scope, query count)."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.attendance import AttendanceRecord, worksite_calendar
from fw.modules.jobs import JobItem, JobOccurrence, Worksite, WorksiteSupervisor
from fw.modules.scheduling import LeaveRequest, ScheduledWork
from fw.rules.scheduling.day_status import (
    COVERED,
    DONE,
    GAP,
    NOT_APPLICABLE,
    PARTLY_COVERED,
    day_status,
    due_marker_days,
    is_windowed,
    spread_window_requirement,
)
from tests.test_batch6_features import db_required, get_admin_user_and_token
from tests.test_batch9_quickwins import captured_sql
from tests.test_batch54_budget import _attended
from tests.test_cost_by_attended_hours import _device
from tests.test_dec57_scope import _person, _site

H = Decimal
TODAY = date(2026, 3, 15)  # a Sunday


# --- Pure rule --------------------------------------------------------------------------------


PAST = date(2026, 3, 2)


@pytest.mark.parametrize(
    ("day", "required", "planned", "attended", "approved", "expected"),
    [
        (date(2026, 3, 20), "0", "8", "0", False, NOT_APPLICABLE),
        (date(2026, 3, 20), "8", "0", "0", False, GAP),
        (date(2026, 3, 20), "8", "4", "0", False, PARTLY_COVERED),
        (date(2026, 3, 20), "8", "8", "0", False, COVERED),
        (TODAY, "8", "9", "0", False, COVERED),
        # Past days without approved attendance yet: still by plan.
        (PAST, "8", "8", "0", False, COVERED),
        (PAST, "8", "4", "0", False, PARTLY_COVERED),
        (PAST, "8", "0", "0", False, GAP),
        # Past days with approved attendance: by attendance alone (owner, on PR #54).
        (PAST, "8", "8", "8", True, DONE),
        (PAST, "8", "0", "9", True, DONE),
        (PAST, "8", "8", "4", True, PARTLY_COVERED),
        (PAST, "8", "8", "0", True, GAP),  # approved ABSENT: the plan no longer counts
        (PAST, "8", "8", "4", None, PARTLY_COVERED),  # flag not given: hours mean approved
        (PAST, "0", "8", "0", True, NOT_APPLICABLE),
        # Today is never judged by attendance.
        (TODAY, "8", "8", "8", True, COVERED),
        (TODAY, "8", "8", "0", True, COVERED),
    ],
)
def test_day_status(day, required, planned, attended, approved, expected) -> None:
    assert day_status(day, TODAY, H(required), H(planned), H(attended), approved) == expected


def test_windows() -> None:
    assert not is_windowed(date(2026, 3, 2), date(2026, 3, 8))
    assert is_windowed(date(2026, 3, 1), date(2026, 3, 31))
    spread = spread_window_requirement(
        H("16"), {date(2026, 3, 3): H("4"), date(2026, 3, 4): H("12")}
    )
    assert spread == {date(2026, 3, 3): H("4"), date(2026, 3, 4): H("12")}
    assert spread_window_requirement(H("8"), {}) == {}
    # Suggested date passed: today's week, clipped to the window.
    assert due_marker_days(date(2026, 3, 1), date(2026, 3, 31), date(2026, 3, 2), TODAY) == [
        date(2026, 3, 9) + timedelta(days=i) for i in range(7)
    ]
    # Suggested date ahead: its week.
    assert due_marker_days(date(2026, 3, 1), date(2026, 3, 31), date(2026, 3, 25), TODAY)[0] == (
        date(2026, 3, 23)
    )
    assert due_marker_days(date(2026, 3, 1), date(2026, 3, 10), None, TODAY) == []


# --- Service, one month -----------------------------------------------------------------------


def _occ(
    item: JobItem,
    start: date,
    end: date,
    due: date | None,
    staff: int = 1,
    hours: str = "8",
    slot: int = 0,
):
    return JobOccurrence(
        job_item_id=item.id,
        window_start=start,
        window_end=end,
        slot_index=slot,
        due_date=due,
        status="GENERATED",
        source="GENERATED",
        required_staff_count=staff,
        required_hours_per_staff=H(hours),
    )


def _sw(emp_id, item: JobItem, day: date, hours: str, *, occ=None, original=None, seq: int = 1):
    return ScheduledWork(
        employee_id=emp_id,
        job_item_id=item.id,
        worksite_id=item.worksite_id,
        occurrence_id=occ.id if occ is not None else None,
        work_date=day,
        assigned_hours=H(hours),
        sequence=seq,
        status="ACTIVE",
        source="DIRECT",
        original_employee_id=original,
    )


def _monthly(ws: Worksite, code: str) -> JobItem:
    return JobItem(
        worksite_id=ws.id,
        sub_item_code=code,
        staff_grade_description="Helper",
        planned_grade_code="G1A",
        frequency_unit="MONTH",
        occurrences_per_period=H("1"),
        period_interval=1,
        required_staff_count=1,
        hours_per_occurrence_per_staff=H("8"),
        start_date=date(2026, 1, 1),
        deployment_type="REMOTE",
        is_active=True,
    )


async def _scenario():
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        ws, weekly = await _site(session, f"Calendar {uuid4().hex[:6]}")
        open_item, ended_item, sched_item = _monthly(ws, "B"), _monthly(ws, "C"), _monthly(ws, "D")
        session.add_all([open_item, ended_item, sched_item])
        await session.flush()
        w1, _ = await _person(session, "WORKER", "Cal One")
        w2, _ = await _person(session, "WORKER", "Cal Two")
        dev = await _device(session, w1.id)

        days = [date(2026, 3, d) for d in (2, 3, 4, 5, 6, 16, 17, 18)]
        session.add_all(
            [_occ(weekly, d - timedelta(days=d.weekday()), d, d, slot=d.weekday()) for d in days]
        )
        session.add_all(
            [
                _sw(w1.id, weekly, date(2026, 3, 2), "8"),
                _sw(w1.id, weekly, date(2026, 3, 3), "8"),
                _sw(w1.id, weekly, date(2026, 3, 4), "8"),
                _sw(w1.id, weekly, date(2026, 3, 6), "8"),
                _sw(w1.id, weekly, date(2026, 3, 16), "4"),
                _sw(w1.id, weekly, date(2026, 3, 17), "8"),
                _sw(w2.id, weekly, date(2026, 3, 17), "8", original=w1.id),  # leave cover
                _sw(w1.id, weekly, date(2026, 3, 18), "8"),  # on leave, no cover
            ]
        )
        session.add(
            LeaveRequest(
                employee_id=w1.id,
                leave_type="ANNUAL",
                from_date=date(2026, 3, 17),
                to_date=date(2026, 3, 18),
                status="APPROVED",
                reason="test",
                recorded_by_user_id=admin.id,
            )
        )
        await _attended(session, w1.id, dev.id, ws.id, date(2026, 3, 2), 480, approved=True)
        await _attended(session, w1.id, dev.id, ws.id, date(2026, 3, 3), 240, approved=True)
        # 4th: attendance still pending review (doesn't count); 6th: an approved ABSENT.
        await _attended(session, w1.id, dev.id, ws.id, date(2026, 3, 4), 480, approved=False)
        session.add(
            AttendanceRecord(
                employee_id=w1.id,
                work_date=date(2026, 3, 6),
                business_status="ABSENT",
                review_status="APPROVED",
            )
        )

        # Windowed: open and unscheduled; ended and unscheduled; scheduled on two days.
        session.add(_occ(open_item, date(2026, 3, 1), date(2026, 3, 31), date(2026, 3, 2), staff=2))
        session.add(_occ(ended_item, date(2026, 3, 1), date(2026, 3, 10), date(2026, 3, 5)))
        sched_occ = _occ(sched_item, date(2026, 3, 1), date(2026, 3, 31), date(2026, 3, 20))
        session.add(sched_occ)
        await session.flush()
        session.add_all(
            [
                _sw(w2.id, sched_item, date(2026, 3, 23), "4"),  # no occurrence link
                _sw(w2.id, sched_item, date(2026, 3, 24), "4"),
            ]
        )
        await session.commit()
        return ws.id, weekly.id, open_item.id, ended_item.id, sched_item.id, w1, w2


@db_required
@pytest.mark.asyncio
async def test_month_statuses_windows_and_covers() -> None:
    ws_id, weekly, open_item, ended_item, sched_item, w1, w2 = await _scenario()
    async with async_session_factory() as session:
        ws = await session.get(Worksite, ws_id)
        assert ws is not None
        cal = await worksite_calendar(session, ws, date(2026, 3, 1), date(2026, 3, 31), today=TODAY)
    by_day = {d.date: d for d in cal.days}

    def status(day: int) -> str:
        return by_day[date(2026, 3, day)].status

    assert status(2) == DONE
    assert status(3) == PARTLY_COVERED  # 4 h attended of 8
    assert status(4) == COVERED  # past, attendance not approved yet
    assert status(5) == GAP
    assert status(6) == GAP  # planned, but the approved attendance is ABSENT
    d6 = by_day[date(2026, 3, 6)]
    assert d6.has_approved_attendance and d6.items[0].has_approved_attendance
    assert d6.planned_hours == H("8.00") and d6.attended_hours == 0
    assert not by_day[date(2026, 3, 4)].has_approved_attendance
    assert status(16) == PARTLY_COVERED
    assert status(17) == COVERED  # the cover counts, the person on leave doesn't
    assert status(18) == GAP  # on leave, no cover
    assert status(20) == NOT_APPLICABLE
    assert status(10) == GAP  # unscheduled window ended on the 10th
    assert status(23) == COVERED and status(24) == COVERED  # scheduled window, spread 4 + 4

    d17 = next(i for i in by_day[date(2026, 3, 17)].items if i.job_item_id == weekly)
    assert d17.planned_hours == H("8.00") and d17.planned_staff == 1
    (cover,) = d17.people
    assert (
        cover.employee_id == w2.id and cover.is_cover and cover.covers_for_tally_id == w1.tally_id
    )

    d2 = next(i for i in by_day[date(2026, 3, 2)].items if i.job_item_id == weekly)
    assert d2.attended_hours == H("8.00") and d2.people[0].attended_hours == H("8.00")

    # Open, unscheduled window: "due" marker in today's week only, nothing required.
    marked = sorted(d.date for d in cal.days if d.due_marker)
    assert marked == [date(2026, 3, 9) + timedelta(days=i) for i in range(7)]
    d12 = next(i for i in by_day[date(2026, 3, 12)].items if i.job_item_id == open_item)
    assert d12.required_hours == 0 and d12.due_windows[0].window_end == date(2026, 3, 31)

    # Items listed for the filter; per-item figures let the page recompute any selection.
    assert {i.id for i in cal.items} >= {weekly, open_item, ended_item, sched_item}
    d10 = by_day[date(2026, 3, 10)]
    assert [(i.job_item_id, i.status) for i in d10.items if i.required_hours] == [(ended_item, GAP)]

    # Totals: required 8 weekly days x 8 + ended 8 + scheduled 8 = 80; planned excludes leave.
    assert cal.totals.required_hours == H("80.00")
    assert cal.totals.planned_hours == H("52.00")  # 8+8+8+8+4, cover 8, window 4+4; leave out
    assert cal.totals.done_hours == H("12.00")
    assert cal.totals.gap_days == 4  # 5th, 6th (approved absent), 10th, 18th


@db_required
@pytest.mark.asyncio
async def test_endpoint_scope_range_and_query_count() -> None:
    ws_id, *_ = await _scenario()
    async with async_session_factory() as session:
        _, admin_token = await get_admin_user_and_token(session)
        sup, sup_token = await _person(session, "SUPERVISOR", "Cal Sup")
        other, other_token = await _person(session, "SUPERVISOR", "Cal Other")
        session.add(WorksiteSupervisor(worksite_id=ws_id, supervisor_id=sup.id, is_active=True))
        empty_ws, _item = await _site(session, f"Empty {uuid4().hex[:6]}")
        await session.commit()
        empty_id = empty_ws.id

    url = f"/api/v1/worksites/{ws_id}/calendar?from_date=2026-03-01&to_date=2026-03-31"
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:

        def auth(token: str) -> dict[str, str]:
            return {"Authorization": f"Bearer {token}"}

        r = await c.get(url, headers=auth(admin_token))
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["days"]) == 31 and "budget" not in r.text.lower()
        assert (await c.get(url, headers=auth(sup_token))).status_code == 200
        assert (await c.get(url, headers=auth(other_token))).status_code == 404
        too_long = url.replace("2026-03-31", "2026-04-30")
        assert (await c.get(too_long, headers=auth(admin_token))).status_code == 422

        # The number of queries doesn't depend on the worksite's size.
        with captured_sql() as busy:
            await c.get(url, headers=auth(admin_token))
        with captured_sql() as empty:
            await c.get(url.replace(str(ws_id), str(empty_id)), headers=auth(admin_token))
        assert len(busy) == len(empty), (len(busy), len(empty))
        assert len(busy) <= 16, busy
