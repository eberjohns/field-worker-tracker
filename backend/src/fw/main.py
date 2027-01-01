import asyncio
import gc
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware

from fw.api import api_v1_router
from fw.api.health import router as health_router
from fw.core.config import get_settings
from fw.core.errors import (
    ProblemDetailsException,
    generic_exception_handler,
    http_exception_handler,
    problem_exception_handler,
    validation_exception_handler,
)
from fw.core.logging import setup_logging
from fw.core.perf import perf_timing_active
from fw.core.security_headers import SecurityHeadersMiddleware
from fw.rules.password import PasswordPolicyViolation


async def password_policy_handler(request: Request, exc: PasswordPolicyViolation) -> JSONResponse:
    """A refused new password (too short, or the temporary one again): 400 with its code, as
    the web and the phone app expect (sync contract: ``PASSWORD_TOO_SHORT``,
    ``CANNOT_REUSE_DEFAULT_PASSWORD``). It surfaced as a 500 before 2 Dec 2026."""
    return await problem_exception_handler(
        request,
        ProblemDetailsException(
            status_code=400, title="Password not accepted", detail=exc.message, code=exc.code
        ),
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    setup_logging(log_level=settings.LOG_LEVEL)
    # The countries from Settings › Countries (DEC-96); the code's seed list until then.
    from fw.core.db import async_session_factory
    from fw.modules.attendance import register_attendance_listeners
    from fw.modules.events.live_publisher import live_position_broadcaster
    from fw.modules.jobs import register_jobs_listeners
    from fw.modules.notifications import register_notification_handlers
    from fw.modules.reports import register_reports_listeners
    from fw.modules.settings import load_countries
    from fw.modules.sync import register_sync_listeners

    try:
        async with async_session_factory() as session:
            await load_countries(session)
    except Exception as exc:  # a database not migrated yet keeps the seed list
        structlog.get_logger("fw.countries").warning("countries_not_loaded", error=str(exc))

    register_sync_listeners()
    register_attendance_listeners()
    register_jobs_listeners()
    register_notification_handlers()
    register_reports_listeners()
    await live_position_broadcaster.start_listener()
    scheduler_task: asyncio.Task[None] | None = None
    scheduler = None
    if settings.RUN_SCHEDULER_IN_API:
        # The timed jobs on hosting without a worker container: the first pass catches
        # up on what was missed while the instance slept (runbook 09).
        from fw.worker import WorkerScheduler

        scheduler = WorkerScheduler()
        scheduler_task = asyncio.create_task(scheduler.start())
    # Everything loaded so far (modules, models, routes: about 265,000 objects) lives as long as
    # the process. Freezing it keeps the garbage collector from scanning it on every full
    # collection; during a payroll draft that cut the longest pause from 425 to 270 ms
    # (Batch 9 step 4).
    gc.collect()
    gc.freeze()
    try:
        yield
    finally:
        from fw.modules.tasks import shutdown_background_jobs

        if scheduler is not None and scheduler_task is not None:
            scheduler.stop()
            try:
                await asyncio.wait_for(scheduler_task, timeout=10)
            except (TimeoutError, asyncio.CancelledError):
                scheduler_task.cancel()
        await shutdown_background_jobs()
        await live_position_broadcaster.stop_listener()


GZIP_MINIMUM_SIZE = 1024
GZIP_EXCLUDED_CONTENT_TYPES = (
    *DEFAULT_EXCLUDED_CONTENT_TYPES,  # includes text/event-stream
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)


def create_app() -> FastAPI:
    settings = get_settings()
    from fw.modules.attendance import register_attendance_listeners
    from fw.modules.jobs import register_jobs_listeners
    from fw.modules.notifications import register_notification_handlers
    from fw.modules.reports import register_reports_listeners
    from fw.modules.sync import register_sync_listeners

    register_sync_listeners()
    register_attendance_listeners()
    register_jobs_listeners()
    register_notification_handlers()
    register_reports_listeners()

    app = FastAPI(
        title="Field Worker Tracker API",
        version="0.1.0",
        description="Backend API for Field Worker Tracker (FWT)",
        lifespan=lifespan,
    )

    timing = perf_timing_active(settings)
    if settings.PERF_TIMING_ENABLED and not timing:
        structlog.get_logger("fw.perf").warning("perf_timing_ignored", app_env=settings.APP_ENV)

    # CORS configuration
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_origin_regex=(
            r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$" if settings.APP_ENV == "local" else None
        ),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Server-Timing"] if timing else [],
    )

    # Compress responses of 1 KB or more for clients that accept gzip (Batch 9 step 2).
    # The live SSE stream (text/event-stream) and already-compressed files are left alone.
    app.add_middleware(
        GZipMiddleware,
        minimum_size=GZIP_MINIMUM_SIZE,
        compresslevel=6,
        exclude_content_types=GZIP_EXCLUDED_CONTENT_TYPES,
    )

    # Security headers on every response (audit 2026-12-01 M7). On the VPS the edge proxy
    # replaces them with its own; on Render they are the only ones the API responses get.
    app.add_middleware(SecurityHeadersMiddleware)

    # Exception handlers (RFC 7807 problem details)
    app.add_exception_handler(ProblemDetailsException, problem_exception_handler)  # type: ignore
    app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore
    app.add_exception_handler(PasswordPolicyViolation, password_policy_handler)  # type: ignore
    app.add_exception_handler(Exception, generic_exception_handler)

    # Register routers
    app.include_router(health_router)
    app.include_router(api_v1_router)

    if timing:
        # Added last, so it is the outermost middleware and times everything.
        from fw.core.db import engine
        from fw.core.perf import install_perf_timing

        install_perf_timing(app, engine, slow_ms=settings.PERF_SLOW_QUERY_MS)

    return app


app = create_app()
