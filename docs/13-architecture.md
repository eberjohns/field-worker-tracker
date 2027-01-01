# 13 - Architecture

## 1. Shape
**Modular monolith**: one deployable FastAPI application plus a background worker process (same codebase, `python -m fw.worker`), PostgreSQL/PostGIS, and a local file store for exports and archives. Internal modules have strict boundaries so a module can be changed, replaced or extracted later (ADR-001). External providers sit behind ports/adapters (push, storage, clock). The client-facing description is `docs/v1.1/architecture-v1.1.md`.

```mermaid
flowchart TB
  subgraph Clients
    W[Web dashboard - React]
    M[Mobile app - other team]
  end
  subgraph Backend[FWT backend - one codebase]
    API[FastAPI app]
    WK[Background worker]
    BUS[[Domain event bus]]
  end
  DB[(PostgreSQL + PostGIS)]
  FS[(Local file store)]
  W --> API
  M --> API
  API --> BUS
  API --> DB
  WK --> DB
  API -. storage port .-> FS
  WK -. storage port .-> FS
```

## 2. Stack
| Concern | Choice | Notes |
|---|---|---|
| Language/runtime | Python 3.12 | typed, `pyright` |
| Web framework | FastAPI (async) | OpenAPI is generated and is the contract |
| Validation | Pydantic v2 | all request/response schemas |
| ORM / migrations | SQLAlchemy 2.0 (async, asyncpg) + Alembic | reversible migrations |
| Spatial | PostGIS, GeoAlchemy2, Shapely | point-in-polygon in the database |
| Background jobs | Own asyncio scheduler loop in `fw/worker.py`; on-demand jobs as asyncio tasks in the API process (`fw.modules.tasks`) | no queue library and no Redis (ADR-025); Procrastinate was removed in v1.1 |
| Auth | PyJWT, Argon2id (`argon2-cffi`) | see 14 |
| Excel | openpyxl (read), XlsxWriter (write) | import/export |
| Encryption | `cryptography` (AES-GCM) | yearly archive files |
| Time zones | `zoneinfo` + `tzdata` | the OS may have no IANA database (Windows, slim images) |
| Logging | structlog (JSON) | request ids, no secrets |
| Packaging | `uv`, `ruff`, `pyright`, `import-linter` | |
| Web | React, TypeScript, Vite, TanStack Router/Query/Table, Tailwind + shadcn/ui, react-hook-form + zod, Recharts | see 10 |
| Maps (web) | Google Maps JavaScript API only (advanced markers, Geocoding on Search), loaded lazily once by `@googlemaps/js-api-loader`, behind one map interface with a pooled, reused map; Terra Draw with `terra-draw-google-maps-adapter`; Turf (modular); our own usage counter (`/map-usage`) | ADR-033 |
| API client | `openapi-typescript` | generated from the OpenAPI file |
| Container | Docker; docker-compose for local; Render for the pilot (`render.yaml`, runbook 09) | |
| Pin versions | latest stable at project start, pinned in lock files | every dependency verified for recency and maintenance; see `17-dependencies.md` |

## 3. Repository layout
```
backend/
  pyproject.toml            deps, ruff, pyright, import-linter contracts
  alembic.ini  migrations/
  src/fw/
    main.py                 app factory, router registration
    core/                   config, db session, security, errors, clock, logging, events bus, audit hook
    modules/
      identity/  settings/  audit/  org/  jobs/  scheduling/  events/
      sync/  attendance/  payroll/  notifications/  imports/  reports/
        __init__.py         PUBLIC interface only
        api.py schemas.py service.py repository.py models.py ports.py
    rules/                  PURE logic (no db/http)
      scheduling/  attendance/  payroll/  country/ (ae.py, sa.py, base.py)
    adapters/               push/ (NullPushProvider only)  storage/ (LocalStorageAdapter only)
    worker.py               scheduler loop for the timed jobs (section 7)
  tools/                    export_openapi.py, simulator/, legacy_converter/
web/                        React app
docs/  .agents/  infra/
```

## 4. Module responsibilities and layering
| Module | Owns |
|---|---|
| core | config, DB session, security helpers, error types, clock, domain-event bus |
| identity | users, passwords, devices and binding, auth, permission + scope helpers |
| settings | effective-dated settings, time rules, public holidays, consent-policy versions |
| audit | audit log writing and querying |
| org | employees, reporting lines, groups, zones, accommodations, documents |
| lookups | managed lists: staff types and grade codes (DEC-60) |
| jobs | worksites, boundaries, job items, occurrences |
| scheduling | scheduled work, leave, reassignment, gaps, recommendations |
| events | event ingestion, enrichment (PostGIS verdicts) |
| sync | change log, snapshot builder, delta/ack, device sync status |
| attendance | visits, gaps, daily calculation, versions, comments, approvals, alerts |
| payroll | salary revisions, runs, snapshots, job-cost allocation |
| budget | job budget and man-hours, planned vs actual (reads jobs, payroll, attendance, scheduling, settings; no tables) |
| notifications | dashboard alerts (document expiry, cover needed, tracking interrupted, device mismatch, month-end); no push or email (DEC-62, DEC-64) |
| imports | workbook registry, parser, validators, preview/commit |
| reports | report registry and exports |

**Layer contract** (a module may import only modules in lower layers, via their public `__init__`), enforced by `import-linter`:
```
1  reports | imports | archive
2  budget
3  payroll
4  attendance
5  sync | notifications
6  scheduling | events
7  jobs
8  org
9  lookups
10 settings | identity | audit
11 core
```
`rules/` and `adapters/` follow their own contracts: `rules` imports nothing from `modules` or `adapters`; modules use adapters only through ports.

**Domain events instead of upward calls.** Lower modules never call higher ones. When something changes they publish a domain event on the `core` bus (for example `ScheduledWorkChanged`, `EmployeeProfileChanged`, `WorksiteBoundaryChanged`, `EventsAccepted`). Handlers are registered at startup by higher modules and run **synchronously in the same transaction**: `sync` handlers write `sync_changes` rows (day plans through `fw.modules.sync.day_plans`, DEC-69, DEC-70); the `attendance` handler for `EventsIngested` enriches the events and recalculates the affected days. Nothing is queued. This keeps dependencies acyclic and makes behaviours easy to add or swap.

## 5. Ports and adapters
| Port (in `ports.py` / `core`) | Adapters |
|---|---|
| `PushProvider.send_silent(token, data)` | `NullPushProvider` only: push is not used in v1 (DEC-64); the port stays for later |
| `FileStoragePort` (`adapters/storage`) | `LocalStorageAdapter` only (`LOCAL_STORAGE_PATH`). An S3-compatible adapter is future work; `FILE_STORAGE_BACKEND` is not read yet |
| `Clock.now()` | `SystemClock`, `FrozenClock` |
| Map provider (dashboard) | web build configuration only: `VITE_GOOGLE_MAPS_API_KEY`, `VITE_GOOGLE_MAPS_MAP_ID` (read at build time; a change needs a rebuild); the backend has no map keys and never calls Google (ADR-033, runbook 08) |
| Geocoding (dashboard) | Google Geocoding through the Maps JavaScript API with the same key; web-side wrapper in `features/map/`; no backend dependency |

There is no email adapter (no email notifications, DEC-62). Changing provider = add an adapter, then select it in `get_file_storage()` (or the push factory).

## 6. Countries (DEC-73; one deployment per country, ADR-009)
The countries are rows of the `countries` table (DEC-96, v1.108.0): code, name, time zone, currency code and symbol, weekly off, map area, active. `rules/countries.py` keeps the copy each process uses, refreshed by `settings/countries.load_countries` (API at startup and after each change, worker every pass). The clock, payroll currency, boundary checks, import columns, request validation (`fw.core.countries.CountryCode`) and the web (`GET /countries` after sign-in; `countries.generated.ts` is the seed) all read it; `employees`, `worksites` and `public_holidays` have foreign keys to it. Doc 16 §5 has how to add a country. The old `rules/country/` rule packs were never used by any engine and were deleted on 7 Dec 2026. Attendance, holidays, time rules and pay follow the employee's country. **One server serves every country** (DEC-74, replacing ADR-009's stack per country): day close and pending visits run per country at its own midnight; `DEPLOYMENT_COUNTRY` is only the server's home country (doc 16 §5.4). Country-scoped settings, holidays, salary revisions and work-period rules are stored with their country (ADR-007). The code keeps every table country-keyed so the system can later be split into one deployment per country if a legal or hosting requirement appears.

## 7. Background jobs
**Timed jobs: the scheduler** (`fw.worker.WorkerScheduler`). It runs in the worker container (`python -m fw.worker`) or, with `RUN_SCHEDULER_IN_API=true` (Render, runbook 09 §8), inside the API process. One loop wakes every 60 s and runs what is due, holding a PostgreSQL advisory lock so only one runner works at a time anywhere. Each job's last run is stored in `scheduled_job_runs`; what is due comes from that table, so the first pass after a gap catches up: day close and pending visits for every missed site day (oldest first, at most 31), the other daily jobs once. Each job runs in its own session; a failure is rolled back, logged and raised as a `JOB_FAILURE` alert for Admins, one open alert per job (a repeat failure updates it; it resolves itself on the next success), and the job is retried after 15 minutes (`JOB_RETRY_AFTER`), the day-based jobs from the failed day. Day close calculates each worker-day in its own savepoint: one that fails is skipped and listed in a `DAY_CLOSE_INCOMPLETE` alert, and the day still closes (audit REL-3). The backup container records each backup as the row `backup` (`infra/backup/backup.sh`). The Admin dashboard's *System needs attention* banner is computed by the API from this table on every load (`fw.job_health`): a stopped job runner, failed or late jobs and backups (audit REL-2). Settings → System shows the state and has "Run due jobs now" (`POST /scheduled-jobs/run-due`). Each pass also records its end as the row `scheduler_pass` (not a job, and not listed in Settings → System); the deploy summary uses it to wait for the worker's first pass after a deploy, then prints each job's status and the one-off jobs' counts (`deploy.sh status`, `fw.job_summary`, runbook 11 §3).

| Job | Trigger | Purpose |
|---|---|---|
| `profile_changes` | first, once per site date (Asia/Dubai for AE, Asia/Riyadh for SA) | apply future-dated grade, staff type and driver changes whose date has come (DEC-68). Attendance recalculation and roster materialisation also apply due changes for their employees first, so the order holds without a worker |
| `watchdogs` | every 15 min | `NO_ACTIVITY` and `STALE_DEVICE` alerts |
| `day_close_<country>` | once per site date, for yesterday, `day_close_delay_minutes` (default 120) after the country's midnight | attendance for everyone planned, including ABSENT days with no events |
| `pending_visits_<country>` | once per site date, for yesterday, at the country's midnight | open pending visits and reminders (a visit uploaded later closes them) |
| `roster_materialise` | once per site date | Base Planner templates into scheduled work, `roster_materialise_weeks` ahead (default 4) |
| `document_expiry` | once per site date | document expiry alerts |
| `retention_purge` | once per site date | retention settings (ADR-022) |
| `yearly_archive` | once per site date (acts at the year boundary) | encrypted yearly archive |
| `recalc_paid_days_off_dec89` | **once**, on the first pass after the deploy that brings it; a failure is tried again after 6 h | recalculates the holidays and weekly offs calculated before DEC-89 made them paid days off, in months whose payroll is not approved (`modules/attendance/paid_days_off_recalc.py`). Counts in the job's `last_result` and an audit entry `PAID_DAYS_OFF_RECALCULATED` |

**Work done inside the request** (no queue): event enrichment and attendance recalculation on event upload (`EventsIngested` handler), recalculation when a day's inputs change, sync change rows, imports, report exports.

**On Render** there is no worker service: `render.yaml` sets `RUN_SCHEDULER_IN_API=true`. While the free instance sleeps nothing runs; the jobs catch up when it wakes.

**Not implemented** (listed in v1.0): a nightly occurrence-horizon job (occurrences are generated on demand per job item), a nightly sync-window extension, advancing the sync cursor floor (`retention_purge` deletes change rows older than 60 days, but `sync_cursor_floor` is never raised; audit) and a sync-lag watchdog.

**On-demand jobs in the API process (Batch 9 step 4).** Jobs a user starts and waits for (first: `payroll_draft`) run as an asyncio task in the API process that received the request, not in the worker: the hosting may run no worker, and these jobs take seconds. The `tasks` module (`background_jobs` table) stores the status, progress and a heartbeat every 10 s; the page polls `GET /background-jobs/{id}`.
- The job's work runs in one session and commits only when it finishes, so a failure leaves nothing behind (as the in-request call did).
- Progress is reported through `fw.core.progress.report_progress`, which does nothing outside a job; long loops call `yield_to_loop()`, and the Excel files are written in a thread, so the API keeps answering other requests.
- One active job per key (country and month for payroll), enforced by a partial unique index.
- A deploy or crash stops the heartbeat: the job is stored as INTERRUPTED within 2 minutes and can be started again. Shutdown cancels running jobs and stores INTERRUPTED at once.
- `fw.modules.tasks` sits just above `fw.core` in the layers contract, so any module can start a job.

## 8. Configuration (env, via pydantic-settings)
`APP_ENV`, `DEPLOYMENT_COUNTRY` (AE or SA), `DATABASE_URL`, `DATABASE_MIGRATOR_URL`, `JWT_SECRET`, `ARCHIVE_ENCRYPTION_KEY`, `ACCESS_TOKEN_MINUTES` (web only: a phone's access token lasts 15 minutes, `MOBILE_ACCESS_TOKEN_SECONDS`, mobile contract 1.5.2), `REFRESH_TOKEN_DAYS`, `SESSION_MAX_DAYS_WEB` (30) and `SESSION_MAX_DAYS_MOBILE` (90) (DEC-83), `UPLOAD_MAX_MB` (10), `DB_STATEMENT_TIMEOUT_SECONDS` (30; 0 turns it off), `CORS_ORIGINS`, `FILE_STORAGE_BACKEND` (not read yet), `LOCAL_STORAGE_PATH`, `ARCHIVE_STORAGE_PATH`, `LOG_LEVEL`, `RUN_SCHEDULER_IN_API` (default false; true on Render) (the web build reads `VITE_GOOGLE_MAPS_API_KEY` and `VITE_GOOGLE_MAPS_MAP_ID`, ADR-033). Secrets come from the environment/secret manager, never the repository. Settings that business users change (alarm time, grace...) live in the database (`company_settings`), not env.

## 9. Deployment topology
- **One server for every country** (DEC-74, DEC-84; replaces ADR-009's one stack per country): the client's Contabo server runs everything in rootless Docker (runbook 11), with daily encrypted backups on the same server (doc 14 §5). The server's country and the Saudi transfer basis are open (audit PRIV-11).
- **Environments**: local (`docker-compose.yml`: postgis, api, worker, web), the Render pilot (demo data only), and **the client's server**, `https://fieldtracker.italianplanters.com` (runbook 11, DEC-84). That server runs `docker-compose.vps.yml` under rootless Docker (user `fielddev`): PostGIS, a migrator that runs before the API, the API (2 uvicorn workers), a worker container for the timed jobs, the web container (nginx, same-origin `/api`) on `127.0.0.1:18100`, and daily encrypted backups. The host's own nginx terminates TLS (Certbot) in front of it (`infra/host-nginx/`). It runs as staging (`APP_ENV=staging`) until production gets a second hostname. GitHub Actions deploys every merge to main there (`infra/deploy/`, DEC-82). Production promotion of tagged releases waits for that second hostname; its layout (`docker-compose.prod.yml` behind the Caddy edge proxy `infra/edge`, production and staging stacks) is kept in runbook 12.
- **Render pilot** (`render.yaml`, runbook 09): static site `field-worker-tracker-1` (`web/dist`, `/api/*` rewritten to the backend, then the SPA fallback; Google key read at build time) and Docker web service `field-worker-tracker-2` (free plan; `alembic upgrade head` then uvicorn; health check `/health/liveness`) on Render PostgreSQL. No worker service; the local file store is on the instance's temporary disk.
- **Database roles**: `fw_migrator` (DDL), `fw_app` (SELECT, INSERT, UPDATE, DELETE), `fw_readonly` (inspection). `mobile_event_logs` is append-only through a trigger (`trg_mobile_event_logs_append_only`); `audit_logs` is append-only through a trigger too (`trg_audit_logs_append_only`, migration 0040). Every app connection has a 30 s statement timeout (`DB_STATEMENT_TIMEOUT_SECONDS`).

## 10. Observability
JSON logs with request id and user id (no tokens, no coordinates trails); health endpoints `/health` and `/health/liveness` (process), `/health/ready` and `/health/readiness` (database); `Server-Timing` per response when timing is enabled (`tools/perf`); job start/finish/failure logs and a `JOB_FAILURE` alert. There is no metrics endpoint yet. Error tracking tool must be self-hostable or in-region if location/PII could appear in payloads (scrub fields).

## 11. Performance posture
Targets in `14-nonfunctional.md`. Hot paths: event batch ingest (single insert statement), week view (one query per level, indexed on `work_date`/`worksite_id`), sync changes (index on `(employee_id, id)`), attendance recompute (per employee/day, small).

## 12. Live positions and streaming
- On enrichment each event upserts `employee_last_position` **only if it is newer than the stored position** and issues `NOTIFY live_positions, '<employee_id>'` in the same transaction.
- An API instance holds one `LISTEN` connection and fans updates out to connected Server-Sent Events clients, filtered by each user's reporting scope. With several API instances each one listens independently, so no Redis is needed.
- `EventSource` cannot send an `Authorization` header, so the client first calls `POST /live/stream-ticket` (one-time, 30 s) and opens `/live/stream?ticket=`.
- The stream sends `position` and `state` messages and a heartbeat every 20 s. The client reconnects with backoff and falls back to polling `GET /live/positions` every 30 s.
- ACTIVE/OFFLINE is computed at read time (see 07), so stale workers turn OFFLINE even when no event arrives; the server also pushes a `state` message when a worker crosses `live_active_window_minutes`.
- A `LivePositionPublisher` port wraps `NOTIFY` so another transport (for example Redis pub/sub) can replace it without touching the event pipeline.

