"""What needs the Admin's attention in the timed jobs and the backups (owner, 16 Dec 2026; audit
REL-2, REL-3).

The Admin dashboard (``GET /dashboard/summary``) lists these problems. The API computes them on
every read from ``scheduled_job_runs``, so a stopped job runner shows too: it can't raise an
alert itself.

- **The job runner stopped:** no scheduler pass for 30 minutes (a pass runs every minute).
- **A job failed:** its last failure is after its last success. It is retried every 15 minutes
  (``fw.worker.JOB_RETRY_AFTER``) and has one JOB_FAILURE alert, which closes itself on success.
- **A job is late:** a recurring job hasn't succeeded for 26 hours (they run at least daily).
- **Backups:** ``infra/backup/backup.sh`` records each run as the job ``backup``. A failed last
  backup, no success for 26 hours, a failed remote copy, or (on a server) no backup recorded.

Statuses, times and the backup step that failed only: never names or the jobs' error texts (an
error can quote data; those are in the JOB_FAILURE alert and the worker log).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from fw.job_summary import SCHEDULER_PASS
from fw.modules.tasks import ScheduledJobRun

BACKUP_JOB = "backup"
RUNNER_STOPPED_AFTER = timedelta(minutes=30)
JOB_LATE_AFTER = timedelta(hours=26)
BACKUP_LATE_AFTER = timedelta(hours=26)


@dataclass(frozen=True)
class SystemProblem:
    kind: str  # JOB_RUNNER_STOPPED, JOB_FAILED, JOB_LATE, BACKUP_*; see system_problems
    message: str
    job_name: str | None = None
    at: datetime | None = None
    at_label: str | None = None  # what ``at`` is: "Last run", "Last failure", "Last success"


def _failed(run: ScheduledJobRun) -> bool:
    return run.last_failure_at is not None and (
        run.last_success_at is None or run.last_failure_at > run.last_success_at
    )


def _backup_problems(
    run: ScheduledJobRun | None, now: datetime, expected: bool
) -> list[SystemProblem]:
    if run is None:
        if not expected:
            return []
        return [
            SystemProblem(
                kind="BACKUP_NOT_RECORDED",
                job_name=BACKUP_JOB,
                message=(
                    "No backup is recorded in the app yet. Backups record themselves from "
                    "v1.82.0 on: the next daily backup or deploy shows here. If this stays "
                    "after a day, check the backup container."
                ),
            )
        ]
    if _failed(run):
        step = (run.last_error or "").strip()
        return [
            SystemProblem(
                kind="BACKUP_FAILED",
                job_name=BACKUP_JOB,
                message=(
                    f"The last backup failed{f' ({step})' if step else ''}. The copies already "
                    "kept are not affected; check the backup container's log."
                ),
                at=run.last_failure_at,
                at_label="Last failure",
            )
        ]
    out: list[SystemProblem] = []
    if run.last_success_at is not None and now - run.last_success_at > BACKUP_LATE_AFTER:
        out.append(
            SystemProblem(
                kind="BACKUP_LATE",
                job_name=BACKUP_JOB,
                message="No backup has succeeded for more than 26 hours: check the backup container.",
                at=run.last_success_at,
                at_label="Last success",
            )
        )
    if (run.last_result or {}).get("remote") == "failed":
        out.append(
            SystemProblem(
                kind="BACKUP_REMOTE_FAILED",
                job_name=BACKUP_JOB,
                message="The last backup's copy to the remote store failed; the copy on the server is kept.",
                at=run.last_success_at,
                at_label="Last backup",
            )
        )
    return out


def system_problems(
    runs: Mapping[str, ScheduledJobRun],
    job_names: Iterable[str],
    one_off_names: Iterable[str],
    now: datetime,
    *,
    backups_expected: bool,
) -> list[SystemProblem]:
    """The problems, most serious first. ``job_names``: the recurring jobs; ``one_off_names``:
    the one-off jobs (a failure counts, lateness doesn't). ``backups_expected``: a server
    (staging, production), where no backup recorded is a problem; not on a developer's machine."""
    problems: list[SystemProblem] = []
    last_pass = runs.get(SCHEDULER_PASS)
    stopped = (
        last_pass is not None
        and last_pass.last_success_at is not None
        and now - last_pass.last_success_at > RUNNER_STOPPED_AFTER
    )
    if stopped and last_pass is not None:
        problems.append(
            SystemProblem(
                kind="JOB_RUNNER_STOPPED",
                message=(
                    "The job runner has stopped: day close, reminders and the other timed jobs "
                    "are not running. Check the worker container; missed days are caught up "
                    "when it starts again (up to 31 days)."
                ),
                at=last_pass.last_success_at,
                at_label="Last run",
            )
        )
    one_offs = set(one_off_names)
    for name in [*job_names, *one_offs]:
        run = runs.get(name)
        if run is None:
            continue
        if _failed(run):
            problems.append(
                SystemProblem(
                    kind="JOB_FAILED",
                    job_name=name,
                    message=(
                        f"The job {name} failed. It is retried every 15 minutes; the JOB_FAILURE "
                        "alert has the error and closes itself when the job succeeds."
                    ),
                    at=run.last_failure_at,
                    at_label="Last failure",
                )
            )
        elif (
            not stopped
            and name not in one_offs
            and run.last_success_at is not None
            and now - run.last_success_at > JOB_LATE_AFTER
        ):
            problems.append(
                SystemProblem(
                    kind="JOB_LATE",
                    job_name=name,
                    message=f"The job {name} hasn't succeeded for more than 26 hours.",
                    at=run.last_success_at,
                    at_label="Last success",
                )
            )
    problems.extend(_backup_problems(runs.get(BACKUP_JOB), now, backups_expected))
    return problems
