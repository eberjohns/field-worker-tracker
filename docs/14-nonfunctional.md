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

**As built (17 Dec 2026; audit REL-1).** This replaces the earlier plan for a managed database with point-in-time recovery: that was never built.
- **One server:** the client's Contabo server (Ubuntu 24.04, 6 vCPU / 12 GB / 200 GB, shared with other modules; DEC-74, DEC-84, runbook 11). The database is PostgreSQL 16 + PostGIS in a Docker container on that server, not a managed service.
- **Backups:** the `backup` container takes **one backup a day** (02:30 server time) of the database (`pg_dump`) and the uploaded files. Both are encrypted (gpg, AES-256) and the database copy is checked by reading it back. 14 daily and 8 weekly copies are kept, plus 5 taken before each deploy (`predeploy/`). Runbook 11 §5.
- **Where they are:** **on the same server only** (`/opt/landscape-sme/modules/field-tracker/backups`). `BACKUP_REMOTE` (an off-server copy, runbook 11 §5.2) is not set. Losing the server or its disk loses the data and the backups together.
- **What that means today:**
  - **Recovery point:** up to 24 hours of entries can be lost, or more since the last deploy's backup, if the database has to be restored.
  - **Recovery time:** a restore on the same server takes minutes to an hour (runbook 11 §5.5). If the server itself is lost there is nothing to restore from.
  - **No point-in-time recovery** (no WAL archiving).
- **Seen in the app** (v1.82.0): each backup records itself; the Admin dashboard shows *System needs attention* when the last backup failed or none has succeeded for 26 hours.
- **Restore drill:** `restore.sh drill`, **monthly** and after any backup change (runbook 11 §5.4). It restores the newest copy into a scratch database and compares row counts; the live database is not touched.
- **Open, for the client** (PROJECT-STATUS §4):
  - an off-server copy: a storage bucket, in-country if counsel requires it (`BACKUP_REMOTE`, ready in the code);
  - backups more often than daily, for example every 6 hours (`BACKUP_CRON`), if the disk and the cost allow;
  - the recovery point and time the client accepts.
- Exports and archives are in the server's file storage (`fieldtracker_dev_storage`), backed up with the files.
- Migration safety: expand/contract, a backup before each deploy (automatic), rollback plan in runbook 11 §4.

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
**As built:** one server, one API process, one worker process (the timed jobs), one database. There is no second server or zone. A deploy restarts the API for a few seconds, plus any migration time.
- **Health:** `/health` (the API answers) and `/health/ready` (the database answers).
- **Uptime monitor:** UptimeRobot checks `https://fieldtracker.italianplanters.com/health`. The owner set it up; it is not in the code. Its alerts go to the owner. `/health` doesn't check the database, so a monitor on `/health/ready` as well would catch a database outage.
- **Failed jobs and backups:** the Admin dashboard's *System needs attention* banner (a stopped job runner, failed or late jobs and backups), and one `JOB_FAILURE` alert per failing job (v1.82.0). There is no email (it needs an SMTP account).
- **Not monitored:** disk space, error rate, database connections.
- Planned maintenance: outside 04:00-18:00 local (the workers' day).

## 8. Database policy summary
Roles as in 13 section 9; connection pool sized to instances; `mobile_event_logs` and `audit_logs` append-only (triggers); a 30 s statement timeout on every app connection (`DB_STATEMENT_TIMEOUT_SECONDS`; the yearly archive and the retention purge lift it to 15 minutes for their own transaction); all FKs `RESTRICT`; migrations only through Alembic by `fw_migrator`.

## 9. Infrastructure cost
The client's own Contabo server, shared with other modules; there is no separate hosting bill for this system. An off-server backup bucket would add a small monthly cost (storage for about 22 encrypted copies). Google Maps is billed to the client's key (runbook 08).

## 10. Accessibility and localization
Web: keyboard navigation, focus visibility, ARIA on the scheduler, contrast. English first; structure strings for later Arabic and RTL.

## 11. Hosting

**As built (DEC-74, DEC-84; runbook 11):** one server for every country, the client's Contabo server at `https://fieldtracker.italianplanters.com`, running as `APP_ENV=staging` until production gets a second hostname. Rootless Docker (`docker-compose.vps.yml`): web, API, worker, migrator, PostgreSQL 16 + PostGIS, backup.

**Replaced:** the earlier recommendation of Azure UAE North + UAE Central with a managed database and a separate Saudi stack (DEC-55, ADR-009) was not built. Render (runbook 09) was a demo host only.

**Open, for the owner and counsel** (audit PRIV-11; PROJECT-STATUS O16):
- the server's country (Contabo's data centre) is not recorded;
- the legal basis for keeping Saudi workers' data on it is not decided;
- Contabo's data-processing terms are not recorded.

Until then the legal documents (`docs/legal/`) still describe the old plan; they carry a note that says so. Not legal advice.

**Portability:** plain PostgreSQL + PostGIS; moving to another server is a backup and restore (runbook 11 §5.5).

- Cost, backups and recovery targets: sections 5 and 9.
