"""The deploy summary of the scheduled jobs (owner, 16 Dec 2026): statuses, times and one-off
counts only, and whether the worker's first pass after the deploy has finished."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.job_summary import SCHEDULER_PASS, summary_lines
from fw.modules.tasks import ScheduledJobRun
from fw.worker import WorkerScheduler

STARTED = datetime(2031, 1, 1, 10, 0, tzinfo=UTC)
ONE_OFF = ("recalc_paid_days_off_dec89",)


def _run(name: str, **kw) -> ScheduledJobRun:
    return ScheduledJobRun(job_name=name, success_count=kw.pop("success_count", 1), **kw)


def test_first_pass_waits_for_a_pass_after_the_worker_started() -> None:
    assert "first_pass=waiting (no pass recorded yet)" in summary_lines({}, [], ONE_OFF, STARTED)
    before = {SCHEDULER_PASS: _run(SCHEDULER_PASS, last_success_at=STARTED - timedelta(minutes=3))}
    assert summary_lines(before, [], ONE_OFF, STARTED)[1].startswith("first_pass=waiting")
    after = {SCHEDULER_PASS: _run(SCHEDULER_PASS, last_success_at=STARTED + timedelta(minutes=1))}
    assert summary_lines(after, [], ONE_OFF, STARTED)[1] == (
        "first_pass=done (last pass 2031-01-01T10:01Z)"
    )


def test_statuses_and_one_off_counts_only_never_texts() -> None:
    runs = {
        "day_close_AE": _run(
            "day_close_AE", last_success_at=STARTED, success_count=14, last_result={"absent": 3}
        ),
        "document_expiry": _run(
            "document_expiry",
            last_success_at=STARTED - timedelta(days=1),
            last_failure_at=STARTED,
            last_error="Failed: worker T1234 Some Name",
        ),
        ONE_OFF[0]: _run(
            ONE_OFF[0],
            last_success_at=STARTED,
            last_result={"found": 3, "recalculated": 2, "note": "T1234 Some Name", "ok": True},
        ),
    }
    lines = summary_lines(
        runs, ["day_close_AE", "document_expiry", "watchdogs", ONE_OFF[0]], ONE_OFF, STARTED
    )
    text = "\n".join(lines)
    assert "job day_close_AE: ok, last success 2031-01-01T10:00Z, 14 successful run(s)" in lines
    assert "absent" not in text  # a regular job's result is not printed
    assert any(
        line.startswith("job document_expiry: FAILED at 2031-01-01T10:00Z") for line in lines
    )
    assert "job watchdogs: never run" in lines
    assert (
        f"job {ONE_OFF[0]} (one-off): ok, last success 2031-01-01T10:00Z, 1 successful run(s); "
        "counts: found=3, recalculated=2"
    ) in lines
    assert "T1234" not in text and "Some Name" not in text


@pytest.mark.asyncio
async def test_each_scheduler_pass_records_its_end(db_session: AsyncSession) -> None:
    before = datetime.now(UTC)
    await WorkerScheduler().run_due_jobs(only=set())
    row = await db_session.scalar(
        select(ScheduledJobRun)
        .where(ScheduledJobRun.job_name == SCHEDULER_PASS)
        .execution_options(populate_existing=True)
    )
    assert row is not None and row.last_success_at is not None
    assert row.last_success_at >= before - timedelta(seconds=1)
    assert (row.last_result or {}).get("jobs_run") == 0
