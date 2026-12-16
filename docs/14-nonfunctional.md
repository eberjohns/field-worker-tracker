# 14 - Non-functional Requirements

## 1. Security
- **Transport**: TLS everywhere (provided by the hosting); HSTS; secure cookies.
- **Authentication**: web = employee ID (Tally ID) + password (Argon2id), new accounts on the company default password (set by Admin, stored as a hash only, DEC-74) forced to change at first login and expiring after `default_password_max_days`, access token `ACCESS_TOKEN_MINUTES` (default 60), refresh token (`REFRESH_TOKEN_DAYS`, default 30) rotating on every refresh, in an httpOnly cookie on the web. Mobile = Tally ID + password on the worker's one bound device, with device-bound refresh tokens and a 15-minute access token that names the device (contract 1.5.2). Lockout after 5 wrong passwords for 15 minutes (`403 ACCOUNT_LOCKED`, DEC-66). A rotated refresh token is refused; used again more than 60 s after its rotation (a copy, not a race between two tabs), it revokes every token of that sign-in, audited as `SESSION_TOKEN_REUSED`. A sign-in lasts at most `SESSION_MAX_DAYS_WEB` (30) days on the web and `SESSION_MAX_DAYS_MOBILE` (90) on a phone, however often it is refreshed; then the person signs in again (audit 2026-12-01 M7; both refusals are `401 TOKEN_EXPIRED`).
- **Authorization**: role + reporting scope enforced in the service/repository layer on every endpoint; denied attempts audited.
- **Input**: Pydantic validation on all inputs; parameterized SQL only (SQLAlchemy); GeoJSON validated (valid ring, size limits).
- **Uploads**: `.xlsx` workbooks only (CSV too for the salary-revision preview), parsed in memory and never served back (`fw/core/uploads.py`, audit M5). The body is refused past `UPLOAD_MAX_MB` (10) with `413 FILE_TOO_LARGE`, by `Content-Length` and while reading. The file must be a zip workbook by its content (`FILE_NOT_A_WORKBOOK`), without macros (`FILE_HAS_MACROS`) or links to other workbooks (`FILE_HAS_EXTERNAL_LINKS`), unpacking to at most 10 times the limit (`413 FILE_TOO_LARGE`), with at most 50 sheets (`FILE_TOO_MANY_SHEETS`) and 100,000 rows a sheet (`FILE_TOO_MANY_ROWS`). Readers that go through the rows once use openpyxl's read-only mode.
- **Secrets**: environment/secret manager; never in the repo; rotate on staff change.
- **Headers/CORS**: strict CORS allow-list (`CORS_ORIGINS`). Security headers (audit M7): the API sends `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, a strict CSP (`default-src 'none'`, not on `/docs`) and HSTS over HTTPS on every response (`fw/core/security_headers.py`). On the VPS the edge proxy sets the site's headers and CSP and replaces the API's (one value each; runbook 11). On Render the static site's headers are set in Render (`render.yaml`, runbook 09 §2).
- **Dependencies**: lock files with exact versions, checked before adding (`17-dependencies.md`). CI job **Security scans** (audit M7): `pip-audit` on the locked Python runtime set and `pnpm audit --prod` must be clean; advisories in web development tools are reported, not blocking; `gitleaks` scans the whole git history for secrets (findings checked as harmless are listed by fingerprint in `.gitleaksignore`).
- **Logs**: no tokens, passwords, or coordinate trails in application logs.
- **Brute force**: the login lockout (DEC-66) replaces rate limiting; `429 RATE_LIMITED` was removed in contract 1.2.0.

## 2. Privacy and consent (engineering view; legal review is separate)
- Location is collected only during the worker's tracked hours and only after consent; the consent record stores policy version, device, timestamp.
- Collect the minimum: no document numbers or scans; no `source` field on events.
- Google Maps (ADR-033) receives the map area a dashboard user views and the text typed in the map search. Worker positions and boundaries come from our own API and are drawn in the browser; the backend never calls Google.
- Access to raw locations is limited to roles in scope and logged.
- **Data residency**: each country's personal data is stored and backed up in that country (ADR-009, `legal/02-compliance-review.md`). Avoid sending personal data to third-party SaaS (analytics, error tracking, AI APIs) and scrub payloads.
- Support retention policy enforcement and subject-access exports by employee.
- Breach response runbook (`docs/runbooks/`, to be written in M9).
- Legal review is required before go-live in each country (UAE PDPL; KSA PDPL and SDAIA requirements). The project does not give legal advice.

## 3. Audit
Every state-changing action writes `audit_logs` (actor, role, action, entity, safe diff, reason, UTC time, IP). It is append-only in the database too: a trigger refuses UPDATE, DELETE and TRUNCATE (migration 0040, audit M7), except under the administrative bypass `fwt.bypass_immutability` that Clear Database uses. Phone events are append-only in the database (trigger). Raw events, attendance versions, comments, approvals and payroll snapshots are themselves immutable history.

## 4. Data retention and archiving   [DEC-38]
Detailed schedule and the legal rationale: `legal/04-data-inventory-retention-DPIA.md`.
- **Raw location events**: 13 months in the live database, then an **encrypted yearly archive** kept for a fixed period decided with counsel (proposal 5 years), then deletion. (The client asked to keep location and attendance records permanently; this needs legal agreement, see `legal/01-human-actions.md`.)
- **Attendance, payroll, reports, approvals, audit**: kept live for 7 years (small tables), then anonymised. Generated reports are kept with them.
- **Yearly clean-up**: after the year's payroll is approved, an Admin runs the archive: export the year's raw events and derived detail to encrypted files with checksums, **download an encrypted copy to a local machine and store a second copy in cloud storage**, verify by restoring a sample, then purge from the live database. Archives are never deleted without a legal decision.
- `sync_changes`: 60 days (deleted daily by `retention_purge`; the cursor floor is not advanced yet, see the audit).
- Employees leaving: kept at least 2 years after end of service (UAE labour law), then anonymised.

## 5. Backup and recovery
- Managed PostgreSQL with **point-in-time recovery**, daily snapshots, multi-AZ.
- Second copy in a different zone/region **inside the same legal territory**.
- Targets (confirm with client): **RPO <= 15 min, RTO <= 4 h**.
- Exports and archives are in the local file store today; production needs persistent storage with versioning (a temporary disk, as on Render's free plan, loses them on redeploy).
- **Restore drill every quarter**; record the result. Backups are encrypted; keys in a managed KMS.
- Migration safety: expand/contract, backup/snapshot before each production migration, rollback plan in the release notes.

## 6. Performance targets (500 workers, ~100 dashboard users)
| Operation | Target (p95) |
|---|---|
| List endpoints | < 300 ms |
| Week view (one week, all worksites in scope) | < 1.5 s |
| Event batch ingest (200 events) | < 500 ms |
| Sync changes pull | < 300 ms |
| Daily attendance recompute (one employee-day) | < 2 s |
| Payroll preview (500 employees, one month) | < 3 min (background) |
| Report export (up to 50k rows) | < 2 min (background) |
Volume estimate: 500 workers x 10 h x 12 pings/h ~ 60k events/day ~ 22M/year ~ 5-6 GB/year.

## 7. Availability and operations
Single region, multi-AZ database, at least two API instances. Zero-downtime deploys (rolling). Planned maintenance windows outside 04:00-18:00 local (workers' day). Health checks (`/health/liveness`, `/health/readiness`), alerting on failed jobs (`JOB_FAILURE`), error rate, DB connections and disk. The worker process must run alongside the API (it does not on the Render pilot yet).

## 8. Database policy summary
Roles as in 13 section 9; connection pool sized to instances; `mobile_event_logs` and `audit_logs` append-only (triggers); a 30 s statement timeout on every app connection (`DB_STATEMENT_TIMEOUT_SECONDS`; the yearly archive and the retention purge lift it to 15 minutes for their own transaction); all FKs `RESTRICT`; migrations only through Alembic by `fw_migrator`.

## 9. Indicative infrastructure cost (planning only; validate in the provider's calculator)
Production for ~500 workers: ~USD 650-1,000 per month (two small containers, managed Postgres multi-AZ, storage/backup, load balancer/WAF, monitoring); staging adds ~250-400. Gulf regions typically cost more than US regions. Add SaaS (source control, error tracking, map tiles) ~50-200.

## 10. Accessibility and localization
Web: keyboard navigation, focus visibility, ARIA on the scheduler, contrast. English first; structure strings for later Arabic and RTL.

## 11. Hosting and database recommendation
- **Managed PostgreSQL with PostGIS, not a self-managed VM database.**
- **Provider: Microsoft Azure, region UAE North (Dubai)**, Azure Database for PostgreSQL flexible server with zone-redundant high availability and geo-redundant backup; UAE Central (Abu Dhabi) is the in-country recovery region (it is access-restricted: confirm with Microsoft that the subscription can use it). PostGIS is supported through the extension allow-list.
- **Why**: in March 2026 the AWS UAE region was physically damaged and some data hosted in a single zone could not be recovered, so multi-AZ in one region is not enough; two in-country regions plus tested restores are required. Other Gulf providers (including Oracle in Dubai) were also affected by incidents, so no provider is assumed immune.
- **Backups**: daily plus point-in-time recovery in-country; **restore drill every quarter**; an additional encrypted off-region copy only after counsel confirms it is permitted.
- **Saudi stack**: separate, inside the Kingdom, when Saudi goes live (AWS and Azure Saudi regions were announced for late 2026; confirm availability, PostGIS support and the legal position at that time).
- **Application hosting**: one container host in the same region as the database for the pilot; two instances behind a load balancer for production.
- **Portability**: plain PostgreSQL + PostGIS; moving provider is a dump and restore.
- **Pilot (as built)**: Render, with a static site for the web, one Docker web service for the API (free plan) and Render PostgreSQL (`render.yaml`, runbook 09). Not the production hosting: no worker container (the API runs the timed jobs, `RUN_SCHEDULER_IN_API`, and catches up when the free instance wakes), temporary disk, region outside the UAE.

- Cost, backups and recovery targets: sections 5 and 9.
