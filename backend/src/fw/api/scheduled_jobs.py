"""Scheduled jobs (Settings > System, Admin): when each timed job last ran, and "Run due jobs now".

The timed jobs live in ``fw.worker``: the worker container runs them, or the API process when
``RUN_SCHEDULER_IN_API`` is true (single-process hosting such as Render, runbook 09).
"""

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from fw.core.config import get_settings
from fw.core.errors import AppError
from fw.modules.identity import User, require_role

router = APIRouter(prefix="/scheduled-jobs", tags=["scheduled-jobs"])


class ScheduledJobStatus(BaseModel):
    job_name: str
    due: bool
    pending_days: list[date]
    last_started_at: datetime | None
    last_success_at: datetime | None
    last_covered_date: date | None
    last_failure_at: datetime | None
    last_error: str | None
    last_result: dict[str, Any] | None
    success_count: int


class ScheduledJobsResponse(BaseModel):
    runs_in_api: bool
    deployment_country: str
    jobs: list[ScheduledJobStatus]


class RunDueJobsResponse(BaseModel):
    ran: dict[str, Any]
    jobs: list[ScheduledJobStatus]


async def _status() -> list[ScheduledJobStatus]:
    from fw.worker import DAILY_JOBS, WorkerScheduler

    country = get_settings().DEPLOYMENT_COUNTRY
    runs = await WorkerScheduler.load_runs()
    due = WorkerScheduler.due_jobs(runs, country)
    names = [
        "profile_changes",
        "watchdogs",
        f"day_close_{country}",
        f"pending_visits_{country}",
        *DAILY_JOBS,
    ]
    out: list[ScheduledJobStatus] = []
    for name in names:
        run = runs.get(name)
        out.append(
            ScheduledJobStatus(
                job_name=name,
                due=name in due,
                pending_days=due.get(name, []),
                last_started_at=run.last_started_at if run else None,
                last_success_at=run.last_success_at if run else None,
                last_covered_date=run.last_covered_date if run else None,
                last_failure_at=run.last_failure_at if run else None,
                last_error=run.last_error if run else None,
                last_result=run.last_result if run else None,
                success_count=run.success_count if run else 0,
            )
        )
    return out


@router.get("", response_model=ScheduledJobsResponse)
async def list_scheduled_jobs(
    current_user: User = Depends(require_role("ADMIN")),
) -> ScheduledJobsResponse:
    """Each timed job: due or not, the days still to process, last success and last failure."""
    settings = get_settings()
    return ScheduledJobsResponse(
        runs_in_api=settings.RUN_SCHEDULER_IN_API,
        deployment_country=settings.DEPLOYMENT_COUNTRY,
        jobs=await _status(),
    )


@router.post("/run-due", response_model=RunDueJobsResponse)
async def run_due_jobs_now(
    current_user: User = Depends(require_role("ADMIN")),
) -> RunDueJobsResponse:
    """Run every due job now, with the same lock as the scheduler (409 while it is running)."""
    from fw.worker import WorkerScheduler

    ran = await WorkerScheduler().run_due_jobs()
    if ran is None:
        raise AppError(
            code="SCHEDULER_BUSY",
            message="The scheduled jobs are running right now. Try again in a minute.",
            status_code=409,
        )
    return RunDueJobsResponse(ran=ran, jobs=await _status())
