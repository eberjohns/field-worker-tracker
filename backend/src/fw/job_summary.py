"""The scheduled jobs' state for the deploy summary (owner, 16 Dec 2026).

``deploy.sh status`` prints it (through ``tools/job_summary.py`` in the api container), and the
deploy workflows poll it after a deploy until the worker's first pass has finished, for up to
10 minutes, then put it in the run's summary.

Statuses, times and counts only: never names, IDs or error texts (an error can quote data).
A one-off job's counts are its result's whole numbers; every other key is left out.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from fw.modules.tasks import ScheduledJobRun

# Written by the scheduler at the end of every pass (fw.worker), so "the first pass after the
# deploy" can be seen: its time is after the worker started.
SCHEDULER_PASS = "scheduler_pass"


def _at(moment: datetime | None) -> str:
    return moment.strftime("%Y-%m-%dT%H:%MZ") if moment else "-"


def _counts(result: Mapping[str, object] | None) -> str:
    pairs = [
        f"{k}={v}"
        for k, v in (result or {}).items()
        if isinstance(v, int) and not isinstance(v, bool)
    ]
    return ", ".join(pairs) if pairs else "none"


def job_status(run: ScheduledJobRun | None) -> str:
    if run is None or (run.last_success_at is None and run.last_failure_at is None):
        return "never run"
    if run.last_failure_at is not None and (
        run.last_success_at is None or run.last_failure_at > run.last_success_at
    ):
        return (
            f"FAILED at {_at(run.last_failure_at)} (last success {_at(run.last_success_at)}; "
            "see the JOB_FAILURE alert)"
        )
    return f"ok, last success {_at(run.last_success_at)}, {run.success_count} successful run(s)"


def summary_lines(
    runs: Mapping[str, ScheduledJobRun],
    job_names: list[str],
    one_off_names: tuple[str, ...],
    scheduler_started: datetime | None,
) -> list[str]:
    """The summary, one line each. ``scheduler_started``: when the worker started (the deploy);
    None when unknown, then any recorded pass counts."""
    lines = [f"scheduler_started={_at(scheduler_started)}"]
    last_pass = runs.get(SCHEDULER_PASS)
    pass_at = last_pass.last_success_at if last_pass else None
    if pass_at is None:
        lines.append("first_pass=waiting (no pass recorded yet)")
    elif scheduler_started is not None and pass_at < scheduler_started:
        lines.append(f"first_pass=waiting (last pass {_at(pass_at)}, before the worker started)")
    else:
        lines.append(f"first_pass=done (last pass {_at(pass_at)})")
    for name in job_names:
        run = runs.get(name)
        if name in one_off_names:
            counts = _counts(run.last_result if run else None)
            lines.append(f"job {name} (one-off): {job_status(run)}; counts: {counts}")
        else:
            lines.append(f"job {name}: {job_status(run)}")
    return lines
