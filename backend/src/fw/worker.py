"""Background worker and task scheduler.

The same scheduler runs in the worker container (``python -m fw.worker``) and, on
single-process hosting (``RUN_SCHEDULER_IN_API=true``, Render), inside the API process. A
PostgreSQL advisory lock lets only one runner work at a time, anywhere. What is due is read from
``scheduled_job_runs``, so a runner that starts after a gap (a restart, a sleeping free
instance) catches up: day close and pending visits for every missed site-local day, and every
other daily job once.
"""

import asyncio
import json
import sys
from collections.abc import Callable, Coroutine, Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import structlog
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import (
    get_country_timezone,
    get_system_clock,
    site_countries,
    site_now,
    site_today,
)
from fw.core.config import get_settings
from fw.core.db import async_session_factory, engine
from fw.core.logging import setup_logging
from fw.job_summary import SCHEDULER_PASS
from fw.modules.archive.repository import ArchiveRepository
from fw.modules.archive.service import ArchiveService
from fw.modules.attendance.day_close import DayCloseService
from fw.modules.attendance.paid_days_off_recalc import recalculate_paid_days_off
from fw.modules.attendance.pending_visits import PendingVisitsService
from fw.modules.attendance.watchdogs import AttendanceWatchdogs
from fw.modules.notifications.models import Alert
from fw.modules.notifications.service import NotificationService
from fw.modules.org import OrgService
from fw.modules.org.end_date_shift import shift_deactivation_end_dates
from fw.modules.scheduling.materialise import RosterMaterialiser
from fw.modules.settings import load_countries
from fw.modules.settings.service import SettingsService
from fw.modules.tasks import ScheduledJobRun
from fw.rules.attendance.day_close import (
    DAY_CLOSE_DELAY_KEY,
    DEFAULT_DAY_CLOSE_DELAY_MINUTES,
    day_close_delay_or_default,
    last_closable_day,
)

logger = structlog.get_logger("fw.worker")

# One key for every runner (worker container, API processes): pg_try_advisory_lock(key).
SCHEDULER_LOCK_KEY = 4_720_113_001
WATCHDOG_EVERY = timedelta(minutes=15)
# A day-based job never catches up more than this many site days in one pass.
MAX_CATCH_UP_DAYS = 31
DAILY_JOBS = ("roster_materialise", "document_expiry", "retention_purge", "yearly_archive")
# Run once, after the deploy that brings them: due until one run succeeds. A failed run is tried
# again after ONE_OFF_RETRY_AFTER, not on every pass (one alert, not one a minute).
ONE_OFF_JOBS = ("recalc_paid_days_off_dec89", "shift_end_dates_dec90")
ONE_OFF_RETRY_AFTER = timedelta(hours=6)
# Any other job that failed is retried after JOB_RETRY_AFTER, not on every pass (audit REL-3:
# it was every minute, forever). "Run due jobs now" (Settings > System) retries at once.
JOB_RETRY_AFTER = timedelta(minutes=15)
JOB_FAILURE_ALERT = "JOB_FAILURE"
JOB_ALERT_REF_TYPE = "BACKGROUND_JOB"
# Touched every HEARTBEAT_EVERY seconds while the event loop runs: the container's health check
# (docker-compose.vps.yml) reads its age. Independent of the jobs, so a long job doesn't
# make the worker look dead; a stuck loop does.
HEARTBEAT_FILE = Path("/tmp/fw-worker-heartbeat")
HEARTBEAT_EVERY = 30.0


def job_names_by_country() -> list[str]:
    """``day_close_AE``, ``pending_visits_AE``, ``day_close_SA``, … for every country."""
    return [name for c in site_countries() for name in (f"day_close_{c}", f"pending_visits_{c}")]


def _json_safe(result: Any) -> dict[str, Any]:
    value = json.loads(json.dumps(result, default=str))
    return value if isinstance(value, dict) else {"value": value}


def _now() -> datetime:
    return get_system_clock().now()


def job_alert_ref(job_name: str) -> UUID:
    """The JOB_FAILURE alert's ``ref_id`` for a job: the same for every failure of that job, so
    there is one open alert per job (audit REL-3)."""
    return uuid5(NAMESPACE_URL, f"fw-scheduled-job:{job_name}")


class WorkerScheduler:
    """Production background job scheduler for periodic watchdogs, daily detection, and retention maintenance."""

    def __init__(self) -> None:
        self._stop_event = asyncio.Event()

    async def _execute_job(
        self,
        job_name: str,
        coro_func: Callable[[AsyncSession], Coroutine[Any, Any, Any]],
    ) -> Any:
        """Run a job in an isolated DB session, logging start/completion and raising Admin alert on failure."""
        logger.info("job_started", job_name=job_name)
        async with async_session_factory() as session:
            try:
                result = await coro_func(session)
                await session.commit()
                logger.info("job_completed", job_name=job_name, result=str(result))
                await self._resolve_failure_alert(job_name)  # never raises
                return result
            except Exception as exc:
                await session.rollback()
                logger.error("job_failed", job_name=job_name, error=str(exc))
                # Raise admin alert on separate session so rollback doesn't discard alert
                await self._raise_failure_alert(job_name, str(exc))
                return None

    async def _raise_failure_alert(self, job_name: str, error_message: str) -> None:
        """One open JOB_FAILURE alert per job for administrators (audit REL-3): a repeat
        failure updates it (the count, the last error and time) instead of adding another."""
        try:
            async with async_session_factory() as alert_session:
                now = _now().isoformat()
                ref = job_alert_ref(job_name)
                open_alert = (
                    await alert_session.execute(
                        select(Alert)
                        .where(
                            Alert.alert_type == JOB_FAILURE_ALERT,
                            Alert.ref_type == JOB_ALERT_REF_TYPE,
                            Alert.ref_id == ref,
                            Alert.status == "OPEN",
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                retry = int(JOB_RETRY_AFTER.total_seconds() // 60)
                if open_alert is None:
                    await NotificationService.create_alert(
                        session=alert_session,
                        alert_type=JOB_FAILURE_ALERT,
                        title=f"Background Job Failed: {job_name}",
                        message=(
                            f"Scheduled background job '{job_name}' failed with error: "
                            f"{error_message}. It is retried every {retry} minutes; this alert "
                            "closes itself when the job succeeds."
                        ),
                        ref_type=JOB_ALERT_REF_TYPE,
                        ref_id=ref,
                        target_role="ADMIN",
                        details={
                            "job_name": job_name,
                            "error": error_message,
                            "failures": 1,
                            "first_failed_at": now,
                            "last_failed_at": now,
                        },
                    )
                else:
                    details = dict(open_alert.details or {})
                    failures = int(details.get("failures") or 1) + 1
                    details.update(failures=failures, error=error_message, last_failed_at=now)
                    open_alert.details = details
                    open_alert.message = (
                        f"Scheduled background job '{job_name}' has failed {failures} times; "
                        f"last error: {error_message}. It is retried every {retry} minutes; this "
                        "alert closes itself when the job succeeds."
                    )
                await alert_session.commit()
        except Exception as alert_exc:
            logger.error(
                "job_failure_alert_creation_failed", job_name=job_name, error=str(alert_exc)
            )

    @staticmethod
    async def _resolve_failure_alert(job_name: str) -> None:
        """The job succeeded: its open JOB_FAILURE alert, if any, is resolved (by the system).
        Never fails the job."""
        try:
            async with async_session_factory() as session:
                if await NotificationService.resolve_alerts_for_ref(
                    session, JOB_ALERT_REF_TYPE, job_alert_ref(job_name)
                ):
                    logger.info("job_failure_alert_resolved", job_name=job_name)
                await session.commit()
        except Exception as exc:
            logger.warning("job_failure_alert_not_resolved", job_name=job_name, error=str(exc))

    async def run_watchdogs(self) -> dict[str, int]:
        """Check worker inactivity and stale devices."""

        async def _job(session: AsyncSession) -> dict[str, int]:
            stale_hours = await SettingsService.get_setting(
                session, "stale_device_hours", default=24
            )
            try:
                stale_hrs_int = int(stale_hours) if stale_hours else 24
            except (ValueError, TypeError):
                stale_hrs_int = 24

            # Each country on its own site date and setting (one server for every country,
            # DEC-74; audit 2026-12-09 H2, L2).
            no_act_count = 0
            for country in site_countries():
                no_act_minutes = await SettingsService.get_setting(
                    session,
                    "no_activity_alert_after_minutes",
                    country=country,
                    as_of=site_today(country),
                    default=60,
                )
                try:
                    no_act_min_int = int(no_act_minutes) if no_act_minutes else 60
                except (ValueError, TypeError):
                    no_act_min_int = 60
                no_act_count += await AttendanceWatchdogs.check_no_activity(
                    session=session,
                    today_date=site_today(country),
                    no_activity_alert_after_minutes=no_act_min_int,
                    country=country,
                )
            stale_count = await AttendanceWatchdogs.check_stale_devices(
                session=session,
                stale_device_hours=stale_hrs_int,
            )
            return {"no_activity_alerts": no_act_count, "stale_device_alerts": stale_count}

        return await self._execute_job("watchdogs", _job)

    async def run_day_close(self, country: str, target_date: date | None = None) -> dict[str, int]:
        """A site day that has ended (default yesterday): planned days with no attendance become
        ABSENT (review)."""
        day = target_date or site_today(country) - timedelta(days=1)

        async def _job(session: AsyncSession) -> dict[str, int]:
            return await DayCloseService.close_day(session, day, country)

        return await self._execute_job(f"day_close_{country}", _job)

    async def run_roster_materialise(self) -> dict[str, Any]:
        """Keep Base Planner templates materialised from tomorrow to roster_materialise_weeks."""

        async def _job(session: AsyncSession) -> dict[str, Any]:
            return (await RosterMaterialiser.run(session)).as_dict()

        return await self._execute_job("roster_materialise", _job)

    async def run_pending_visits(
        self, country: str, target_date: date | None = None
    ) -> dict[str, int]:
        """Detect unvisited scheduled sites for a day that has ended (default yesterday) and send
        reminders."""
        day = target_date or site_today(country) - timedelta(days=1)

        async def _job(session: AsyncSession) -> dict[str, int]:
            detected = await PendingVisitsService.detect_pending_visits(
                session=session,
                target_date=day,
                country=country,
            )
            reminders = await PendingVisitsService.check_pending_visit_reminders(
                session=session,
            )
            return {"pending_visits_detected": detected, "reminders_sent": reminders}

        return await self._execute_job(f"pending_visits_{country}", _job)

    async def run_profile_changes(self) -> dict[str, int]:
        """Apply future-dated profile changes (grade, staff type, driver) whose date has come."""

        async def _job(session: AsyncSession) -> dict[str, int]:
            return await OrgService.apply_due_profile_changes(session)

        return await self._execute_job("profile_changes", _job)

    async def run_document_expiry(self) -> int:
        """Scan active employee documents and raise DOC_EXPIRY alerts."""

        async def _job(session: AsyncSession) -> int:
            return await NotificationService.check_document_expiry_alerts(session)

        return await self._execute_job("document_expiry", _job)

    async def run_retention_purge(self) -> dict[str, Any]:
        """Purge sync_changes (>60d) and expired alerts (>6mo) per DEC-38."""

        async def _job(session: AsyncSession) -> dict[str, Any]:
            result = await ArchiveService.run_retention_purge(
                session=session,
                sync_days=60,
                notif_months=6,
            )
            return {
                "sync_changes_purged": result.sync_changes_purged,
                "notifications_purged": result.notification_logs_purged,
                "stream_tickets_purged": result.stream_tickets_purged,
            }

        return await self._execute_job("retention_purge", _job)

    async def run_yearly_archive(self) -> dict[str, Any]:
        """Archive events for previous calendar year without purging (purging remains manual Admin action)."""

        async def _job(session: AsyncSession) -> dict[str, Any]:
            prev_year = datetime.now(UTC).year - 1
            existing = await ArchiveRepository.get_by_year(session, prev_year)
            if existing:
                return {"status": "SKIPPED_ALREADY_ARCHIVED", "year": prev_year}

            archive = await ArchiveService.create_yearly_archive(
                session=session,
                year=prev_year,
                purge_live_events=False,
            )
            return {
                "status": "ARCHIVED",
                "year": prev_year,
                "archive_id": str(archive.id),
                "record_count": archive.record_count,
            }

        return await self._execute_job("yearly_archive", _job)

    async def run_recalc_paid_days_off(self) -> dict[str, int]:
        """One-off (owner, 16 Dec 2026): recalculate the holidays and weekly offs calculated
        before DEC-89 made them paid days off, in months whose payroll is not approved."""

        async def _job(session: AsyncSession) -> dict[str, int]:
            return await recalculate_paid_days_off(session)

        return await self._execute_job("recalc_paid_days_off_dec89", _job)

    async def run_shift_end_dates(self) -> dict[str, int]:
        """One-off (owner, 16 Dec 2026): end dates saved by deactivations before DEC-90 (the
        first day off) become the last working day."""

        async def _job(session: AsyncSession) -> dict[str, int]:
            return await shift_deactivation_end_dates(session)

        return await self._execute_job("shift_end_dates_dec90", _job)

    async def run_all_once(self) -> None:
        """Execute all scheduled jobs once (useful for tests and manual invocations)."""
        # Profile changes first: everything after reads the profile in force today (DEC-68).
        await self.run_profile_changes()
        await self.run_watchdogs()
        for country in site_countries():
            await self.run_day_close(country)
            await self.run_pending_visits(country)
        await self.run_roster_materialise()
        await self.run_document_expiry()
        await self.run_retention_purge()
        await self.run_yearly_archive()

    # --- Due jobs, shared state, one runner at a time ---------------------------------------

    @staticmethod
    async def load_runs() -> dict[str, ScheduledJobRun]:
        async with async_session_factory() as session:
            rows = (await session.execute(select(ScheduledJobRun))).scalars().all()
            return {r.job_name: r for r in rows}

    @staticmethod
    async def load_day_close_delays() -> dict[str, int]:
        """Each country's ``day_close_delay_minutes`` in force today (its own or the global
        value; the default when it is missing or unusable)."""
        async with async_session_factory() as session:
            return {
                c: day_close_delay_or_default(
                    await SettingsService.get_setting(
                        session,
                        key=DAY_CLOSE_DELAY_KEY,
                        country=c,
                        as_of=site_today(c),
                        default=DEFAULT_DAY_CLOSE_DELAY_MINUTES,
                    )
                )
                for c in site_countries()
            }

    @staticmethod
    async def _record(
        job_name: str,
        *,
        started_at: datetime,
        result: Any,
        covered_date: date | None = None,
    ) -> None:
        """Store the outcome of one run (None means it failed) in ``scheduled_job_runs``."""
        now = _now()
        values: dict[str, Any] = {"job_name": job_name, "last_started_at": started_at}
        update: dict[str, Any]
        if result is None:
            values.update(last_failure_at=now, last_error="Failed: see the JOB_FAILURE alert")
            update = {k: v for k, v in values.items() if k != "job_name"}
        else:
            values.update(
                last_success_at=now,
                last_result=_json_safe(result),
                last_error=None,
                success_count=1,
            )
            if covered_date is not None:
                values["last_covered_date"] = covered_date
            update = {k: v for k, v in values.items() if k not in ("job_name", "success_count")}
            update["success_count"] = ScheduledJobRun.success_count + 1
        stmt = pg_insert(ScheduledJobRun).values(**values)
        stmt = stmt.on_conflict_do_update(index_elements=["job_name"], set_=update)
        async with async_session_factory() as session:
            await session.execute(stmt)
            await session.commit()

    @staticmethod
    def _local_date(at: datetime | None, country: str) -> date | None:
        return at.astimezone(get_country_timezone(country)).date() if at else None

    @classmethod
    def _daily_due(cls, run: ScheduledJobRun | None, country: str) -> bool:
        last = cls._local_date(run.last_success_at if run else None, country)
        return last is None or last < site_today(country)

    @staticmethod
    def retry_waiting(run: ScheduledJobRun | None) -> bool:
        """The job's last run failed less than JOB_RETRY_AFTER ago (and nothing succeeded
        since): it waits instead of running, and alerting, on every pass (audit REL-3)."""
        return (
            run is not None
            and run.last_failure_at is not None
            and (run.last_success_at is None or run.last_failure_at > run.last_success_at)
            and _now() - run.last_failure_at < JOB_RETRY_AFTER
        )

    @staticmethod
    def catch_up_dates(run: ScheduledJobRun | None, yesterday: date) -> list[date]:
        """The ended site days a day-based job still has to process, oldest first."""
        start = yesterday
        if run is not None and run.last_covered_date is not None:
            start = run.last_covered_date + timedelta(days=1)
        start = max(start, yesterday - timedelta(days=MAX_CATCH_UP_DAYS - 1))
        return [start + timedelta(days=n) for n in range((yesterday - start).days + 1)]

    @classmethod
    def due_jobs(
        cls,
        runs: dict[str, ScheduledJobRun],
        country: str,
        day_close_delays: Mapping[str, int] | None = None,
        *,
        retry_failed_now: bool = False,
    ) -> dict[str, list[date]]:
        """Job name -> the site days still to process ([] for jobs that are not day-based).

        ``day_close_delays``: minutes each country's day close waits after its midnight
        (``day_close_delay_minutes``; the default for a country not given).
        ``retry_failed_now``: a job that failed recently is due too (``retry_waiting``);
        "Run due jobs now" sets it.
        """
        due: dict[str, list[date]] = {}
        if any(cls._daily_due(runs.get("profile_changes"), c) for c in site_countries()):
            due["profile_changes"] = []
        watchdogs = runs.get("watchdogs")
        if (
            watchdogs is None
            or watchdogs.last_success_at is None
            or _now() - watchdogs.last_success_at >= WATCHDOG_EVERY
        ):
            due["watchdogs"] = []
        # One server for every country (owner, 7 Dec 2026): each country's day jobs run after
        # that country's own midnight (was: the deployment country only, audit L3).
        for site_country in site_countries():
            yesterday = site_today(site_country) - timedelta(days=1)
            # Day close waits after midnight so a phone can upload the evening first (owner,
            # 11 Dec 2026): until then the day that just ended stays open.
            delay = (day_close_delays or {}).get(site_country, DEFAULT_DAY_CLOSE_DELAY_MINUTES)
            closable = last_closable_day(site_now(site_country), delay)
            for name, last_day in (
                (f"day_close_{site_country}", closable),
                (f"pending_visits_{site_country}", yesterday),
            ):
                dates = cls.catch_up_dates(runs.get(name), last_day)
                if dates:
                    due[name] = dates
        for name in DAILY_JOBS:
            if cls._daily_due(runs.get(name), country):
                due[name] = []
        for name in ONE_OFF_JOBS:
            run = runs.get(name)
            if run is None or (
                run.last_success_at is None
                and (
                    run.last_failure_at is None
                    or _now() - run.last_failure_at >= ONE_OFF_RETRY_AFTER
                )
            ):
                due[name] = []
        if not retry_failed_now:
            for name in [n for n in due if n not in ONE_OFF_JOBS]:
                if cls.retry_waiting(runs.get(name)):
                    del due[name]
        return due

    async def _run_due(
        self, only: set[str] | None, *, retry_failed_now: bool = False
    ) -> dict[str, Any]:
        country = get_settings().DEPLOYMENT_COUNTRY
        due = self.due_jobs(
            await self.load_runs(),
            country,
            await self.load_day_close_delays(),
            retry_failed_now=retry_failed_now,
        )
        runners: dict[str, Callable[[], Coroutine[Any, Any, Any]]] = {
            "profile_changes": self.run_profile_changes,
            "watchdogs": self.run_watchdogs,
            "roster_materialise": self.run_roster_materialise,
            "document_expiry": self.run_document_expiry,
            "retention_purge": self.run_retention_purge,
            "yearly_archive": self.run_yearly_archive,
            "recalc_paid_days_off_dec89": self.run_recalc_paid_days_off,
            "shift_end_dates_dec90": self.run_shift_end_dates,
        }
        day_runners: dict[str, tuple[str, Callable[[str, date], Coroutine[Any, Any, Any]]]] = {}
        for site_country in site_countries():
            day_runners[f"day_close_{site_country}"] = (site_country, self.run_day_close)
            day_runners[f"pending_visits_{site_country}"] = (site_country, self.run_pending_visits)
        # Profile changes first: everything after reads the profile in force today (DEC-68).
        order = [
            "profile_changes",
            "watchdogs",
            *job_names_by_country(),
            *DAILY_JOBS,
            *ONE_OFF_JOBS,
        ]
        done: dict[str, Any] = {}
        for name in order:
            if name not in due or (only is not None and name not in only):
                continue
            if name in day_runners:
                days: list[str] = []
                job_country, runner = day_runners[name]
                for day in due[name]:
                    started = _now()
                    result = await runner(job_country, day)
                    await self._record(name, started_at=started, result=result, covered_date=day)
                    if result is None:
                        break  # retried from this day on the next pass
                    days.append(day.isoformat())
                done[name] = {"days": days}
            else:
                started = _now()
                result = await runners[name]()
                await self._record(name, started_at=started, result=result)
                done[name] = "ok" if result is not None else "failed"
        return done

    async def run_due_jobs(
        self, only: set[str] | None = None, *, retry_failed_now: bool = False
    ) -> dict[str, Any] | None:
        """Run every due job once while holding the scheduler lock.

        Returns None, and runs nothing, when another runner holds the lock.
        ``retry_failed_now``: also the jobs waiting to retry after a failure (``due_jobs``).
        """
        async with engine.connect() as conn:
            got = await conn.scalar(
                text("SELECT pg_try_advisory_lock(:key)"), {"key": SCHEDULER_LOCK_KEY}
            )
            await conn.commit()
            if not got:
                logger.info("scheduler_lock_busy")
                return None
            try:
                started = _now()
                done = await self._run_due(only, retry_failed_now=retry_failed_now)
                # The end of this pass, for the deploy summary (fw.job_summary): the first pass
                # after a deploy is the one that ends after the worker started. Information
                # only: a failure to write it never stops the scheduler.
                try:
                    await self._record(
                        SCHEDULER_PASS,
                        started_at=started,
                        result={
                            "jobs_run": len(done),
                            "jobs_failed": sum(1 for v in done.values() if v == "failed"),
                        },
                    )
                except Exception:
                    logger.warning("scheduler_pass_not_recorded", exc_info=True)
                return done
            finally:
                await conn.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": SCHEDULER_LOCK_KEY}
                )
                await conn.commit()

    async def tick(self, country: str | None = None) -> None:
        """One pass of the loop (every 60 s): run what is due.

        Future-dated profile changes are applied first, once each site country (Asia/Dubai for
        AE, Asia/Riyadh for SA) starts a new day, so the day's roster materialisation, day close
        and attendance read the profile in force that day (DEC-68). ``country`` is ignored: the
        deployment country decides the day-based jobs.
        """
        await self.reload_countries()
        await self.run_due_jobs()

    @staticmethod
    async def reload_countries() -> None:
        """Pick up countries added or (de)activated in Settings › Countries (DEC-96)."""
        try:
            async with async_session_factory() as session:
                await load_countries(session)
        except Exception as exc:
            logger.warning("worker_countries_not_loaded", error=str(exc))

    async def _heartbeat(self) -> None:
        """Touch HEARTBEAT_FILE until the worker stops (never fails the worker)."""
        while not self._stop_event.is_set():
            try:
                await asyncio.to_thread(HEARTBEAT_FILE.touch)
            except OSError as exc:
                logger.warning("worker_heartbeat_failed", error=str(exc))
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=HEARTBEAT_EVERY)
            except TimeoutError:
                pass

    async def start(self) -> None:
        """Run the scheduler loop: one pass at once (the catch-up), then one every 60 s."""
        logger.info("worker_scheduler_started")
        heartbeat = asyncio.create_task(self._heartbeat())
        try:
            await self._loop()
        finally:
            self._stop_event.set()
            heartbeat.cancel()
        logger.info("worker_scheduler_stopped")

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                break
            except Exception as loop_exc:
                logger.error("worker_scheduler_loop_error", error=str(loop_exc))
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=60.0)
            except TimeoutError:
                pass

    def stop(self) -> None:
        self._stop_event.set()


async def main() -> None:
    setup_logging()
    scheduler = WorkerScheduler()
    try:
        await scheduler.start()
    except asyncio.CancelledError:
        logger.info("worker_stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
