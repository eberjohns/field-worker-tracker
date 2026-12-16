"""The scheduler on single-process hosting (owner, 30 Nov 2026): shared job state in
``scheduled_job_runs``, catch-up after a gap, and one runner at a time (advisory lock)."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import FrozenClock, SystemClock, set_system_clock, site_today
from fw.core.db import async_session_factory, engine
from fw.main import app
from fw.modules.identity import AuthService
from fw.modules.tasks import ScheduledJobRun
from fw.worker import SCHEDULER_LOCK_KEY, WorkerScheduler
from tests.system_admin import get_or_create_system_admin
from tests.test_day_close_absent import _employee, _item, _not_on, _plan, _record


async def _clear_runs() -> None:
    async with async_session_factory() as session:
        await session.execute(delete(ScheduledJobRun))
        await session.commit()


async def _run(name: str) -> ScheduledJobRun | None:
    async with async_session_factory() as session:
        return await session.get(ScheduledJobRun, name)


@pytest.fixture
def after_day_close_wait() -> Iterator[None]:
    """10:00 in Dubai today: past day close's wait (02:00 by default) whenever the suite runs."""
    set_system_clock(FrozenClock(datetime.combine(site_today("AE"), time(6, 0), tzinfo=UTC)))
    yield
    set_system_clock(SystemClock())


async def test_day_close_catches_up_after_a_three_day_gap(
    db_session: AsyncSession, after_day_close_wait: None
) -> None:
    """The runner was down for 3 site days: each missed day is closed once, oldest first."""
    await _clear_runs()
    yesterday = site_today("AE") - timedelta(days=1)
    days = [yesterday - timedelta(days=2), yesterday - timedelta(days=1), yesterday]
    item = await _item(db_session)
    emp = await _employee(db_session, _not_on(yesterday + timedelta(days=1)))
    for day in days:
        await _plan(db_session, emp, item, day)
    # The last successful run covered the day before the gap.
    async with async_session_factory() as session:
        session.add(
            ScheduledJobRun(
                job_name="day_close_AE",
                last_success_at=datetime.now(UTC) - timedelta(days=3),
                last_covered_date=days[0] - timedelta(days=1),
                success_count=1,
            )
        )
        await session.commit()

    worker = WorkerScheduler()
    ran = await worker.run_due_jobs(only={"day_close_AE", "pending_visits_AE"})
    assert ran is not None
    assert ran["day_close_AE"] == {"days": [d.isoformat() for d in days]}
    # Pending visits had no state: only the last ended day.
    assert ran["pending_visits_AE"] == {"days": [yesterday.isoformat()]}
    for day in days:
        record = await _record(db_session, emp, day)
        assert record is not None and record.business_status == "ABSENT"

    run = await _run("day_close_AE")
    assert run is not None and run.last_covered_date == yesterday
    assert run.success_count == 4 and run.last_error is None

    # Nothing left to catch up: a second pass runs neither job.
    again = await worker.run_due_jobs(only={"day_close_AE", "pending_visits_AE"})
    assert again == {}
    await _clear_runs()


async def test_catch_up_is_capped_and_daily_jobs_are_due_once_per_site_day() -> None:
    yesterday = site_today("AE") - timedelta(days=1)
    stale = ScheduledJobRun(job_name="day_close_AE", last_covered_date=yesterday - timedelta(100))
    dates = WorkerScheduler.catch_up_dates(stale, yesterday)
    assert len(dates) == 31 and dates[-1] == yesterday
    assert WorkerScheduler.catch_up_dates(None, yesterday) == [yesterday]

    now = datetime.now(UTC)
    runs = {
        "roster_materialise": ScheduledJobRun(
            job_name="roster_materialise", last_success_at=now - timedelta(days=3)
        ),
        "document_expiry": ScheduledJobRun(job_name="document_expiry", last_success_at=now),
        "watchdogs": ScheduledJobRun(job_name="watchdogs", last_success_at=now),
        "profile_changes": ScheduledJobRun(job_name="profile_changes", last_success_at=now),
        "day_close_AE": ScheduledJobRun(job_name="day_close_AE", last_covered_date=yesterday),
    }
    due = WorkerScheduler.due_jobs(runs, "AE")
    assert "roster_materialise" in due  # missed days: runs once
    assert "document_expiry" not in due and "watchdogs" not in due
    assert "profile_changes" not in due and "day_close_AE" not in due
    assert "retention_purge" in due  # never ran


async def test_a_second_runner_never_runs_while_the_lock_is_held() -> None:
    await _clear_runs()
    calls: list[str] = []

    async def fake_watchdogs() -> dict[str, int]:
        calls.append("watchdogs")
        return {"no_activity_alerts": 0}

    async with engine.connect() as holder:
        assert await holder.scalar(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": SCHEDULER_LOCK_KEY}
        )
        await holder.commit()
        try:
            worker = WorkerScheduler()
            worker.run_watchdogs = fake_watchdogs  # type: ignore[method-assign]
            assert await worker.run_due_jobs(only={"watchdogs"}) is None
            assert calls == [] and await _run("watchdogs") is None
        finally:
            await holder.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": SCHEDULER_LOCK_KEY}
            )
            await holder.commit()
    await _clear_runs()


async def test_two_runners_at_once_run_each_job_once() -> None:
    await _clear_runs()
    running = 0
    peak = 0
    calls = 0

    async def slow_watchdogs() -> dict[str, int]:
        nonlocal running, peak, calls
        running += 1
        calls += 1
        peak = max(peak, running)
        await asyncio.sleep(0.3)
        running -= 1
        return {"no_activity_alerts": 0}

    workers = [WorkerScheduler(), WorkerScheduler()]
    for worker in workers:
        worker.run_watchdogs = slow_watchdogs  # type: ignore[method-assign]
    results = await asyncio.gather(*(w.run_due_jobs(only={"watchdogs"}) for w in workers))
    assert peak == 1 and calls == 1
    assert sorted(r is None for r in results) == [False, True]
    run = await _run("watchdogs")
    assert run is not None and run.success_count == 1

    # Once the first runner has finished, the job is no longer due: a later pass skips it.
    assert await workers[1].run_due_jobs(only={"watchdogs"}) == {}
    await _clear_runs()


async def test_admin_sees_job_state_and_run_due_is_refused_while_running(
    db_session: AsyncSession,
) -> None:
    await _clear_runs()
    admin = await get_or_create_system_admin(db_session)
    await db_session.commit()
    headers = {"Authorization": f"Bearer {AuthService.create_access_token(admin)}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.get("/api/v1/scheduled-jobs", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["runs_in_api"] is False
        names = [j["job_name"] for j in body["jobs"]]
        assert names[0] == "profile_changes" and "day_close_AE" in names
        # Nothing has run yet. The backup is listed too, never due here: the backup container
        # runs it (audit REL-2).
        assert names[-1] == "backup"
        assert all(j["due"] for j in body["jobs"] if j["job_name"] != "backup")

        async with engine.connect() as holder:
            await holder.scalar(
                text("SELECT pg_try_advisory_lock(:key)"), {"key": SCHEDULER_LOCK_KEY}
            )
            await holder.commit()
            try:
                r = await client.post("/api/v1/scheduled-jobs/run-due", headers=headers)
                assert r.status_code == 409 and r.json()["code"] == "SCHEDULER_BUSY"
            finally:
                await holder.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": SCHEDULER_LOCK_KEY}
                )
                await holder.commit()
    async with async_session_factory() as session:
        assert (await session.execute(select(ScheduledJobRun))).first() is None
