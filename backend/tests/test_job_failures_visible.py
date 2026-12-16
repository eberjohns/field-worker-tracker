"""Failed jobs and backups are visible; a failing job doesn't block later day closes (owner,
16 Dec 2026; pre-pilot audit REL-2, REL-3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import site_today
from fw.core.db import async_session_factory
from fw.job_health import BACKUP_JOB, system_problems
from fw.job_summary import SCHEDULER_PASS
from fw.main import app
from fw.modules.attendance import AttendanceService
from fw.modules.attendance.day_close import day_close_ref
from fw.modules.identity import AuthService
from fw.modules.notifications.models import Alert
from fw.modules.tasks import ScheduledJobRun
from fw.worker import JOB_RETRY_AFTER, WorkerScheduler, job_alert_ref
from tests.system_admin import get_or_create_system_admin
from tests.test_day_close_absent import _employee, _item, _not_on, _plan, _record, _user

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def _run(name: str, **kw: object) -> ScheduledJobRun:
    return ScheduledJobRun(job_name=name, success_count=1, **kw)


# --- What the dashboard lists (fw.job_health) ----------------------------------------------


def test_nothing_is_listed_when_all_is_well() -> None:
    runs = {
        SCHEDULER_PASS: _run(SCHEDULER_PASS, last_success_at=NOW - timedelta(minutes=1)),
        "watchdogs": _run("watchdogs", last_success_at=NOW - timedelta(minutes=10)),
        "retention_purge": _run("retention_purge", last_success_at=NOW - timedelta(hours=20)),
        BACKUP_JOB: _run(BACKUP_JOB, last_success_at=NOW - timedelta(hours=10)),
    }
    names = ["watchdogs", "retention_purge"]
    assert system_problems(runs, names, (), NOW, backups_expected=True) == []


def test_failed_and_late_jobs_are_listed() -> None:
    runs = {
        SCHEDULER_PASS: _run(SCHEDULER_PASS, last_success_at=NOW - timedelta(minutes=1)),
        "day_close_AE": _run(
            "day_close_AE",
            last_success_at=NOW - timedelta(days=2),
            last_failure_at=NOW - timedelta(minutes=3),
        ),
        "retention_purge": _run("retention_purge", last_success_at=NOW - timedelta(hours=27)),
        # A failure followed by a success is over.
        "yearly_archive": _run(
            "yearly_archive",
            last_failure_at=NOW - timedelta(hours=3),
            last_success_at=NOW - timedelta(hours=2),
        ),
        # A one-off that failed counts; one that succeeded long ago is never late.
        "one_off_a": _run("one_off_a", last_failure_at=NOW - timedelta(hours=1)),
        "one_off_b": _run("one_off_b", last_success_at=NOW - timedelta(days=9)),
    }
    names = ["day_close_AE", "retention_purge", "yearly_archive"]
    problems = system_problems(runs, names, ("one_off_a", "one_off_b"), NOW, backups_expected=False)
    assert [(p.kind, p.job_name) for p in problems] == [
        ("JOB_FAILED", "day_close_AE"),
        ("JOB_LATE", "retention_purge"),
        ("JOB_FAILED", "one_off_a"),
    ]
    assert problems[0].at == NOW - timedelta(minutes=3)
    assert problems[0].at_label == "Last failure"
    assert "retried every 15 minutes" in problems[0].message


def test_a_stopped_job_runner_is_listed_once_not_as_every_job_late() -> None:
    runs = {
        SCHEDULER_PASS: _run(SCHEDULER_PASS, last_success_at=NOW - timedelta(hours=30)),
        "watchdogs": _run("watchdogs", last_success_at=NOW - timedelta(hours=30)),
        "retention_purge": _run("retention_purge", last_success_at=NOW - timedelta(hours=40)),
    }
    problems = system_problems(
        runs, ["watchdogs", "retention_purge"], (), NOW, backups_expected=False
    )
    assert [p.kind for p in problems] == ["JOB_RUNNER_STOPPED"]
    assert problems[0].at == NOW - timedelta(hours=30)
    # No pass recorded at all (a developer's machine with no worker): nothing to say.
    assert system_problems({}, ["watchdogs"], (), NOW, backups_expected=False) == []


@pytest.mark.parametrize(
    ("backup", "expected", "kinds"),
    [
        (None, True, ["BACKUP_NOT_RECORDED"]),
        (None, False, []),
        (
            {
                "last_success_at": NOW - timedelta(days=2),
                "last_failure_at": NOW - timedelta(hours=1),
                "last_error": "pg_dump of fw_db",
            },
            True,
            ["BACKUP_FAILED"],
        ),
        ({"last_success_at": NOW - timedelta(hours=27)}, True, ["BACKUP_LATE"]),
        (
            {"last_success_at": NOW - timedelta(hours=2), "last_result": {"remote": "failed"}},
            True,
            ["BACKUP_REMOTE_FAILED"],
        ),
        (
            {"last_success_at": NOW - timedelta(hours=2), "last_result": {"remote": "skipped"}},
            True,
            [],
        ),
    ],
)
def test_backup_problems(
    backup: dict[str, object] | None, expected: bool, kinds: list[str]
) -> None:
    runs = {BACKUP_JOB: _run(BACKUP_JOB, **backup)} if backup is not None else {}
    problems = system_problems(runs, [], (), NOW, backups_expected=expected)
    assert [p.kind for p in problems] == kinds
    if kinds == ["BACKUP_FAILED"]:
        assert "(pg_dump of fw_db)" in problems[0].message


# --- One alert per failing job, and a wait before the retry (REL-3) -------------------------


async def _job_alerts(name: str) -> list[Alert]:
    async with async_session_factory() as s:
        return list(
            (
                await s.execute(
                    select(Alert)
                    .where(
                        Alert.alert_type == "JOB_FAILURE", Alert.details["job_name"].astext == name
                    )
                    .order_by(Alert.created_at)
                )
            )
            .scalars()
            .all()
        )


@pytest.mark.asyncio
async def test_a_failing_job_has_one_open_alert_that_closes_when_it_succeeds() -> None:
    name = f"test_job_{uuid4().hex[:8]}"
    scheduler = WorkerScheduler()

    async def boom(session: AsyncSession) -> dict[str, int]:
        raise RuntimeError("simulated failure")

    async def fine(session: AsyncSession) -> dict[str, int]:
        return {"done": 1}

    for _ in range(3):
        assert await scheduler._execute_job(name, boom) is None
    (alert,) = await _job_alerts(name)  # was: one alert a failure, every minute
    assert alert.status == "OPEN"
    assert alert.ref_id == job_alert_ref(name)
    assert alert.details["failures"] == 3
    assert "has failed 3 times" in alert.message and "simulated failure" in alert.message

    assert await scheduler._execute_job(name, fine) == {"done": 1}
    (alert,) = await _job_alerts(name)
    assert alert.status == "RESOLVED" and alert.resolved_at is not None

    # A new failure opens a new alert.
    assert await scheduler._execute_job(name, boom) is None
    alerts = await _job_alerts(name)
    assert [a.status for a in alerts] == ["RESOLVED", "OPEN"]
    assert alerts[1].details["failures"] == 1

    async with async_session_factory() as s:
        await s.execute(delete(Alert).where(Alert.ref_id == job_alert_ref(name)))
        await s.commit()


def test_a_failed_job_waits_before_it_is_retried() -> None:
    now = datetime.now(UTC)
    runs = {
        "document_expiry": ScheduledJobRun(
            job_name="document_expiry",
            last_success_at=now - timedelta(days=2),
            last_failure_at=now - timedelta(minutes=5),
        ),
        "day_close_AE": ScheduledJobRun(
            job_name="day_close_AE",
            last_covered_date=site_today("AE") - timedelta(days=5),
            last_success_at=now - timedelta(days=4),
            last_failure_at=now - timedelta(minutes=1),
        ),
    }
    waiting = WorkerScheduler.due_jobs(runs, "AE")
    assert "document_expiry" not in waiting and "day_close_AE" not in waiting
    # "Run due jobs now" (Settings > System) retries at once.
    now_due = WorkerScheduler.due_jobs(runs, "AE", retry_failed_now=True)
    assert "document_expiry" in now_due and "day_close_AE" in now_due
    # After the wait, it is due again.
    for run in runs.values():
        run.last_failure_at = now - JOB_RETRY_AFTER - timedelta(minutes=1)
    later = WorkerScheduler.due_jobs(runs, "AE")
    assert "document_expiry" in later and "day_close_AE" in later


# --- One bad worker-day no longer blocks day close (REL-3) ----------------------------------


@pytest.mark.asyncio
async def test_one_bad_worker_day_no_longer_blocks_day_close(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    day = site_today("AE") - timedelta(days=1)
    item = await _item(db_session)
    bad = await _employee(db_session, _not_on(day))
    good = await _employee(db_session, _not_on(day))
    await _plan(db_session, bad, item, day)
    await _plan(db_session, good, item, day)

    original = AttendanceService.recalculate_day

    async def flaky(*args: object, **kwargs: object) -> object:
        record = await original(*args, **kwargs)  # type: ignore[arg-type]
        if args[1] == bad.id:
            raise RuntimeError("simulated bad record")  # after writing: the savepoint undoes it
        return record

    monkeypatch.setattr(AttendanceService, "recalculate_day", flaky)
    result = await WorkerScheduler().run_day_close("AE", day)

    # The job succeeded, so the scheduler records the day and goes on to the next one.
    assert result is not None
    assert result["failed"] == 1 and result["absent"] >= 1
    good_record = await _record(db_session, good, day)
    assert good_record is not None and good_record.business_status == "ABSENT"
    assert await _record(db_session, bad, day) is None  # rolled back, left open

    alert = (
        await db_session.execute(
            select(Alert).where(Alert.ref_id == day_close_ref("AE", day), Alert.status == "OPEN")
        )
    ).scalar_one()
    assert alert.alert_type == "DAY_CLOSE_INCOMPLETE" and alert.target_role == "ADMIN"
    assert alert.details["tally_ids"] == [bad.tally_id]
    assert bad.tally_id in alert.message

    # The Admin dashboard lists it.
    admin = await get_or_create_system_admin(db_session)
    await db_session.commit()
    headers = {"Authorization": f"Bearer {AuthService.create_access_token(admin)}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        summary = (await c.get("/api/v1/dashboard/summary", headers=headers)).json()
    incomplete = [p for p in summary["system_problems"] if p["kind"] == "DAY_CLOSE_INCOMPLETE"]
    assert any(bad.tally_id in p["message"] for p in incomplete)

    await db_session.execute(delete(Alert).where(Alert.id == alert.id))
    await db_session.commit()


# --- The Admin dashboard shows a failed backup (REL-2) --------------------------------------


@pytest.mark.asyncio
async def test_the_admin_dashboard_shows_a_failed_backup(db_session: AsyncSession) -> None:
    now = datetime.now(UTC)
    await db_session.execute(delete(ScheduledJobRun).where(ScheduledJobRun.job_name == BACKUP_JOB))
    # What infra/backup/backup.sh records when a step fails.
    db_session.add(
        ScheduledJobRun(
            job_name=BACKUP_JOB,
            last_started_at=now - timedelta(minutes=2),
            last_success_at=now - timedelta(days=1, hours=1),
            last_failure_at=now - timedelta(minutes=1),
            last_error="pg_dump of fw_db",
            success_count=4,
        )
    )
    admin = await get_or_create_system_admin(db_session)
    supervisor_emp = await _employee(db_session, "FRIDAY", role="SUPERVISOR")
    _, supervisor_token = await _user(db_session, supervisor_emp, "SUPERVISOR")
    await db_session.commit()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            admin_view = await c.get(
                "/api/v1/dashboard/summary",
                headers={"Authorization": f"Bearer {AuthService.create_access_token(admin)}"},
            )
            supervisor_view = await c.get(
                "/api/v1/dashboard/summary",
                headers={"Authorization": f"Bearer {supervisor_token}"},
            )
            jobs = await c.get(
                "/api/v1/scheduled-jobs",
                headers={"Authorization": f"Bearer {AuthService.create_access_token(admin)}"},
            )
        assert admin_view.status_code == 200, admin_view.text
        (backup,) = [p for p in admin_view.json()["system_problems"] if p["job_name"] == BACKUP_JOB]
        assert backup["kind"] == "BACKUP_FAILED"
        assert "(pg_dump of fw_db)" in backup["message"]
        assert backup["at_label"] == "Last failure"
        # Admin only.
        assert supervisor_view.status_code == 200
        assert supervisor_view.json()["system_problems"] is None
        # Settings > System lists the backup with the other jobs.
        (row,) = [j for j in jobs.json()["jobs"] if j["job_name"] == BACKUP_JOB]
        assert row["last_error"] == "pg_dump of fw_db" and row["due"] is False
    finally:
        await db_session.execute(
            delete(ScheduledJobRun).where(ScheduledJobRun.job_name == BACKUP_JOB)
        )
        await db_session.commit()
