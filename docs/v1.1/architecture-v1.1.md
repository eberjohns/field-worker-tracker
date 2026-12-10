# Field Worker Tracker: Architecture

| | |
|---|---|
| **Version** | 1.1 |
| **Date** | 30 November 2026 |
| **Replaces** | Architecture v1.0 |
| **Software release described** | 1.39 |

## Changes since v1.0

| Area | v1.0 | v1.1 (as built) |
|---|---|---|
| Background jobs | A PostgreSQL-backed job queue (Procrastinate) behind a queue interface | A scheduler loop in the worker process (`fw.worker`) runs the timed jobs. Jobs a user starts (the payroll draft) run in the API process with saved progress. There is no queue library, and Procrastinate has been removed. |
| Maps | Open map stack (MapLibre, MapTiler tiles, Nominatim search) | Google Maps only: the Maps JavaScript API and Geocoding on the web, and the Maps SDK on Android (ADR-033). |
| File storage | Object storage (S3-compatible) behind a storage interface | A local file store (a folder on the server) for report exports and encrypted archives. There is no S3 adapter yet. |
| Notifications | Push and email | Dashboard alerts only. There are no push notifications in v1 and no email (DEC-62, DEC-64). |
| Transport | Transport runs and vehicles | Removed from scope (DEC-44). Drivers are measured camp to camp (DEC-49). |
| Hosting | Azure UAE (planned) | Running on Render (static web site and one API service, free plan) for the pilot. One stack per country remains the production design (ADR-009). |
| Phone sync | Snapshot plus change log | Unchanged in shape. Every day plan is now resolved once, the same way for the snapshot and the change log, with attendance's time-rule resolution (DEC-69, DEC-70; contract revision 1.3.0). |
| Performance | — | Response compression, a client-side page cache, code splitting, and reports computed in SQL (Batch 9). |

## 1. Shape

One application with clear internal modules (a "modular monolith", ADR-001):

- **API**: FastAPI, serving the web dashboard and the phone app under `/api/v1`.
- **Worker**: the same code base started as `python -m fw.worker`. It runs the timed jobs.
- **Database**: PostgreSQL 16 with PostGIS, which holds all data, including boundaries and positions.
- **Web dashboard**: React, built to static files.
- **Phone app**: built by a separate team against the mobile contract (`docs/mobile/sync-contract.md`).

```mermaid
flowchart TB
  W[Web dashboard<br/>static React app] -->|HTTPS /api/v1| API
  M[Worker phone app<br/>other team] -->|HTTPS /api/v1/mobile| API
  subgraph Backend[One code base]
    API[API process<br/>FastAPI + uvicorn]
    WK[Worker process<br/>scheduler loop]
  end
  API --> DB[(PostgreSQL + PostGIS)]
  WK --> DB
  API --> FS[(Local file store<br/>exports, archives)]
  WK --> FS
  DB -. NOTIFY live_positions .-> API
```

## 2. Technology

| Concern | Choice |
|---|---|
| Backend language | Python 3.12, type-checked (pyright) |
| Web framework | FastAPI (async); the OpenAPI schema it generates is the API contract |
| Data access | SQLAlchemy 2 (async, asyncpg) and Alembic migrations |
| Spatial | PostGIS, GeoAlchemy2 and Shapely; point-in-polygon checks run in the database |
| Authentication | JWT access tokens (PyJWT) and rotating refresh sessions; Argon2id password hashes |
| Spreadsheets | openpyxl to read imports; XlsxWriter to write exports |
| Encryption | `cryptography` (AES-GCM) for archive files |
| Logging | structlog, as JSON lines |
| Time zones | Python `zoneinfo` with the `tzdata` package (Asia/Dubai, Asia/Riyadh) |
| Web | React, TypeScript, Vite, TanStack Router and Query, Tailwind, and our own component layer (`web/src/ui`, ADR-031) |
| Maps (web) | Google Maps JavaScript API (advanced markers, Geocoding on Search), Terra Draw with its Google adapter for drawing boundaries, Turf for geometry (ADR-033) |
| Build and checks | uv, ruff, pyright, import-linter (backend); pnpm, tsc, node test runner (web) |

## 3. Modules and layers

Each module owns its tables and offers a public interface. A module may use only modules **below** it; an automatic check (import-linter, in CI) enforces this.

| Layer (top to bottom) | Modules | What they own |
|---|---|---|
| 1 | reports, imports, archive | 15 reports and exports; the master data import; yearly archive and retention |
| 2 | budget | Job budgets, man-hours, planned vs actual |
| 3 | payroll | Salary structures and revisions, payroll runs, job cost allocation, payroll locks |
| 4 | attendance | Visits, gaps, daily calculation (versioned), review, day close, pending visits, worksite calendar |
| 5 | sync, notifications | Phone snapshot and change log, devices, consent; dashboard alerts |
| 6 | scheduling, events | Scheduled work, templates, leave, reassignment; phone event ingestion and enrichment |
| 7 | jobs | Worksites, boundaries, job items, occurrences |
| 8 | org | Employees, reporting lines, groups, zones, accommodations, documents, profile changes |
| 9 | lookups | Managed lists (staff types, grade codes) |
| 10 | settings, identity, audit | Effective-dated settings, time rules, public holidays, consent texts; users, sessions, roles; audit log |
| 11 | core, tasks | Configuration, database sessions, errors, clock, domain-event bus; on-demand background jobs |

`rules/` holds the pure business rules: scheduling, attendance, payroll, time rules and country packs. They have no database or network access, so they can be tested alone. `adapters/` holds the storage and push adapters. *(Country packs replaced by `rules/countries.py`, DEC-73.)*

**Domain events instead of upward calls.** When a lower module changes something a higher one cares about, it publishes an event on the in-process bus, for example `ScheduledWorkChanged`, `HolidayChanged`, `EmployeeProfileChanged` or `WorksiteBoundaryChanged`. Handlers registered at start-up run **in the same database transaction**: the sync module writes the phone change log, and attendance marks days for recalculation.

## 4. Processes and background work

### 4.1 Worker process (`python -m fw.worker`)

A single loop that wakes every 60 seconds. Each job runs in its own database session. A failure is rolled back, logged, and raised as a `JOB_FAILURE` alert for Admins.

| Job | When | What it does |
|---|---|---|
| Profile changes | First, once per site date (Asia/Dubai for AE, Asia/Riyadh for SA) | Applies future-dated grade, staff-type and driver changes whose date has come (DEC-68) |
| Watchdogs | Every 15 minutes | Raises alerts for no activity and stale devices |
| Day close | Once per site date, for the previous day | Calculates attendance for everyone planned, including ABSENT days with no events |
| Pending visits | Once per site date, after day close | Opens pending visits for planned visits that did not happen |
| Roster materialisation | Once per site date | Fills Base Planner templates into scheduled work up to `roster_materialise_weeks` ahead (default 4) |
| Document expiry | Once per site date | Alerts for documents that are expiring |
| Retention purge | Once per site date | Applies the retention settings (ADR-022) |
| Yearly archive | Once per site date (acts on the yearly boundary) | Writes the year's encrypted archive |

What is due is read from `scheduled_job_runs` (last success per job), and a PostgreSQL advisory lock keeps one runner active at a time. The first pass after a gap catches up: day close and pending visits for every missed site day, at most 31; the other daily jobs once. On single-process hosting (Render) the same scheduler runs inside the API process (`RUN_SCHEDULER_IN_API=true`). Settings → System shows each job's last success and has "Run due jobs now".

### 4.2 Jobs started by a user (in the API process)

Long operations that a user starts and waits for run as an asyncio task inside the API process (module `tasks`, table `background_jobs`). The first of these is the **payroll draft** with its 11 month-end reports. The request returns at once (202), and the page polls the job's status and progress. A heartbeat every 10 seconds lets a restarted server mark an interrupted job, which can then be started again. Only one job per key (for example country and month) can be active.

### 4.3 Work done inside a request

- Phone event batches are enriched on arrival: PostGIS verdicts, position updates and live-map notifications.
- Attendance for a day is recalculated when its inputs change.
- The phone change log is written in the same transaction as the change it describes.

## 5. Phone sync and the change log

- **Snapshot** (`GET /mobile/sync/snapshot`): the worker's profile, settings, accommodation, schedule items, jobs (with boundary and geofence circle) and one **day plan** per date for today to today + 30.
- **Change log** (`sync_changes`): one row per worker per changed entity, with an increasing cursor. The phone asks `GET /mobile/sync/changes?cursor=` and acknowledges what it applied. Rows older than 60 days are deleted daily; a cursor below `sync_cursor_floor` gets a "take a new snapshot" answer, but the floor is not raised yet when rows are deleted (audit).
- **Day plans** are resolved by one function (`fw.modules.sync.day_plans`) for both the snapshot and the change log, in this order:
  1. leave;
  2. scheduled work (on a public holiday too, flagged as a holiday);
  3. a holiday without work;
  4. weekly off;
  5. free.

  Planned times use the same time-rule resolution as attendance (DEC-70).
- **What writes changes:** schedule changes (including the daily roster job), holiday add, move, rename or remove (DEC-69), leave approval, profile changes, and worksite or accommodation boundary changes.
- **No push** in v1 (DEC-64). The phone checks before its alarm and when the app opens.
- The contract is at revision **1.3.0**. A CI check fails if the generated mobile API schema differs from the committed one.

## 6. Live map

- When a phone event is enriched, the worker's last known position is updated, but only if the event is newer. The same transaction sends a PostgreSQL `NOTIFY live_positions`.
- Each API process keeps one `LISTEN` connection and forwards updates to its connected browsers over Server-Sent Events, filtered by each user's scope. No message broker is needed, even with several API processes.
- A browser stream can't send a login header, so the page first gets a one-time ticket (stored in the database, valid for 30 seconds, single use) and opens the stream with it.
- The page reconnects automatically and falls back to polling every 30 seconds.

## 7. Storage

| What | Where |
|---|---|
| All business data, positions, boundaries, audit log, phone change log | PostgreSQL + PostGIS |
| Report exports (Excel) | Local file store (`LOCAL_STORAGE_PATH`, default `./storage`) through the storage adapter |
| Yearly archives | Encrypted files (AES-GCM, key `ARCHIVE_ENCRYPTION_KEY`) in `ARCHIVE_STORAGE_PATH` |
| Employee documents | Document records with expiry dates only; no files are uploaded |

The local store is the only storage adapter; the `FILE_STORAGE_BACKEND` setting exists but is not read yet. On hosting with a temporary disk, such as Render's free plan, files in the local store are lost at each deploy or restart. Generated reports can be produced again, but archives need persistent storage before production.

## 8. Caching and performance

- **Web page cache:** the dashboard reads through a client cache (TanStack Query). A page visited in the last 30 seconds shows at once without asking the server. After that it shows the last data and refreshes it in the background. Reference lists are kept for 5 minutes. Any save marks the cache stale, so your own changes show at once.
- **Compression:** API responses of 1 KB or more are gzip-compressed for clients that accept it. The live stream and files that are already compressed are excluded.
- **Code splitting:** each page loads its own code. Maps and drawing load only on the pages that use them.
- **Reports** are computed in SQL and streamed to Excel.
- **Server timing:** with timing enabled, each response carries a `Server-Timing` header used by the performance tools (`tools/perf`).
- There is no server-side response cache. The live stream is sent with `Cache-Control: no-cache`.

## 9. Security

| Topic | How it works |
|---|---|
| Passwords | Argon2id hashes. Each person gets a default password with a forced change and an expiry; Admin can reset it. |
| Login lockout | 5 wrong passwords lock the account for 15 minutes (`403 ACCOUNT_LOCKED`, DEC-66), on web and phone. |
| Tokens | Short-lived JWT access tokens (`ACCESS_TOKEN_MINUTES`, default 60) and refresh sessions (`REFRESH_TOKEN_DAYS`, default 30) that rotate on every refresh and can be revoked. |
| Roles | Fixed roles: Admin, Engineer, Superintendent, Supervisor, Worker. Salary, payroll, budget amounts and cost reports are Admin only (DEC-47). Settings, holidays and consent texts are changed by Admin only (DEC-67). |
| Scope | Worksite-based (DEC-57): a supervisor sees their assigned worksites; superintendents and engineers see their supervisors' worksites. Applied on every list, planner, report and calendar; a record outside scope answers 404. |
| Phone | One active device per worker (device binding), location consent with versioned notices, and consent withdrawal enforced on uploads. |
| Audit | Every change to people, settings, holidays, payroll and access is written to `audit_logs`. Phone events are append-only: a database trigger refuses changes. |
| Database roles | `fw_migrator` runs migrations, `fw_app` is the application (read and write), `fw_readonly` is for inspection. |
| Transport | HTTPS on the hosting. CORS is limited to the configured web origins (`CORS_ORIGINS`). |
| Secrets | Come from the environment (`JWT_SECRET`, `ARCHIVE_ENCRYPTION_KEY`, database URLs, the Google key at web build time). They are never in the repository. |
| Errors | Problem-details JSON with stable codes. Internal details are not shown to the user. |

## 10. Country rules and deployment

- **One deployment per country** (ADR-009). `DEPLOYMENT_COUNTRY` is AE or SA. A country pack in `rules/country` provides the time zone, currency and weekend days. Settings, holidays, salary revisions and time rules are stored with their country, and all dates are site-local dates. *(Since 7 Dec 2026, DEC-73: the country list `rules/countries.py`; the packs were deleted.)*
- **Local development:** `docker compose up -d db` (PostGIS 16) from the repository root. The compose file also defines `api`, `worker` and `web` services. `docker-compose.vps.yml` is the client's server (runbook 11, DEC-84): PostGIS, migrator, API with 2 uvicorn workers, a worker container, the web container (nginx, same-origin `/api`) and daily encrypted backups, behind the host's own nginx. `docker-compose.prod.yml` is the layout for a server of our own behind the edge proxy `infra/edge` (runbook 12).
- **Render (pilot)**, described by `render.yaml` (a Blueprint for new environments; runbook 09):

| Service | Type | What |
|---|---|---|
| `field-worker-tracker-1` | Static site | `pnpm run build` of `web/`, published from `web/dist`. `/api/*` is rewritten to the backend, and every other path to `index.html`. The Google key is read at build time. |
| `field-worker-tracker-2` | Docker web service (free plan) | `backend/Dockerfile`. Runs `alembic upgrade head`, then uvicorn. Health check: `/health/liveness`. |
| Database | Render PostgreSQL | Managed |

- **No worker container on Render.** The API process runs the timed jobs of section 4.1 (`RUN_SCHEDULER_IN_API=true` in `render.yaml`). The free instance sleeps when idle, so the jobs run late and catch up when it wakes; production keeps the separate worker container.
- **Configuration** comes from the environment: `APP_ENV`, `DEPLOYMENT_COUNTRY`, `DATABASE_URL`, `DATABASE_MIGRATOR_URL`, `JWT_SECRET`, `ARCHIVE_ENCRYPTION_KEY`, `CORS_ORIGINS`, `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS`, `FILE_STORAGE_BACKEND`, `LOCAL_STORAGE_PATH`, `ARCHIVE_STORAGE_PATH`, `LOG_LEVEL` and `RUN_SCHEDULER_IN_API`. The web build reads `VITE_GOOGLE_MAPS_API_KEY` and `VITE_GOOGLE_MAPS_MAP_ID`. Business values (alarm lead time, grace minutes, default times) are effective-dated settings in the database.

## 11. Observability

- JSON logs with a request id; tokens and position trails are never logged.
- Health endpoints: `/health` and `/health/liveness` (the process is up), `/health/ready` and `/health/readiness` (the database answers).
- Job start, finish and failure are logged. A failure also raises an Admin alert.
- Google Maps usage is counted per environment and month, with soft limits shown to Admin (`/map-usage`).

## 12. Quality gates

Every change must pass the backend tests (PostgreSQL), ruff (lint and format), pyright, the module-layer check, `alembic check`, an unchanged API schema and mobile schema, the web type check and the UI-rules check, the web tests, and the web build. CI runs the same checks.
