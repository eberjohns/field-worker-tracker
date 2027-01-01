# Open audit findings (handover, 17 Dec 2026, v1.83.0)

Every finding of the [pre-pilot audit](../audit/2026-12-pre-pilot-audit.md) that is **not fixed**, with its suggested fix. The audit report has the evidence, the impact and the file references for each ID. Generated from the report's tables; the owner chose to skip the Medium and Low findings before the subscription ended (16 Dec), so they are all still open.

**Effort:** S = up to a day, M = a few days, L = a week or more (the audit's estimate).

## Fixed (not listed below)

| ID | Fixed by |
|---|---|
| DOC-1 | #92 (v1.73.0): archive purge guard |
| PRIV-1 | #93 (v1.74.2): pay in the data export |
| SEC-1 | #93 (v1.74.2): stored month-end reports scoped |
| MOB-2 | #94 (v1.75.0): revoked phones stay revoked |
| MOB-3 | #94 (v1.75.0): consent notice versions |
| PAY-3 | #95 (v1.76.1): out-of-date drafts refused |
| PAY-1 | #96 (v1.77.0, DEC-88) and #97 (v1.78.1, DEC-89): no deduction of overtime or of paid days off |
| MOB-10 | #99 (v1.80.0, contract 1.5.2): phone tokens last 900 s |
| PAY-2 | #100 (v1.81.2, DEC-90): joiners and leavers prorated |
| REL-2 | #101 (v1.82.0): failed jobs and backups on the Admin dashboard (an outside monitor, disk space and email are not built; UptimeRobot on /health is set up by the owner) |
| REL-3 | #101 (v1.82.0): one alert per job, a retry wait, day close worker by worker |
| TEST-9 | v1.92.0: actions on Node 24, pinned by SHA; CI permissions, timeouts and concurrency |

## Critical and High (6 open)

| ID | Area | Severity | Title | Suggested fix | Effort | Status |
|---|---|---|---|---|---|---|
| REL-1 | Reliability | Critical | Backups only on the same server, once a day; the docs promise 15-minute recovery | An off-server copy (`BACKUP_REMOTE`, an in-country bucket). Rewrite the three docs with the real recovery point and time. Keep the passphrase and keys in the password manager, off the server. | S + client | Docs fixed in v1.83.0 (doc 14 §5, runbooks 02 and 10). **Open, client:** an off-server copy (`BACKUP_REMOTE`), backups more often than daily, the recovery point and time accepted. |
| PERF-1 | Performance | High | The yearly purge can't finish: five foreign keys to `mobile_event_logs` have no index | Add the 5 indexes (`CREATE INDEX CONCURRENTLY`). Purge in batches. | S | **Fixed** (v1.112.0, migration 0047): the five indexes; 100 k events purge in 4 s. Not batched: one transaction keeps the all-or-nothing check. |
| PERF-2 | Performance | High | The yearly archive builds the whole year in memory, on the event loop | Stream the events (`yield_per`), gzip and encrypt in chunks or one file per month. Cap retries. Set a memory limit. | M | **Fixed** (v1.113.0): streamed in chunks of 5,000 rows, compressed and encrypted in a thread; +112 MB at 600 k events (was +1.2 GB at 200 k); verify and the decrypt tool stream too. Retries: already capped (REL-3). Memory limit: not set (a server setting, for the owner). |
| FE-4 | Frontend | High | The web never refreshes its token: users are signed out about hourly and lose unsaved work | Refresh through the httpOnly cookie on 401, then retry once. Keep the return URL. | M | **Fixed** (v1.114.0): renewed ahead of expiry and on a 401, the call retried once; one renewal at a time across tabs; `/login?next=` when the session is over. |
| TEST-4 | Tests | High | Import rollback and the import error report are never tested | A test that imports, rolls back and asserts what changed. A test that downloads the error report and checks its columns. | S–M | Open |
| PRIV-11 | Privacy | High | The documents describe a different server; the server's country and the Saudi transfer basis are not recorded | Owner and counsel: record the server's country and the hosting provider's data-processing terms, and decide the Saudi transfer basis. Update the legal docs, DEC-55, ADR-009, doc 14 and the runbooks. Not legal advice. | S (docs) + decision | Docs note it in v1.83.0 (doc 14 §11, legal docs, DEC-55, ADR-009). **Open, owner and counsel:** the server's country, Contabo's data-processing terms, the Saudi transfer basis (O16). |

## Medium (72 open)

| ID | Area | Title | Suggested fix | Effort |
|---|---|---|---|---|
| DATA-1 | Data | Approve plus a re-run of the same month deletes the approved run (verified; ← High) | A per-country-month advisory lock in generate, approve and cancel. Delete only `status='DRAFT'` with a row-count check. | S |
| DATA-2 | Data | Nothing in the database enforces one run per country and month (DEC-79) (verified; ← High) | A partial unique index on `(country, period_start) WHERE status IN ('DRAFT','APPROVED')`, created concurrently after checking live data. Map it to 409. | S |
| DATA-6 | Data | Two approvals of the same draft both succeed (verifier, new) | `with_for_update` in approve. | S |
| DATA-3 | Data | Version checks are check-then-write, so two simultaneous saves lose one change | `version_id_col`, with StaleDataError mapped to 409. | M |
| DATA-4 | Data | Event dedupe and recalculation are check-then-insert | `ON CONFLICT DO NOTHING`. An advisory lock per employee-day. | S |
| DATA-5 | Data | A recalculation after approval moves the locked day's current calculation | Store the new calculation without making it current. | S |
| PAY-4 | Payroll | A salary row dated mid-month pays the whole month at the new salary (owner) | Accept the 1st only, or apply from the next month. Refuse dates inside an approved month. | S |
| PAY-5 | Payroll | "Gross pay" is already net of deductions, so gross = net everywhere (owner) | Store the real gross and net. Decide the staff-cost basis and correct doc 06. Mobile note. | S |
| PAY-7 | Payroll | Absences are not capped like unpaid leave; long-day workers lose more than a day per day (owner) | Owner decision on DEC-30 and DEC-80. | S |
| PAY-8 | Payroll | When the plan is longer than the standard hours, a short day is deducted and its overtime paid at once (owner) | Owner decision, e.g. deduct only below `min(plan, standard)`. | S |
| CODE-1 | Code | Attendance threshold settings never read (PAY-6) (verified; ← High) | Read them per country and date in `recalculate_day`. Snapshot them in the input hash. One helper for standard hours. | M |
| CODE-2 | Code | `default_weekly_off_day` never read; a blank weekly off is handled four ways (verified; ← High) | One resolver, or fill in the default at import and creation. | M |
| CODE-4 | Code | Seven mobile, event and scheduling settings are hard-coded | Read each for the right country and date, or retire the key. | S |
| CODE-5 | Code | Gratuity, leave-salary and planned-workday settings have no effect (PAY-11 part) | Wire them up, or mark them "not used" in doc 16 and in Settings. | S |
| CODE-6 | Code | The currency setting is used by the payroll run only | One resolver. The payslip reads the run's stored currency. | S |
| CODE-7 | Code | Leave Management "Download template" always fails | Use the `.xlsx` path. | S |
| CODE-8 | Code | Routes contain SQL and business rules | Move into services, with one setting validator. | M |
| CODE-9 | Code | 94 imports of other modules' internals | Export from each `__init__`, and add an AST boundary check to CI. | M |
| MOB-1 | Mobile | The snapshot cursor can sit below the sync floor, so a phone is told to resync forever (verified; ← High) | Snapshot and heartbeat cursor = `max(own, floor)`. Mobile note. | S |
| MOB-4 | Mobile | Consent recorded without checking the version | Validate against the published versions. | S |
| MOB-5 | Mobile | An event timestamp without a time zone crashes the whole batch with a 500, forever | `AwareDatetime` (or assume UTC) for both time fields. | S |
| MOB-6 | Mobile | One malformed event rejects the whole batch with 422; `INVALID_SCHEMA` per event is never sent | Parse items one by one and reject only the bad ones. | M |
| MOB-7 | Mobile | A phone clock more than 5 minutes fast loses its events (owner) | Owner decision: correct by the reported clock difference and flag `CLOCK_SKEW`. | S–M |
| MOB-8 | Mobile | `GET /mobile/me/payroll` skips the mobile guards (SEC-10) | Use the mobile auth context. Mobile note. | S |
| SEC-2 | Security | Planner writes have no scope check (verified; ← High; owner may keep High) | Resolve AccessScope in every planner write: 404 outside scope, `OUT_OF_SCOPE` for workers. Tests. | M |
| SEC-3 | Security | Engineers can change boundaries and occurrences outside their scope | Check `can_view_worksite` on every target and source. Owner to confirm boundary editing is scoped. | S |
| SEC-5 | Security | With the shared default password, a colleague can take over an account that hasn't signed in yet (owner, DEC-74) | Owner: onboard in batches, shorten `default_password_max_days`, have an Admin approve the first binding, or give the Admin a "never signed in" list. | S–M |
| SEC-6 | Security | Alerts addressed to a role are visible to, and resolvable by, everyone with that role | When an alert names an employee, require that employee to be in scope. | S |
| SEC-7 | Security | Formula injection in CSV report exports and the employee and worksite Excel exports | Prefix `= + - @ \t \r` with `'` in CSV. `strings_to_formulas: False` or `write_string` in xlsx. | S |
| SEC-9 | Security | Access tokens stay valid up to 60 minutes after logout, a reset, a device reset or a role change (verifier rated Medium; ← Low) | A session-id or password-version claim, checked; or a 15-minute token. | S–M |
| REL-4 | Reliability | Failed jobs and 500 errors write SQL parameters (personal data) to logs and alert text | `hide_parameters=True` on both engines. Short job errors. Log each 500 once with a request id. | S |
| REL-5 | Reliability | The yearly archive retries every minute on failure (see PERF-2) | Cap retries (with PERF-2). | S |
| REL-6 | Reliability | A deploy can silently move the server back to an older commit | Refuse a commit older than HEAD unless it's an explicit rollback. | S |
| REL-7 | Reliability | After a database restart the Live Map loses updates from the other API process | Reconnect on close, or refetch every 60 s. | S |
| PERF-3 | Performance | Every phone upload writes a new attendance calculation version, and each recalculation reloads all earlier ones (verified; ← High) | Skip a version when only new pings arrive. Don't load old versions. | M |
| PERF-4 | Performance | Every event is inserted then updated; 4 of 6 event indexes are unused; doc 14 underestimates storage about 4.5× | Write enriched fields on insert. Drop the unused indexes. Correct doc 14. | M |
| PERF-5 | Performance | `/payroll/runs/{id}/issues` loads the whole month's calculations: 2.7 s | Aggregate in SQL. | S |
| PERF-6 | Performance | `/devices` makes one query per device: 788 ms, 502 queries | Eager-load. | S |
| PERF-7 | Performance | `/events` without an employee scans the whole event table | Require an employee or a time index. | S |
| PERF-8 | Performance | Lists with no maximum or no paging; four web pages cut the employee list below pilot size | Paging with a max. Raise or remove the web caps. | M |
| PRIV-3 | Privacy | Tracking accepted without consent on record (verified; ← High) | Default to PENDING. Refuse uploads until consent is recorded. Mobile note. | M |
| PRIV-5 | Privacy | Location data is never deleted in practice: the purge fails, and archives and last positions are kept forever (verified; ← High) | Clear or repoint the last position. Purge by one consistent date. Batch it (with PERF-1). | M. **Fixed** (v1.112.0): last positions of purged events are deleted with them; events go by their date in the worker's country; an event a kept visit or gap points at stays. Archives kept forever and `purge_live_events=False` in the daily job: unchanged (retention still needs the owner). |
| PRIV-6 | Privacy | The data export (DSAR) leaves out most of the person's data (owner) (verified; ← High) | Owner and counsel decide the scope, then extend the export. | M |
| PRIV-7 | Privacy | Anonymisation leaves the person identifiable and can run on an active worker (verified; ← High) | Anonymise or delete every table in the inventory. Refuse active workers. | M |
| PRIV-8 | Privacy | Many views of location are not logged | Log those reads. Add a viewer. | S–M |
| PRIV-9 | Privacy | `/events` returns positions from a day outside the caller's scope | Clip to the scoped local day. | S |
| PRIV-10 | Privacy | Report files, import rows, open alerts, devices and sessions are never deleted | Add them to the retention job. | M |
| PRIV-12 | Privacy | Nothing on the server limits tracking to working time | Owner: tracking window and precision. Mobile note. | M |
| FE-1 | Frontend | Attendance drawer Approve/Reject shown to Supervisors (403), hidden from Superintendents (verified; ← High) | Gate on A, E and Superintendent. | S |
| FE-3 | Frontend | Failed loads show as empty data (verified; ← High) | Return the error from `loadAll`. Show a banner with Retry. | M |
| FE-5 | Frontend | Employee page requests salaries for non-Admins; the 403 text is a Python dict | Fetch for Admin only. Fix the error formatting. | S |
| FE-6 | Frontend | Worksite pages request salary revisions for Superintendents and Supervisors | Gate by role. | S |
| FE-7 | Frontend | Posting an attendance comment fails silently; three drawer inputs have no labels | Show the error. Add labels. | S |
| FE-8 | Frontend | The menu hides pages the API and docs allow | Align the menu with the API and fix doc 10. | S |
| FE-9 | Frontend | Admin-only controls and raw errors on pages other roles can open by URL | A role guard per route. | S–M |
| TEST-1 | Tests | No test sends a malformed, expired or wrong-signature token, or a revoked device (verified; ← High) | One parametrised test file for both auth dependencies. | S |
| TEST-2 | Tests | `/auth/refresh`, `/auth/logout` and `/mobile/auth/refresh` have no HTTP test (verified; ← High) | API tests. | S |
| TEST-3 | Tests | No route-inventory test; several guarded routes never run (verified; ← High; corrected) | An inventory test with a public allow-list. Role tests for the listed routes. | M |
| TEST-5 | Tests | Several payroll and salary service paths are untested | Tests for revisions and future-dated updates. | M |
| TEST-6 | Tests | 26 of 101 test files fail when run alone | Import `fw.main` and `configure_mappers()` in conftest. Add a DB marker. | S |
| TEST-7 | Tests | A salary test fails on the last evening of each month | A frozen clock. Ban `date.today()` in tests. | S |
| TEST-8 | Tests | CI doesn't check the lockfile; a manual staging deploy skips CI; the migration check never upgrades back | `uv sync --locked`. The dispatch checks CI. Re-upgrade after the downgrade. | S |
| TEST-10 | Tests | actionlint isn't in CI; the docs promise update PRs and an image build that don't exist | actionlint, dependabot and a `docker build` step. Fix doc 15. | S |
| TEST-11 | Tests | The scheduler failure path, app startup and the live-map listener are never run | Tests for a failing job, the lifespan, NOTIFY and the 500 handler. | M |
| TEST-12 | Tests | The log redaction filter and the anonymisation route are untested | Unit and API tests. | S |
| DOC-2 | Docs | Runbook 03's incident SQL fails on the real schema (verified; ← High) | Correct the SQL. Add the `compose exec db psql` line. Point to JWT_SECRET rotation (runbook 11 §7.3). | S |
| DOC-3 | Docs | Runbook 10's archive and retention API section has the wrong paths, body and file name | Fix the runbook. | S |
| DOC-5 | Docs | Runbook 04's sync diagnostics and recovery don't work | Rewrite runbook 04. | S |
| DOC-6 | Docs | Runbook 11 §4's manual rollback reads a file that the scripted deploy doesn't write | Read `.deploy/last-ok`. | S |
| DOC-7 | Docs | Runbook 09 says to sign in as ADMIN001 on a fresh database, but no migration creates it | Add the step. Fix the comment. | S |
| DOC-8 | Docs | Doc 08 lists routes that don't exist and misses real ones | Regenerate Appendix A from the routes. | S |
| DOC-9 | Docs | Runbooks 05 and 10 use wrong UI labels | Fix the labels. | S |

## Low (33 open)

| ID | Area | Title | Suggested fix | Effort |
|---|---|---|---|---|
| SEC-8 | Security | Changing your own password leaves other sessions open | Revoke the user's other sessions. | S |
| SEC-11 | Security | `GET /devices` shows every phone to Engineers and Superintendents | Admin-only or scoped. Align the docs. | S |
| SEC-12 | Security | Refused access is not audited | Log 403s with a rate cap. | S |
| SEC-13 | Security | `APP_ENV` defaults to `local` (blank Admin login, dev secrets, localhost CORS) | Fail closed. | S |
| MOB-9 | Mobile | The leave-approved DAY_PLAN change differs from the snapshot | Use the shared resolver. | S |
| MOB-11 | Mobile | The contract's error-code table doesn't match the code | Align the docs or the code. | S |
| MOB-12 | Mobile | `sync/ack` echoes the request cursor, not the stored one | Return the stored cursor. | S |
| MOB-14 | Mobile | Mobile doc drift | Fix the docs. Send a decimal (mobile note). | S |
| PAY-9 | Payroll | The "short day pending review" issue lists days with 0 deductible minutes | Use the deductible minutes. | S |
| PAY-10 | Payroll | Rounding: OT hours per day; rate before multiplying | Sum the minutes, then round once. | S |
| PAY-11 | Payroll | The Generate dialog's paid-leave text is fixed | Read the setting. | S |
| PAY-12 | Payroll | An absent day isn't always deducted in full | Skip the rounding for absences, or reword. | S |
| REL-8 | Reliability | Settings › System shows the wrong "due" time for day close | Pass the delays. | S |
| REL-9 | Reliability | Pending-visit detection ignores its country | Filter by the country of the day. | S |
| REL-10 | Reliability | Backup script gaps | Temp file plus `mv`, an EXIT trap, `rclone copy` with versions. | S |
| REL-11 | Reliability | Deploy and operations hygiene | Small fixes. | S |
| PERF-9 | Performance | Attendance list rows are about 6 KB each | Trim the list schema. | S |
| PERF-10 | Performance | About 27 queries per recalculation, 5 of them the same settings read | Cache settings per run. | S |
| PERF-11 | Performance | The payroll draft decodes JSON it doesn't use | Defer the column. | S |
| PRIV-13 | Privacy | Privacy documents drift from the code | Fix the docs. | S |
| FE-2 | Frontend | "Recalculate Day" shown to Superintendents (verified; ← High) | Admin only. | S |
| FE-10 | Frontend | The Payroll page says Engineers can access it | Fix the text. | S |
| FE-11 | Frontend | No not-found page | Add one. | S |
| FE-12 | Frontend | System times in the viewer's clock, with numeric dates | Item 16. | S |
| TEST-13 | Tests | Tests that rely on sleeps and prints | Events or barriers instead. | S |
| TEST-14 | Tests | Report handlers about 20 % covered; the web planner, countries feature and 401 handler untested; two modules never imported | Smoke tests. Remove the dead modules. | M |
| CODE-10 | Code | Dead code and duplicates; an unused grade-change endpoint that ignores DEC-68 future dates | Delete or merge. | S |
| CODE-11 | Code | About 21 endpoints with no caller | Delete, or record why they stay. | S |
| CODE-12 | Code | Settings read but not documented | Doc 16. | S |
| DOC-10 | Docs | README, AGENTS and CLAUDE are stale | Update. | S |
| DOC-11 | Docs | Two project skills point at moved code | Update. | S |
| DOC-12 | Docs | Small stale details in runbooks 07–11 | Update. | S |
| DOC-13 | Docs | Doc 02 role matrix drift | Update. | S |
