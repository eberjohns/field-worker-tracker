# 13 - Architecture

## 1. Shape
**Modular monolith**: one deployable FastAPI application plus a background worker (same codebase), PostgreSQL/PostGIS, object storage. Internal modules have strict boundaries so a module can be changed, replaced or extracted later (ADR-001). External providers sit behind ports/adapters (ports: push, email, storage, clock, map-tile config).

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
  FS[(Object storage)]
  W --> API
  M --> API
  API --> BUS --> WK
  API --> DB
  WK --> DB
  WK -. ports .-> FS
```

## 2. Stack
| Concern | Choice | Notes |
|---|---|---|
| Language/runtime | Python 3.12 | typed, `pyright` |
| Web framework | FastAPI (async) | OpenAPI is generated and is the contract |
| Validation | Pydantic v2 | all request/response schemas |
| ORM / migrations | SQLAlchemy 2.0 (async, asyncpg) + Alembic | reversible migrations |
| Spatial | PostGIS, GeoAlchemy2, Shapely | point-in-polygon in the database |
| Background jobs | Procrastinate (PostgreSQL-backed queue) | no Redis to run; swappable behind a `JobQueue` port |
| Auth | PyJWT, Argon2id (`argon2-cffi`) | see 14 |
| Excel | openpyxl (read), XlsxWriter (write) | import/export |
| Logging | structlog (JSON) | request ids, no secrets |
| Packaging | `uv`, `ruff`, `pyright`, `import-linter` | |
| Web | React, TypeScript, Vite, TanStack Router/Query/Table, Tailwind + shadcn/ui, react-hook-form + zod, Recharts | see 10 |
| Maps (web) | Google Maps JavaScript API only (advanced markers, Geocoding on Search), loaded lazily once by `@googlemaps/js-api-loader`, behind one map interface with a pooled, reused map; Terra Draw with `terra-draw-google-maps-adapter`; Turf (modular); our own usage counter (`/map-usage`) | ADR-033 |
| API client | `openapi-typescript` | generated from the OpenAPI file |
| Container | Docker; docker-compose for local | |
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
    adapters/               push/ (NullPushProvider only)  storage/  (implementations of ports)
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

**Domain events instead of upward calls.** Lower modules never call higher ones. When something changes they publish a domain event on the `core` bus (for example `ScheduledWorkChanged`, `EmployeeProfileChanged`, `WorksiteBoundaryChanged`, `EventsAccepted`). Handlers are registered at startup by higher modules: `sync` handlers write `sync_changes` rows **synchronously in the same transaction**; `attendance` handlers mark an employee/date dirty and enqueue a debounced recompute **after commit**. This keeps dependencies acyclic and makes behaviours easy to add or swap.

## 5. Ports and adapters
| Port (in `ports.py` / `core`) | Adapters |
|---|---|
| `PushProvider.send_silent(token, data)` | `NullPushProvider` only: push is not used in v1 (DEC-64); the port stays for later |
| `FileStorage.put/get/delete/url` | `LocalFileStorage`, `S3FileStorage` (any S3-compatible) |
| `Clock.now()` | `SystemClock`, `FrozenClock` |
| `JobQueue.enqueue(...)` | `ProcrastinateQueue` |
| Map provider (dashboard) | web build configuration only: `VITE_GOOGLE_MAPS_API_KEY`, `VITE_GOOGLE_MAPS_MAP_ID` (read at build time; a change needs a rebuild); the backend has no map keys and never calls Google (ADR-033, runbook 08) |
| Geocoding (dashboard) | configuration (`GEOCODER_URL`, key); web-side wrapper in `features/map/`; no backend dependency |
Selected by configuration (`FILE_STORAGE_BACKEND`). There is no email adapter (no email notifications, DEC-62). Changing provider = add an adapter + change config.

## 6. Country Rule Packs (one deployment per country, ADR-009)
`rules/country/base.py` defines a Protocol: `timezone`, `currency`, `weekend_days`, `public_holidays(year)`, `gratuity_policy`, and **templates** for time rules. `ae.py` ships first; `sa.py` is added as data and a pack file. The pack for a calculation is chosen by the **record's country**: the site's country for scheduling and attendance, the employee's country for payroll and currency. Engines receive the pack as a parameter; no `if country ==` branches. Country-scoped settings, holidays, salary revisions and work-period rules are stored with their country (ADR-007). The code keeps every table country-keyed so the system can later be split into one deployment per country if a legal or hosting requirement appears.

## 7. Background jobs
| Job | Trigger | Purpose |
|---|---|---|
| `enrich_events` | after batch commit | PostGIS verdicts and flags |
| `recompute_attendance` | debounced 2 min after events; end of day; on schedule/setting change | rebuild visits/gaps/calculation |
| `extend_occurrence_horizon` | nightly | generate occurrences ahead (13 months) |
| `extend_sync_window` | nightly | emit UPSERTs for schedule items entering the 30-day window |
| `sync_compaction` | nightly | compact `sync_changes`, advance the cursor floor |
| `watchdog_no_activity`, `watchdog_stale_devices`, `watchdog_sync_lag` | every 5 min | alerts |
| `document_expiry_notifications` | daily | alerts and notifications |
| `profile_changes` | first, at the start of each site country's day (Asia/Dubai for AE, Asia/Riyadh for SA), before day close and roster materialisation | apply future-dated grade, staff type and driver changes whose date has come (DEC-68). Attendance recalculation and roster materialisation also apply due changes for their employees first, so the order holds between worker ticks and without a worker |
| `detect_pending_visits` | every 15 min (acts after each site's day close) | create pending visits |
| `pending_visit_reminders` | hourly | remind while OPEN |
| `import_commit`, `report_export`, `payroll_preview` | on demand | long operations |
| `payroll_draft` | on demand (`POST /payroll/runs/jobs`) | builds the draft run and its 11 month-end reports, with progress (Batch 9 step 4) |

**On-demand jobs in the API process (Batch 9 step 4).** Jobs a user starts and waits for (first: `payroll_draft`) run as an asyncio task in the API process that received the request, not in the worker: the hosting may run no worker, and these jobs take seconds. The `tasks` module (`background_jobs` table) stores the status, progress and a heartbeat every 10 s; the page polls `GET /background-jobs/{id}`.
- The job's work runs in one session and commits only when it finishes, so a failure leaves nothing behind (as the in-request call did).
- Progress is reported through `fw.core.progress.report_progress`, which does nothing outside a job; long loops call `yield_to_loop()`, and the Excel files are written in a thread, so the API keeps answering other requests.
- One active job per key (country and month for payroll), enforced by a partial unique index.
- A deploy or crash stops the heartbeat: the job is stored as INTERRUPTED within 2 minutes and can be started again. Shutdown cancels running jobs and stores INTERRUPTED at once.
- `fw.modules.tasks` sits just above `fw.core` in the layers contract, so any module can start a job.

## 8. Configuration (env, via pydantic-settings)
`APP_ENV`, `DEPLOYMENT_COUNTRY` (AE or SA), `DATABASE_URL`, `JWT_SECRET` (or key paths), `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS`, `CORS_ORIGINS`, `FILE_STORAGE_BACKEND`, `S3_*`, `LOG_LEVEL` (the web build reads `VITE_GOOGLE_MAPS_API_KEY` and `VITE_GOOGLE_MAPS_MAP_ID`, ADR-033). Secrets come from the environment/secret manager, never the repository. Settings that business users change (alarm time, grace...) live in the database (`company_settings`), not env.

## 9. Deployment topology
- **One stack per country** (ADR-009): UAE stack first (Azure UAE North, in-country backup in UAE Central); a **separate Saudi stack in the Kingdom** when Saudi goes live, built from the same images. The two never share a database; cross-country management views show non-personal totals only.
- **Environments**: local (docker-compose: postgres/postgis, api, worker, web, mail catcher), staging, production.
- **Database roles**: `fw_migrator` (DDL), `fw_app` (DML; INSERT-only on `audit_logs`; no DELETE on `mobile_event_logs`), `fw_readonly` (for reporting/agent inspection).

## 10. Observability
JSON logs with request id and user id (no tokens, no coordinates trails); health endpoints `/health` and `/health/ready` (DB + queue); metrics: request latency, event ingest rate, queue depth, recompute duration, sync lag per device; alerts on queue backlog and failed jobs. Error tracking tool must be self-hostable or in-region if location/PII could appear in payloads (scrub fields).

## 11. Performance posture
Targets in `14-nonfunctional.md`. Hot paths: event batch ingest (single insert statement), week view (one query per level, indexed on `work_date`/`worksite_id`), sync changes (index on `(employee_id, id)`), attendance recompute (per employee/day, small).

## 12. Live positions and streaming
- On enrichment each event upserts `employee_last_position` **only if it is newer than the stored position** and issues `NOTIFY live_positions, '<employee_id>'` in the same transaction.
- An API instance holds one `LISTEN` connection and fans updates out to connected Server-Sent Events clients, filtered by each user's reporting scope. With several API instances each one listens independently, so no Redis is needed.
- `EventSource` cannot send an `Authorization` header, so the client first calls `POST /live/stream-ticket` (one-time, 30 s) and opens `/live/stream?ticket=`.
- The stream sends `position` and `state` messages and a heartbeat every 20 s. The client reconnects with backoff and falls back to polling `GET /live/positions` every 30 s.
- ACTIVE/OFFLINE is computed at read time (see 07), so stale workers turn OFFLINE even when no event arrives; the server also pushes a `state` message when a worker crosses `live_active_window_minutes`.
- A `LivePositionPublisher` port wraps `NOTIFY` so another transport (for example Redis pub/sub) can replace it without touching the event pipeline.

