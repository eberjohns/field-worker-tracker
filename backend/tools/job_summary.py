"""Print the scheduled jobs' state for the deploy summary (owner, 16 Dec 2026).

    python tools/job_summary.py [--since 2026-12-16T14:20:05Z]

``--since``: when the worker started (``deploy.sh status`` passes the worker container's start
time); the first pass counts as done only when it ended after that. Statuses, times and counts
only (``fw.job_summary``). Read only. Always exits 0: the summary never fails a deploy.
"""

import argparse
import asyncio
from datetime import datetime

from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.job_health import BACKUP_JOB
from fw.job_summary import summary_lines
from fw.modules.tasks import ScheduledJobRun
from fw.worker import DAILY_JOBS, ONE_OFF_JOBS, job_names_by_country


async def main(since: datetime | None) -> None:
    async with async_session_factory() as session:
        rows = (await session.execute(select(ScheduledJobRun))).scalars().all()
    runs = {r.job_name: r for r in rows}
    names = [
        "profile_changes",
        "watchdogs",
        *job_names_by_country(),
        *DAILY_JOBS,
        *ONE_OFF_JOBS,
        BACKUP_JOB,  # recorded by infra/backup/backup.sh (audit REL-2)
    ]
    for line in summary_lines(runs, names, ONE_OFF_JOBS, since):
        print(line)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", help="when the worker started, ISO 8601 UTC")
    args = parser.parse_args()
    started = datetime.fromisoformat(args.since.replace("Z", "+00:00")) if args.since else None
    try:
        asyncio.run(main(started))
    except Exception as exc:  # the summary is information; it never fails the deploy
        print(f"jobs=unavailable ({type(exc).__name__})")
