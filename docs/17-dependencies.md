# 17 - Dependency Register

Policy: `.agents/rules/dependencies.md`. Every library or service in the stack is listed here with when it was verified and its status. **Do not add a dependency that is not active.** Verified means: release recency, maintenance activity, licence, and compatibility with our other pinned versions were checked on the date shown.

Status: **VERIFIED** (checked), **GATE** (checked, but a compatibility test is required before pinning), **TO VERIFY** (not yet checked - must be verified in M0 before it is pinned), **REJECTED**.

| Area | Dependency | Status | Verified | Notes |
|---|---|---|---|---|
| Map provider | Google Maps JavaScript API + Geocoding API (service) | VERIFIED (service) | 2026-11-25 | ADR-033; the only provider; advanced markers need a Map ID; Drawing Library unavailable since May 2026 (not used); billed per map load and per geocode above the free usage; billing must be enabled; keys by env only; quotas per runbook 08 |
| Google Maps loader | @googlemaps/js-api-loader 2.1.3 | VERIFIED | 2026-11-25 | owner-approved 25 Nov; npm 2.1.3 (22 Sep 2026), Apache-2.0, Google-maintained; functional API (`setOptions`, `importLibrary`) |
| Map drawing | terra-draw ^1.39 + terra-draw-google-maps-adapter 1.7.0 | VERIFIED | 2026-11-25 | owner-approved 25 Nov; adapter npm 1.7.0 (6 Oct 2026), MIT, same repo as terra-draw; drawing and editing verified in Chrome on demo data |
| Google Maps types | @types/google.maps 3.67.0 (dev) | VERIFIED | 2026-11-25 | owner-approved 25 Nov; npm 3.67.0 (19 Nov 2026), MIT (DefinitelyTyped) |
| Map renderer (removed) | maplibre-gl 6.x | REJECTED | 2026-11-25 | removed by ADR-033 (Google Maps only) |
| Map wrapper (removed) | react-map-gl | REJECTED | 2026-11-25 | removed by ADR-033 |
| Map drawing adapter (removed) | terra-draw-maplibre-gl-adapter | REJECTED | 2026-11-25 | removed by ADR-033 |
| Geometry (web) | @turf/* 7.3.x (modular) | VERIFIED | 2026-10-28 | MIT; released through 2026; import only needed modules |
| Basemap tiles (removed) | MapTiler Cloud, OpenStreetMap tiles | REJECTED | 2026-11-25 | removed by ADR-033 |
| Place search (removed) | MapTiler Geocoding API, Nominatim | REJECTED | 2026-11-25 | removed by ADR-033 (Google Geocoding on Search) |
| Job queue (removed) | procrastinate 3.x | REJECTED | 2026-11-30 | never used; removed in v1.1 with its transitive packages (asgiref, attrs, croniter, psycopg, psycopg-pool, python-dateutil). Timed jobs run in `fw/worker.py`, on-demand jobs in `fw.modules.tasks` (ADR-025) |
| Time zones | tzdata 2026.6 | VERIFIED | 2026-11-30 | Apache-2.0, maintained by the Python core team (python/tzdata), released with each IANA update; was only a transitive dependency of procrastinate, now pinned directly because `zoneinfo` has no time zones on Windows or slim images |
| Map renderer | Leaflet | **REJECTED** | - | not actively updated; do not reintroduce |
| Backend | FastAPI, Pydantic v2, Starlette, uvicorn | VERIFIED | 2026-11-02 | FastAPI 0.162.x / Pydantic 2.14.x / Starlette 1.10.x / Uvicorn 0.54.x; MIT/BSD; pinned in uv.lock |
| Backend | SQLAlchemy 2.x, asyncpg, Alembic | VERIFIED | 2026-11-02 | SQLAlchemy 2.1.x / asyncpg 0.32.x / Alembic 1.20.x; MIT/Apache 2.0; asyncpg connection pool; pinned in uv.lock |
| Backend | GeoAlchemy2, Shapely | VERIFIED | 2026-11-02 | GeoAlchemy2 0.20.x / Shapely 2.2.x; PostGIS geometry integration; BSD/MIT; pinned in uv.lock |
| Backend | PyJWT, argon2-cffi, structlog | VERIFIED | 2026-11-02 | PyJWT 2.15.x / argon2-cffi 25.1.x / structlog 26.1.x; secure hashing & JSON logging; pinned in uv.lock |
| Backend | openpyxl, XlsxWriter | VERIFIED | 2026-11-02 | openpyxl 3.1.5 (MIT, read-only import workbook parsing); XlsxWriter 3.3.1 (BSD, active, report export streaming) |
| Backend | cryptography | VERIFIED | 2026-11-16 | cryptography 50.0.x (Apache-2.0 / BSD, active PyCA); AES-256-GCM / Fernet archive encryption |
| Measuring (dev only) | playwright (Python) 1.65.2 | VERIFIED | 2026-11-24 | Released 14 Nov 2026 (monthly releases; repo active, last push 23 Nov); Apache-2.0; Python >=3.10. In the separate uv group `perf`, so CI and the app never install it; drives Chromium for `tools/perf/measure_pages.py` (Batch 9). Browser downloaded once with `playwright install chromium` |
| Backend tooling | uv, ruff, pyright, import-linter | VERIFIED | 2026-11-02 | uv 0.13.x / ruff 0.17.x / pyright 1.1.414 / import-linter 2.15; fast packaging & modular layer enforcement |
| CI security scans | pip-audit 2.10.1, gitleaks 8.30.1 | VERIFIED | 2026-12-10 | CI job "Security scans" only, never shipped (audit 2026-12-01 M7). pip-audit: PyPA, Apache-2.0, released 10 Jun 2026 (repo pushed 1 Dec 2026), run with `uvx` at an exact version. gitleaks: MIT, released 21 Mar 2026 (repo pushed 9 Dec 2026), the official image pinned by digest. `pnpm audit` comes with pnpm. Checked against this repo: no Python vulnerabilities, no secrets beyond the eight harmless findings in `.gitleaksignore` |
| Frontend | React 18, Vite 6, TypeScript 5 | VERIFIED | 2026-12-10 | React 18.3.1 pinned for map & UI ecosystem stability; **Vite 6.4.6** (9 Nov 2026, MIT; ADR-035: Vite 5.4.21 had 9 dev-server advisories and no release since 20 Oct 2025) with esbuild 0.25.12; TypeScript 5.9.x; pinned in pnpm-lock.yaml. Vite 8 is the current major: revisit when 6.x stops getting fixes |
| Vite React plugin | @vitejs/plugin-react 5.2.0 (dev) | VERIFIED | 2026-12-10 | ADR-035; npm 5.2.0 (12 Mar 2026), MIT; supports Vite 4–8; needs Node ^20.19 or >=22.12 (Node 22 in CI, Docker and Render via `.node-version`); 6.x needs Vite 8; the 4.x line's last release was 18 Jul 2025 |
| Frontend | TanStack Router/Query/Table | VERIFIED | 2026-11-02 | Router 1.170.x / Query 5.105.x / Table 8.21.x; active, MIT; typed client-side routing & caching |
| Frontend | Tailwind CSS, shadcn/ui | VERIFIED | 2026-11-02 | Tailwind 3.4.x (active, MIT); shadcn/ui accessible headless primitives pattern |
| Frontend | react-hook-form, zod, Recharts | VERIFIED | 2026-11-02 | react-hook-form 7.54.x / zod 3.24.x / recharts 2.15.x; active form validation & charting; MIT |
| Frontend | date-fns & @date-fns/tz | VERIFIED | 2026-11-02 | date-fns v4 with official @date-fns/tz package for IANA time zones (Asia/Dubai, Asia/Riyadh), superseding legacy date-fns-tz |
| Web end-to-end tests | @playwright/test 1.66.1 (dev) | VERIFIED | 2026-12-22 | Plan item 0.4 (owner, 22 Dec 2026); npm 1.66.1 (17 Dec 2026), Apache-2.0, Microsoft, releases about monthly; Chromium only, installed in CI by `playwright install --with-deps chromium`; tests in `web/e2e/` |
| Frontend | openapi-typescript | VERIFIED | 2026-11-02 | openapi-typescript 7.13.x; generates static TS definitions from FastAPI OpenAPI JSON contract |
| Database | PostgreSQL 16+, PostGIS 3.x | VERIFIED | 2026-11-02 | postgis/postgis:16-3.4 image; verified on Azure Database for PostgreSQL Flexible Server in UAE North |

## Process
- M0 includes a **dependency verification pass**: the agent checks every TO VERIFY row (latest release date, activity, licence, compatibility), proposes exact pins, and updates this table. Anything inactive for about 12 months is proposed for replacement with an ADR.
- Re-check this register at the start of each milestone and when any library is upgraded by a major version.
- Lock files are committed; automated update PRs (Dependabot/Renovate) run monthly.
