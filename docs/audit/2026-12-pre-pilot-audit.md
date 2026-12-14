# Pre-pilot audit: field-worker-tracker `main` @ `abe023a` (v1.71.0)

Dates: 11–14 Dec 2026. **Review only: nothing is fixed in this PR.** The owner chooses which findings to fix; each fix is then a small PR from main.

## How it was done

- **Eleven areas, one reviewer each.** The areas were security, data integrity, payroll, mobile contract, reliability and operations, performance, privacy, frontend, tests and CI, code health, and docs. Each reviewer had its own copy of the demo data. None of them changed the repository.
- **Evidence.** Every finding has file:line evidence. Most also have a probe: an in-process HTTP request, a query, or a script run against the real code, with its output. The probe scripts and outputs were kept outside the repository.
- **Verification.** Every first-pass High and Critical finding (42 of them) was re-checked by a second reviewer who had not written it, on a fresh demo copy. Their verdicts are in the **Check** column:
  - **C**: confirmed (reproduced, or the code unambiguously does it);
  - **P**: plausible (the code reading holds, but it was not reproduced);
  - **adj**: the severity was changed (the first-pass severity is shown after the arrow).
  - None of the 42 was a false positive. Two details were corrected: TEST-3 lost two routes that are in fact tested, and PERF-3's "121 versions in the demo" came from a synthetic probe (the demo has at most 2).
- **Merged duplicates.** Findings reported by several reviewers are merged into one entry; the other IDs are listed with it.
- **Doc comparison.** The code was checked against AGENTS.md, `.agents/rules`, the decision register, PROJECT-STATUS §1, the runbooks, the mobile contract and the user-facing docs. Disagreements are in the findings ("Doc" column) and summarised in §5.
- **Databases.** Only throwaway copies of the demo data were used (`fw_audit_*`, `fw_verify_*`, and test databases ending in `_test`). The owner's `fw_db` was not changed. No payroll was approved outside the copies. There was no server access.
- **Personal data.** Workers are named by Tally ID only. All amounts are demo or invented values.
- **Checks run.**
  - The full backend suite: 594 passed (with 88.4 % line coverage).
  - Web: 262 tests.
  - Secrets and dependencies: gitleaks over the full history (249 commits, no leaks), `pip-audit` and `pnpm audit --prod` (no known vulnerabilities).
  - Probes: a route walk of all 268 routes; Playwright on 27 pages × 4 roles (108 visits); performance on a copy scaled to 500 workers and 1.76 M location events.
- **Not covered** (the usage limits cut some areas short):
  - migration downgrade and upgrade runs on data;
  - a full money-rounding review outside payroll;
  - docs 07, 10, 11 and 16 compared with the code;
  - keyboard and contrast accessibility;
  - a restore drill on a fresh server;
  - the mobile app itself (built by another team).

**Severity.**
- **Critical:** an exploitable hole, or data loss or wrong pay for many workers.
- **High:** realistic wrong pay, data exposure, or a failure with no recovery.
- **Medium:** limited impact, or a workaround exists.
- **Low:** polish.

**Effort.** S is under half a day, M is 1–2 days, L is more.

## 1. Summary

### Overall state

The system is in good shape on the basics:
- **Sign-in:** every non-public route requires sign-in, and forged, expired and `alg=none` tokens are refused.
- **Scope:** detail pages and lists hold the crew and site scope.
- **Phone uploads:** duplicates and late or out-of-order events are handled.
- **Payroll formulas:** they match the client's sheet.
- **Contract:** the mobile contract is backward compatible with 1.2.0.
- **Speed:** almost every page and job is fast at 500 workers.
- **Repository:** no secrets in git history and no known vulnerable dependencies.

**The risks before the pilot are elsewhere:**
- **Pay rules not yet decided:** public holidays, joiners and leavers, and late approvals.
- **A few permission gaps:** pay in the worker data export, unscoped stored reports, and a revoked phone coming back.
- **Phone consent:** a fragile consent notice.
- **Operations:** backups on the same server, and job failures that nobody sees.
- **Documents:** runbooks and legal documents that describe a different setup.

**Counts after verification:** 1 Critical, 15 High, 73 Medium, 34 Low (123 findings after merging duplicates).

### Top 10 risks

| # | Risk | Findings |
|---|---|---|
| 1 | A worker scheduled on a public holiday who takes it off loses that day's pay. A worker who works part of a holiday or weekly off is paid OT2 and also deducted for the missing hours. | PAY-1 |
| 2 | Approving a payroll draft does not check whether attendance changed after it was made. Overtime or decisions approved later are lost, and the month locks. | PAY-3 |
| 3 | A worker deactivated before the month's draft is dropped from that month entirely, with no payslip and no warning. Joiners are paid the full month, silently. | PAY-2 |
| 4 | Backups are kept only on the same server, once a day. The docs promise 15-minute recovery from a second site. | REL-1 |
| 5 | Supervisors, Superintendents and Engineers can download a worker's pay through the data export (DSAR). These exports are not audited. | PRIV-1 |
| 6 | Stored month-end attendance reports show every worker to any Supervisor, Superintendent or Engineer. | SEC-1 |
| 7 | Publishing a second consent notice breaks the phones' consent step (500), and phones are never asked to accept the new notice. | MOB-3 |
| 8 | A revoked phone works again as soon as the worker's new phone is bound. This defeats the one-phone rule. | MOB-2 |
| 9 | A failing scheduled job floods the Admin with an alert a minute and blocks that country's later day closes. A failed backup or a dead worker alerts nobody. | REL-3, REL-2 |
| 10 | The server's country, and the legal basis for keeping Saudi workers' data on it, are not recorded. The legal documents still describe Azure with a separate Saudi stack. | PRIV-11 |

### Pilot GO / NO-GO

**Must be fixed or decided before real workers use it (NO-GO until done):**

| Item | Findings | Who | Effort |
|---|---|---|---|
| Decide and fix the holiday and weekly-off rule: no shortfall on OT2 days, and day close skips public holidays. | PAY-1 | Owner decision, then code | S |
| Refuse or warn when approving a stale draft. | PAY-3 | Code | S |
| Include every worker employed in the month, and flag joiners and leavers (proration is the owner's call). | PAY-2 | Code + owner | S–M |
| Take pay out of the data export for non-Admins (or make it Admin-only), and audit the export. | PRIV-1 | Code | S |
| Make stored operational reports Admin-only, or scope them. | SEC-1 | Code | S–M |
| Make the consent notice fetch use the latest version; send the real policy version. | MOB-3 | Code + mobile note | S |
| Revoke a reset phone's sessions, and tie phone tokens to the device. | MOB-2 | Code + mobile note | S–M |
| An off-server backup copy, and docs that state the real recovery point. | REL-1 | Client (bucket) + docs | S |
| Deduplicate job-failure alerts and close day close worker by worker; alert on a stale backup or a dead worker. | REL-3, REL-2 | Code | M |
| Record the server's country, and decide the Saudi transfer basis with counsel. Update the legal docs, DEC-55 and ADR-009. | PRIV-11 | Owner + counsel | S (docs) |
| Untick "purge" by default in Run Yearly Archive, add the 13-month guard, and fix runbooks 05 and 10. | DOC-1 | Code + docs | S |

**Should be fixed in the first weeks** (cheap, or due soon):
- **Sign-in:** the web refreshes its token instead of signing out hourly (FE-4).
- **Payroll races:** the race guards on payroll runs (DATA-1, DATA-2, DATA-6).
- **Scope gaps:**
  - planner writes and boundary edits outside the user's scope (SEC-2, SEC-3);
  - alerts visible across crews (SEC-6).
- **Exports:** formula injection in exports (SEC-7).
- **Logs:** personal data in logs (REL-4).
- **Phone uploads:** an event with no time zone, or one bad event, blocks the upload (MOB-5, MOB-6).
- **Tests and settings:**
  - tests for import rollback (TEST-4);
  - the dead attendance settings, which should be read or hidden (CODE-1, CODE-2).

**Can follow the pilot start, but has a date:**
- **Resync loop:** MOB-1 appears about 60 days after the first data (around Feb 2027).
- **Yearly archive and purge:** PERF-1, PERF-2 and PRIV-5. The first full-year run is on 1 Jan 2028. The 2026 archive on 1 Jan 2027 is small.

**Owner and client decisions needed:**

| Topic | Findings |
|---|---|
| Is a public holiday a paid day off? | PAY-1 |
| Joiner and leaver proration | PAY-2 |
| Absences capped like unpaid leave? | PAY-7 |
| Deduction when the plan is longer than the standard hours | PAY-8 |
| Gross vs net on payslips and in staff cost | PAY-5 |
| Mid-month salary dates | PAY-4 |
| Phone clocks more than 5 minutes fast | MOB-7 |
| Onboarding with the shared default password | SEC-5 |
| Contents of the data export | PRIV-6 |
| Tracking outside working time, and location precision | PRIV-12 |
| Whether Supervisors need worker recommendations | §6 |
| Whether boundary editing is scoped | SEC-3 |

## 2. Findings

Columns:
- **Doc:** a document that disagrees with the code.
- **Check:** the verification verdict (High and Critical only).
- **Paths** are relative to `backend/src/fw/` unless they start with `web/`, `docs/`, `infra/` or `.github/`.

### Critical and High

| ID | Area | Sev | Check | Title | Evidence | Impact | Fix | Effort |
|---|---|---|---|---|---|---|---|---|
| REL-1 | Reliability | **Critical** | C | Backups only on the same server, once a day; the docs promise 15-minute recovery | `docker-compose.vps.yml:181-207`: the backup goes to a host folder and `BACKUP_REMOTE` is empty; cron `30 2 * * *`; no WAL or point-in-time recovery. Doc: runbook 02 §1-3, doc 14 §5 and runbook 10 §6-7 describe Azure point-in-time recovery with a 15-minute recovery point. The drill is "monthly" in runbook 11 and "quarterly" in runbook 02 and doc 14. PROJECT-STATUS item 13 records "backups are on this server only". (Merges DOC-4.) | Losing the server or its disk loses all payroll, attendance and documents. Even with the server intact, up to 24 h of entries can be lost. The client may sign off on a recovery promise that doesn't exist. | An off-server copy (`BACKUP_REMOTE`, an in-country bucket). Rewrite the three docs with the real recovery point and time. Keep the passphrase and keys in the password manager, off the server. | S + client |
| PAY-1 | Payroll | High | C, owner | Holiday and weekly-off days deducted; OT2 paid and shortfall deducted on the same day | Holidays are scheduled as normal (ADR-032, `modules/scheduling/materialise.py:16`). The engine measures shortfall against the plan on every day type (`rules/attendance/engine.py:111,195-196`). Day close skips the weekly off but not holidays (`modules/attendance/day_close.py:84-90`). Payroll skips only leave (`modules/payroll/service.py:1584-1604`). **Probe:** a holiday scheduled 8 h with no work became ABSENT with a 480-min shortfall, deducted after approval. 3 h worked on a holiday or weekly off gave OT2 180 **and** a shortfall of 300. | Every template worker who takes a public holiday off loses a day's basic. Partial work on a day off nets about 0.5 h of pay for 3 h worked. DEC-80 already treats these days as non-working for leave. | Owner confirms that holidays are paid days off. On OT2 days the plan and shortfall are 0, and day close skips holidays. Add tests. | S |
| PAY-2 | Payroll | High | C, owner | Mid-month leavers dropped from the run; joiners paid the full month, silently | Run membership is `is_active` when the draft is generated (`modules/payroll/repository.py:396-412`). Employment dates are never read. Deactivation sets `is_active=False` at once (`api/employees.py:603-607`). **Probe:** a leaver who worked 9 days, end date 30 Sep, was not in the run: no payslip, no cost, no issue. A joiner on 21 Sep was paid the full 2,600.00. Doc: doc 06 §4.6 says proration is "outside the system", but nothing lists these workers. | A worker deactivated in early December disappears from November's pay entirely. Cost reports miss them too. | Include anyone whose employment overlaps the month. Add `JOINED_IN_MONTH` and `LEFT_IN_MONTH` issues. Proration is the owner's decision. | S (M with proration) |
| PAY-3 | Payroll | High | C | Approving a stale draft loses later attendance decisions for good | `approve_run` (`modules/payroll/service.py:2203-2301`) never checks for changes after the draft was made, and the issues panel is read live (`web/src/routes/Payroll.tsx:1100-1103`). **Probe:** overtime on 2 Sep was approved after the draft; the issue disappeared; approval returned 200, but the record still pays 1.50 h, not 2.50 h. The day is then locked, and a re-run gives 409. | The normal routine (generate, finish the reviews, approve) pays the old figures and locks the month. | At approval, refuse (409 `PAYROLL_DRAFT_STALE`) or warn when attendance, leave or salary changed after the run was created. | S |
| PRIV-1 | Privacy | High (adj ← Critical) | C | Pay downloadable by non-Admins through the data export (DSAR); exports not audited | `api/employees.py:274-299` checks scope only. `modules/archive/dsar.py:163-196` writes a "Payroll Slips" sheet with gross and net. **Probe:** Supervisor got 200 on a crew worker's export with 2 pay rows, but 403 on `/payroll/runs`. No audit rows were written. The Export button (`web/src/routes/EmployeeDetail.tsx:979`) is shown to every role. Doc: DEC-47 says pay is "strictly ADMIN only". | Supervisors, Superintendents and Engineers can read their crew's pay, and nobody can see that they did. Limited to their own scope. | Make the export Admin-only, or leave out pay for others. Write an audit entry for each export. | S |
| SEC-1 | Security | High | C | Stored month-end operational reports are not scoped (PRIV-2) | `modules/reports/service.py:322` builds the reports with `scope=None`. `:351-355` makes them visible to A, E, S and V. The download (`:499-505`) and the rebuild when missing (`:525`) check the role only. **Probe:** Supervisor 2704 (4 workers in scope) downloaded daily attendance with 24 workers, 21 outside scope. The list returned all 3,160 files. Seven other report types work the same way. Doc: doc 12 §7 says "Supervisor (in scope)"; DEC-57. | Any supervisor can download every worker's times, movements and travel, in both countries. The live report pages hide those same workers. No pay is in these files. | Make operational generated reports Admin-only (other roles use the live, scoped reports), or rebuild them scoped. | S–M |
| MOB-3 | Mobile | High | C | A second consent-notice version makes `GET /mobile/policy/location` return 500; phones are never asked to re-consent (PRIV-4, CODE-3) | `modules/sync/service.py:521-537` calls `scalar_one_or_none()` over every version. Publishing is via `api/settings.py:438` and `web/src/routes/Settings.tsx:356`. `location_policy_version` is the literal 1 (`:657`), and a withdrawal is stored as version 1 (`:501`). **Probe:** with en v1 and v2 published, both `en` and `ar` returned 500. No screen removes a version. No test covers it. Doc: contract §5.1, §7.5 and `sync-contract.md:224`. | After any notice update, every new phone fails at the consent step until a database fix. The re-consent the contract promises never happens. | `.limit(1)` with `.scalars().first()`. Send the latest version. Store the real version on withdrawal. Add a test with two versions. Mobile note. | S |
| MOB-2 | Mobile | High | C | A revoked old phone works again once a new phone binds; its events are stored under the new phone (SEC-4) | The token has no device claim. `modules/sync/routes.py:108-120` accepts any active device of the employee. The reset (`modules/sync/service.py:1049-1065`, `modules/org/service.py:2005-2031`) doesn't revoke sessions. **Probe:** old phone 200 → 403 after the reset → 200 after the new phone bound; its upload was ACCEPTED with the new `device_id`, and its refresh returned 200. Doc: doc 14 §1 "device-bound refresh tokens"; contract §10 scenario 8. | Two phones upload for one worker, possibly with conflicting entries and exits. A lost or stolen phone keeps access for up to 90 days. This defeats the one-phone rule against buddy-punching. | On reset, revoke the employee's mobile sessions. Store the device id in the session and the token, and refuse others. Mobile note (no contract change). | S + M |
| REL-2 | Reliability | High | C | A failed backup or a dead worker alerts nobody between deploys | The backup health check is `pgrep crond` (`docker-compose.vps.yml:208-212`). `status.json` is read only by `infra/smoke-test.sh:186-200` at deploy time. The worker's unhealthy state (`healthcheck.py:58-65`) restarts or notifies nothing. `/health` and `/health/ready` (`api/health.py`) check the database only. Doc: doc 14 §7 promises alerting. PROJECT-STATUS item 15 covers backups only, not a dead worker. | If backups stop, or day close stops marking absences, nobody finds out for weeks. | Item 15 (a backup row in `scheduled_job_runs` plus an Admin alert after 26 h). An alert when any job's last success is stale. An external uptime monitor on `/health/ready`. A disk-space check. | M |
| REL-3 | Reliability | High | C | A failing job raises an alert a minute, forever; one bad worker-day blocks the country's day close | `_raise_failure_alert` passes no `ref_id` (`worker.py:110-118`), so `create_alert` doesn't deduplicate (`modules/notifications/service.py:35`). The loop retries every 60 s (`worker.py:484-495`), about 1,440 alerts a day. Retention deletes only resolved alerts (`modules/archive/repository.py:187-194`). Day close is one transaction per country (`modules/attendance/day_close.py:84-98`) and stops at the failed day (`worker.py:419-420`). After 31 days the stuck day is silently skipped. **Probe:** 3 passes gave 3 alerts; `last_covered_date` stayed on 1 Dec. | One bad record floods the Admin dashboard and stops absences being marked for every later day. Payroll then reads wrong days. | Deduplicate per job while an alert is open. Back off between retries. A savepoint per worker in day close, with one alert listing the failures. | S–M |
| PERF-1 | Performance | High | C | The yearly purge can't finish: five foreign keys to `mobile_event_logs` have no index | Unindexed: `site_visits` entry and exit, `tracking_gaps` disabled and enabled, `employee_last_position.last_event_id`. The delete is in `modules/archive/repository.py:139-178`. **Measured:** deleting 2 days (61 k events) took 702 s. The 15-minute timeout stops it after about 78 k events. EXPLAIN shows 5 sequential-scan triggers per row. | Location data can never be purged at pilot volume (see PRIV-5). No data is lost: a failed purge rolls back. | Add the 5 indexes (`CREATE INDEX CONCURRENTLY`). Purge in batches. | S |
| PERF-2 | Performance | High | C | The yearly archive builds the whole year in memory, on the event loop | `modules/archive/repository.py:57-95` and `modules/archive/service.py:84-117`. **Measured:** 84 k events gave a 450 MB peak (about 5.3 KB per event); 200 k gave +1.3 GB. A year at 500 workers is about 7.5 M events. No memory limit (`docker-compose.vps.yml:18-20`, 12 GB shared). Uses `datetime.now(UTC)` (`worker.py:241`). A failure is retried every minute (REL-3). | On 1 Jan 2028 (the first full year) the run would exhaust the shared server's memory, possibly taking Postgres or other modules with it, then loop. 2026's archive (1 Jan 2027) is small. | Stream the events (`yield_per`), gzip and encrypt in chunks or one file per month. Cap retries. Set a memory limit. | M |
| FE-4 | Frontend | High | C | The web never refreshes its token: users are signed out about hourly and lose unsaved work | Nothing in `web/src` calls `/auth/refresh`. The 401 handler (`web/src/context/AuthContext.tsx:59-68`) goes to `/login` with no return URL. `ACCESS_TOKEN_MINUTES=60` (`core/config.py:42`). Doc: doc 14 and DEC-83 (30-day web sessions); doc 10 §3.1 (return URL). | Every office user is signed out about once an hour, mid-form. | Refresh through the httpOnly cookie on 401, then retry once. Keep the return URL. | M |
| TEST-4 | Tests | High | C | Import rollback and the import error report are never tested | `modules/imports/service.py:3094` (`rollback_batch`) and `:3136` (`export_errors_xlsx`) are reached only by an Engineer 403 check (`tests/test_batch53b_grades_salary.py:349-350`). | Rollback is how a bad client import is undone. It is untested until the day it's needed, and golden rule 5 (imports never delete) isn't checked on that path. | A test that imports, rolls back and asserts what changed. A test that downloads the error report and checks its columns. | S–M |
| PRIV-11 | Privacy | High | C | The documents describe a different server; the server's country and the Saudi transfer basis are not recorded | DEC-55 (register l.58) says Azure UAE North + Central. `docs/legal/01-human-actions.md` #2 and `docs/legal/02-compliance-review.md` §3.1 plan a separate Saudi stack (ADR-009); row 10 says "Needs decision". DEC-74 (one server) and DEC-84 (the client's VPS) replaced this, but the legal docs were not updated. Doc 14 and runbooks 03 and 10 also say Azure. | Saudi workers' data may be stored abroad without a recorded legal basis. The client's compliance sign-off would rest on wrong documents. | Owner and counsel: record the server's country and the hosting provider's data-processing terms, and decide the Saudi transfer basis. Update the legal docs, DEC-55, ADR-009, doc 14 and the runbooks. Not legal advice. | S (docs) + decision |
| DOC-1 | Docs | High (adj ← Critical) | C | Runbooks 05 and 10 describe an archive that doesn't exist; the purge is ticked by default with no 13-month guard | Runbook 10:12-15 says the package holds tracking gaps and every event field; runbook 05:13-36 says archive, then "Purge Live Records". Code: the payload is events and visits only (`modules/archive/service.py:88-97`). Event rows leave out the mock flag, sequence number, device clock, server time, raw payload and job and accommodation ids (`repository.py:79-92`). The purge deletes tracking gaps (`:139-145`). `purgeLiveEvents` starts true (`web/src/features/admin/ArchiveSettings.tsx:41`), with no confirm, and the API default is True (`modules/archive/schemas.py:35-38`). The only guard is "not a future year" (`service.py:73-79`). DEC-38 keeps 13 months live, with the purge manual pending counsel. | In January 2027 the dialog defaults to 2026, which is all the pilot data. An Admin following runbook 05 deletes less than 13 months of data; tracking gaps and several event fields are in no archive. | Untick by default and confirm. Refuse a year less than 13 months old. Archive the gaps and the missing fields. Rewrite runbooks 05 and 10. | S (docs) + M (code) |

### Medium

| ID | Area | Title | Evidence | Impact | Fix | Effort |
|---|---|---|---|---|---|---|
| DATA-1 | Data | Approve plus a re-run of the same month deletes the approved run (verified; ← High) | `approve_run` reads without a lock (`modules/payroll/service.py:2210`). `delete_draft_run` deletes `WHERE id` only (`modules/payroll/repository.py:268-274`). **Probe:** the approved run was gone, 607 days stayed locked, a new draft sat in the locked month, and the month-end reports hit a foreign key error. | Rare: two Admins, or the auto-draft job, inside a few seconds. Severe when it happens. | A per-country-month advisory lock in generate, approve and cancel. Delete only `status='DRAFT'` with a row-count check. | S |
| DATA-2 | Data | Nothing in the database enforces one run per country and month (DEC-79) (verified; ← High) | `modules/payroll/models.py:206-208` has a plain index only. **Probe:** two concurrent drafts for AE October both got run_no 6, and both were approved. The web Generate button deduplicates (`modules/payroll/api.py:93`), but `POST /payroll/runs` and the auto-draft job (`service.py:3059-3070`) don't. | The month can be paid twice and its cost counted twice. | A partial unique index on `(country, period_start) WHERE status IN ('DRAFT','APPROVED')`, created concurrently after checking live data. Map it to 409. | S |
| DATA-6 | Data | Two approvals of the same draft both succeed (verifier, new) | `session.get` with no lock. Each approval publishes `PayrollRunApproved`. | Month-end reports and audit entries are doubled. | `with_for_update` in approve. | S |
| DATA-3 | Data | Version checks are check-then-write, so two simultaneous saves lose one change | No `version_id_col`, no `WHERE version`, no `FOR UPDATE`: `modules/org/service.py:431,488,1747,1823`; `modules/jobs/service.py:811,875,1658,1718`; `modules/identity/service.py:384,413`; `modules/settings/service.py:505`. Not probed. | Limited: the last save wins. Sequential edits still get 409. | `version_id_col`, with StaleDataError mapped to 409. | M |
| DATA-4 | Data | Event dedupe and recalculation are check-then-insert | `modules/events/service.py:52-57`; `modules/attendance/service.py:330-351`; day close runs one transaction per country. Not probed. | No corruption (the unique indexes hold). A parallel retry gets a 500, then DUPLICATE. | `ON CONFLICT DO NOTHING`. An advisory lock per employee-day. | S |
| DATA-5 | Data | A recalculation after approval moves the locked day's current calculation | `modules/attendance/service.py:103-105` only sets the reason to POST_FINALIZATION, then writes a new calculation and moves `current_calculation_id` (`:353-365, :461-467`). Late events and day close can reach a locked day. Doc: doc 05 doesn't mention POST_FINALIZATION. | Pay is safe (it is a snapshot). Attendance screens and reports for an approved month can differ from what was paid. Golden rule 4 and DEC-45. | Store the new calculation without making it current. | S |
| PAY-4 | Payroll | A salary row dated mid-month pays the whole month at the new salary (owner) | The row in force on the last day is used (`modules/payroll/repository.py:433-459`). `POST /employees/{id}/salary` accepts any date (`api/salary.py:56`), and so does the form (`web/src/routes/SalaryStructures.tsx:872`). **Probe:** 3,000 dated 15 Sep was paid for all of September. Doc: DEC-06 says changes apply from the next payroll month. | A rise dated mid-month is paid for the whole month. | Accept the 1st only, or apply from the next month. Refuse dates inside an approved month. | S |
| PAY-5 | Payroll | "Gross pay" is already net of deductions, so gross = net everywhere (owner) | `rules/payroll/formulas.py:103-119`; `modules/payroll/service.py:1670` sets `net_pay = gross_pay`. **Probe:** expected 2,725 / 2,645; got 2,645 / 2,645. Shown in `web/src/routes/Payroll.tsx:1745-1771`, the run cards, the payroll report (`modules/reports/registry.py:259-263`) and the phone payslip. Doc: BR-PY-04, BR-PY-09, DEC-30, doc 06 §3. | Payslips and reports show the wrong gross. Staff cost uses the after-deduction figure, unlike doc 06. | Store the real gross and net. Decide the staff-cost basis and correct doc 06. Mobile note. | S |
| PAY-7 | Payroll | Absences are not capped like unpaid leave; long-day workers lose more than a day per day (owner) | Unpaid leave is capped at 208 h (DEC-80); absences are not (`modules/payroll/service.py:1613,1650`). **Probe** (12 h standard, basic 2,080): absent all month → 3,000.00 deducted, more than the basic. One missed 12 h day = 120.00, against 1/26 of the basic = 80.00. The client sheet has 15 workers on 12 h and 5 on 10 h. | Long-day workers are over-deducted. | Owner decision on DEC-30 and DEC-80. | S |
| PAY-8 | Payroll | When the plan is longer than the standard hours, a short day is deducted and its overtime paid at once (owner) | Shortfall is measured against the plan, overtime against the standard (`rules/attendance/engine.py:195,242`). **Probe:** driver plan 720, standard 8 h, worked 645 → shortfall 75 and OT1 165. Demo drivers have a 12 h standard, so they aren't affected. Ramadan hours may trigger it. | Contradictory pay lines for drivers and long plans. | Owner decision, e.g. deduct only below `min(plan, standard)`. | S |
| CODE-1 | Code | Attendance threshold settings never read (PAY-6) (verified; ← High) | `rules/attendance/engine.py:38-40` defaults (grace 10, gap 15, transit 90). The inputs are built at `modules/attendance/service.py:311-330` without them. `min_visit_minutes` is a function default. Standard hours are a literal 8.0 in 6 places (`modules/attendance/service.py:109`, `modules/payroll/service.py:1019,1491`, `modules/sync/day_plans.py`, `modules/sync/listeners.py:488`, `modules/sync/schemas.py:144`). DEC-75's grace reads `calc.grace_minutes`. **Probe:** an SA setting of 20 still stored 10. Doc: doc 16 §2.2-2.3; time-and-money rule "never constants in code". | Changing the grace (client question C5), the gap or transit limits or the standard hours saves but does nothing. Today the defaults equal the code values. | Read them per country and date in `recalculate_day`. Snapshot them in the input hash. One helper for standard hours. | M |
| CODE-2 | Code | `default_weekly_off_day` never read; a blank weekly off is handled four ways (verified; ← High) | Blank weekly off is stored by the import (`modules/imports/service.py:2282`, even though the template says "Blank = company default") and on creation (`modules/org/service.py:397`). Attendance gives no off day (`modules/attendance/service.py:175-181`). Day close and roster give no off day (`day_close.py:88`, `materialise.py:339`). Payroll uses the country list (`modules/payroll/service.py:1621-1623`). The phone gets "FRIDAY" (`modules/sync/service.py:613`, `modules/sync/listeners.py:542`, `modules/sync/day_plans.py:165`). The exports say Sunday and "Company Default". No demo worker has a blank weekly off. | A worker imported with a blank weekly off gets no OT2 on their day off, and the phone shows Friday, which is wrong for the UAE. | One resolver, or fill in the default at import and creation. | M |
| CODE-4 | Code | Seven mobile, event and scheduling settings are hard-coded | `event_future_tolerance_s` (`modules/events/service.py:72`); `event_max_age_days` (`:83`); `max_location_accuracy_m` and `clock_skew_tolerance_s` (`modules/events/enrichment.py:37-38`); `schedule_sync_window_days` (`modules/sync/routes.py:297`); `geofence_circle_radius_m`, which is sent to the phone while circles use +300 m (`modules/sync/service.py:678,832`, `modules/sync/listeners.py:170,254,439,564,602`; contract `sync-contract.md:618`); `pending_visit_reminder_hours` (`modules/attendance/pending_visits.py:355-399`); `reassignment_min_notice_days` (`modules/scheduling/service.py:3278,4143,4530`). (Merges MOB-13.) | Editable settings that change nothing. The circle size can change which entries and exits a phone records. | Read each for the right country and date, or retire the key. | S |
| CODE-5 | Code | Gratuity, leave-salary and planned-workday settings have no effect (PAY-11 part) | `gratuity_days_per_year` and `leave_salary_divisor` are hard-coded as 30 and 12 (`rules/payroll/formulas.py:47-58`). `planned_workday_hours` is never read (`rules/jobs/day_split.py:10,37`). | Admin pay settings that look real but drive nothing. | Wire them up, or mark them "not used" in doc 16 and in Settings. | S |
| CODE-6 | Code | The currency setting is used by the payroll run only | Run: `modules/payroll/service.py:1391-1397`. Phone payslip: `currency_for(run.country)` (`:2319`). Schema default "AED" (`modules/payroll/schemas.py:364`). Web: `web/src/features/format/money.ts:9`. | Changing a country's currency shows one currency on the web and another on the phone. | One resolver. The payslip reads the run's stored currency. | S |
| CODE-7 | Code | Leave Management "Download template" always fails | `web/src/routes/LeaveManagement.tsx:364` requests `/leave-requests/template`. The route is `/template.xlsx` (`api/scheduling.py:450`), so the request matches `/{leave_id}` and gets a 422. | A broken button. | Use the `.xlsx` path. | S |
| CODE-8 | Code | Routes contain SQL and business rules | `api/dashboard.py:74-262` (late arrivals `:186-188`, a UTC date `:167`, default-country "today" `:81`); `api/attendance.py` (25 queries); `api/live.py` (22); `api/time_rules.py` (raw SQL `:415`); `api/settings.py:543-604` (raw DELETEs); setting validation in two places (`api/settings.py:202-211`, `modules/imports/service.py:189-198`). Doc: `.agents/rules/architecture.md` rule 6. | Harder to test. Rules drift (e.g. Saudi counts use the UAE date for an hour a day). | Move into services, with one setting validator. | M |
| CODE-9 | Code | 94 imports of other modules' internals | 19 use names the target doesn't export, e.g. `api/settings.py:28` → `payroll.locks`; `modules/imports/service.py:68,72` → `payroll.locks`, `scheduling.materialise`; `api/employees.py:68` → `payroll.service.COUNTRY_MOVE_SALARY_SOURCE`; `worker.py:34,36,41`. import-linter checks only the layer order. Doc: architecture rule. | Module boundaries erode, and changes break callers unexpectedly. | Export from each `__init__`, and add an AST boundary check to CI. | M |
| MOB-1 | Mobile | The snapshot cursor can sit below the sync floor, so a phone is told to resync forever (verified; ← High) | The snapshot cursor is the worker's own max change id, 0 if none (`modules/sync/service.py:567-571`). The floor is company-wide (`modules/archive/service.py:271-273`). `get_changes` returns `resync_required` (`:883-891`). **Probe:** cursor 0 and `resync_required` three times in a row. It heals on the worker's next change. Doc: contract §7.2 and §10 scenario 5. | From about 60 days after the first data (around Feb 2027), workers idle or on leave for 60+ days pull a full snapshot on every sync. That costs battery and data. | Snapshot and heartbeat cursor = `max(own, floor)`. Mobile note. | S |
| MOB-4 | Mobile | Consent recorded without checking the version | `modules/sync/service.py:440-475` accepts any version; 999 was stored. (Merges with MOB-3's version fix.) | The server can't prove which notice a worker accepted. | Validate against the published versions. | S |
| MOB-5 | Mobile | An event timestamp without a time zone crashes the whole batch with a 500, forever | `modules/events/schemas.py:33` accepts naive datetimes; `modules/events/service.py:203` raises a TypeError. **Probe:** `"2026-12-14T13:09:09"` → 500. | The app retries on 5xx, so one such event blocks the phone's outbox for good. | `AwareDatetime` (or assume UTC) for both time fields. | S |
| MOB-6 | Mobile | One malformed event rejects the whole batch with 422; `INVALID_SCHEMA` per event is never sent | `modules/events/schemas.py:30-48` validates every item; `RejectReason.INVALID_SCHEMA` is unused. **Probe:** an unknown `event_type` → 422 for the whole batch. Doc: contract §8.2 vs §11. | Up to 199 good events are stuck or dropped. | Parse items one by one and reject only the bad ones. | M |
| MOB-7 | Mobile | A phone clock more than 5 minutes fast loses its events (owner) | `modules/events/service.py:203` compares with the server clock, not `device_clock_utc`. **Probe:** +10 min → every event REJECTED `TIMESTAMP_IN_FUTURE`, and the app deletes them. +3 min → accepted with `CLOCK_SKEW`. This is documented behaviour. | A worker with a manually set clock loses a day of attendance evidence. | Owner decision: correct by the reported clock difference and flag `CLOCK_SKEW`. | S–M |
| MOB-8 | Mobile | `GET /mobile/me/payroll` skips the mobile guards (SEC-10) | Uses `get_current_user_any_role` (`modules/payroll/api.py:187-195`). **Probe:** 200 while a password change is required; 200 on a revoked phone; `ACCOUNT_INACTIVE` where other routes say `ACCOUNT_DISABLED`. Doc: contract §4.1, §11. | Payslips are readable on the shared default password and on revoked phones. | Use the mobile auth context. Mobile note. | S |
| SEC-2 | Security | Planner writes have no scope check (verified; ← High; owner may keep High) | `modules/scheduling/service.py:335, 880, 987, 1778, 2104, 2904` take no scope. Routes are at `api/scheduling.py:163-290, 317-395`. The Excel import is scoped (`modules/scheduling/assignments_io.py:206,246`). **Probe:** an Engineer and a Superintendent got 201/200 creating and changing scheduled work, standing assignments and shifts on sites they can't view. An empty template save removed 35 and 17 future shifts. Doc: doc 02 "CRUD scope". | A hand-made request can change or wipe any site's plan in either country, which drives present/absent, day plans and deductions. The screens don't show those sites. | Resolve AccessScope in every planner write: 404 outside scope, `OUT_OF_SCOPE` for workers. Tests. | M |
| SEC-3 | Security | Engineers can change boundaries and occurrences outside their scope | `api/jobs.py:758-807` (boundary, copy-boundary, copy-boundary-to) and `:1210-1224` (occurrence) pass no user. **Probe:** an Engineer on a site where GET returns 404 got 200 on `PUT /worksites/{id}/boundary`, with the site detail in the response. Doc: doc 02 (404 out of scope); DEC-61 is silent. | The geofence decides on-site time, so attendance and pay. It also leaks the site detail. | Check `can_view_worksite` on every target and source. Owner to confirm boundary editing is scoped. | S |
| SEC-5 | Security | With the shared default password, a colleague can take over an account that hasn't signed in yet (owner, DEC-74) | Same hash for every new, imported or reset account (`modules/identity/default_password.py:62-75,86`). The first phone to sign in is bound, then can change the password. The same works on the web for staff still on the default. Tally IDs are not secret. | During onboarding, a worker can sign in as a colleague, send their location and read their payslip. | Owner: onboard in batches, shorten `default_password_max_days`, have an Admin approve the first binding, or give the Admin a "never signed in" list. | S–M |
| SEC-6 | Security | Alerts addressed to a role are visible to, and resolvable by, everyone with that role | `modules/notifications/service.py:146-158` and `resolve_alert` `:76-81`. Affected: COVER_NEEDED, TRACKING_INTERRUPTED, NO_ACTIVITY and PENDING_VISIT with `target_role="SUPERVISOR"`. **Probe:** a supervisor saw 2 alerts about workers outside their scope. Doc: DEC-57. | Supervisors see other crews' leave, tracking and absence alerts in both countries. One can resolve them before the right supervisor sees them. | When an alert names an employee, require that employee to be in scope. | S |
| SEC-7 | Security | Formula injection in CSV report exports and the employee and worksite Excel exports | `modules/reports/formatters/csv_formatter.py:24-35` writes `=HYPERLINK(...)` unchanged. Supervisor comments flow into the daily-attendance `comments` column (`handlers/daily_attendance.py:136`). xlsxwriter `.write()` in `api/employees.py:251-264` and `api/jobs.py` ~254-262 stores formulas. **Probe:** an `<f>` element was present. The report xlsx formatter is safe. | A planted formula runs on the Admin's PC when the file is opened. | Prefix `= + - @ \t \r` with `'` in CSV. `strings_to_formulas: False` or `write_string` in xlsx. | S |
| SEC-9 | Security | Access tokens stay valid up to 60 minutes after logout, a reset, a device reset or a role change (verifier rated Medium; ← Low) | The JWT has only sub, role, employee and timestamps (`modules/identity/service.py:190-202`). `get_authenticated_user` (`modules/identity/dependencies.py:78-120`) checks the user only. Deactivation is caught. | Logout and resets are not immediate. | A session-id or password-version claim, checked; or a 15-minute token. | S–M |
| REL-4 | Reliability | Failed jobs and 500 errors write SQL parameters (personal data) to logs and alert text | **Probe:** the `job_failed` log and the alert held `[parameters: ('… NAME-12345 salary 9999',)]`. Sources: `worker.py:101,114,117` (`str(exc)`); no `hide_parameters` (`core/db.py:19-25`); `core/errors.py:106-119`; `core/logging.py:7-24` filters keys only. | Names, salaries or coordinates in Docker logs, against the project's no-personal-data-in-logs rule. | `hide_parameters=True` on both engines. Short job errors. Log each 500 once with a request id. | S |
| REL-5 | Reliability | The yearly archive retries every minute on failure (see PERF-2) | `worker.py:237-257`. | A memory failure becomes a loop. | Cap retries (with PERF-2). | S |
| REL-6 | Reliability | A deploy can silently move the server back to an older commit | `infra/deploy/deploy.sh:178-181` checks only that the commit is on main. `.github/workflows/deploy-staging.yml:13-25` deploys on each CI completion, which can finish out of order. | A fix, payroll included, can be undone unnoticed. | Refuse a commit older than HEAD unless it's an explicit rollback. | S |
| REL-7 | Reliability | After a database restart the Live Map loses updates from the other API process | `modules/events/live_publisher.py:224-230` never reconnects LISTEN. The second process reaches the map only via NOTIFY (`enrichment.py:296-299`). The web stays LIVE (`web/src/routes/LiveMap.tsx:179-215`). Not probed. | About half the position updates stop showing while the map says LIVE. | Reconnect on close, or refetch every 60 s. | S |
| PERF-3 | Performance | Every phone upload writes a new attendance calculation version, and each recalculation reloads all earlier ones (verified; ← High) | `modules/attendance/service.py:227, 345-356`. The demo has at most 2 versions per record. A phone uploading per event made 121 versions (279 KB) for one worker-day in a synthetic probe. | 9–40 GB a year if the app uploads often. This depends on the app's upload rate (to investigate). | Skip a version when only new pings arrive. Don't load old versions. | M |
| PERF-4 | Performance | Every event is inserted then updated; 4 of 6 event indexes are unused; doc 14 underestimates storage about 4.5× | Measured on the scaled copy: 1.2 KB per row, about 9 GB a year of events (doc 14 says 5–6 GB). | Disk and backup growth beyond plan. | Write enriched fields on insert. Drop the unused indexes. Correct doc 14. | M |
| PERF-5 | Performance | `/payroll/runs/{id}/issues` loads the whole month's calculations: 2.7 s | Measured. | A slow issues panel. | Aggregate in SQL. | S |
| PERF-6 | Performance | `/devices` makes one query per device: 788 ms, 502 queries | Measured. | Slow at 500 workers. | Eager-load. | S |
| PERF-7 | Performance | `/events` without an employee scans the whole event table | 808 ms now, about 3.5 s at a year. | Slow and heavy. | Require an employee or a time index. | S |
| PERF-8 | Performance | Lists with no maximum or no paging; four web pages cut the employee list below pilot size | `/audit-logs` returned 8.6 MB; `/generated-reports` returns 3,160–4,345 rows; open alerts pile up; four pages ask for 200–500 employees while the scaled copy has 508. | Pages silently miss workers at pilot size. | Paging with a max. Raise or remove the web caps. | M |
| PRIV-3 | Privacy | Tracking accepted without consent on record (verified; ← High) | `modules/org/models.py:108` defaults to ACCEPTED (8 demo workers are ACCEPTED with no record). Only WITHDRAWN is refused (`modules/sync/routes.py:340`). | The server can't show that a worker consented. Withdrawal still works. | Default to PENDING. Refuse uploads until consent is recorded. Mobile note. | M |
| PRIV-5 | Privacy | Location data is never deleted in practice: the purge fails, and archives and last positions are kept forever (verified; ← High) | `employee_last_position_last_event_id_fkey` is ON DELETE RESTRICT and the purge doesn't clear it: any year holding a leaver's last position aborts. Events are purged by UTC year, visits and gaps by local date, so the RESTRICT also aborts near 1 Jan. The daily job archives with `purge_live_events=False` (`worker.py:250`). | No deletion falls due during the pilot (first in 2028), but retention can't be met as built. Retention is still "Needs decision" (`docs/legal/02`). | Clear or repoint the last position. Purge by one consistent date. Batch it (with PERF-1). | M |
| PRIV-6 | Privacy | The data export (DSAR) leaves out most of the person's data (owner) (verified; ← High) | `modules/archive/dsar.py` writes profile, consent, documents, attendance and payroll only. Missing: 4,540 location events, 216 visits, last position, device, salary structure, schedule and 336 audit rows for one demo worker. | An access request can't be answered in full (Saudi PDPL is in force). | Owner and counsel decide the scope, then extend the export. | M |
| PRIV-7 | Privacy | Anonymisation leaves the person identifiable and can run on an active worker (verified; ← High) | `anonymise_employee` changes name, phone and email and deletes documents. The Tally ID, account, device, salary, 3,519 positions and alerts stay. With `employee_ids` the 2-year check is skipped (`modules/archive/service.py:315-320`), but only via the API; the UI sends the bulk request. | "Delete on request" doesn't delete. | Anonymise or delete every table in the inventory. Refuse active workers. | M |
| PRIV-8 | Privacy | Many views of location are not logged | `/events` and the attendance timeline return coordinates with no log row (61 calls, 0 rows). The access log has no viewer and no retention. Audit rows carry no IP. Doc: the notice says "every access is logged". | The notice's promise isn't kept. | Log those reads. Add a viewer. | S–M |
| PRIV-9 | Privacy | `/events` returns positions from a day outside the caller's scope | `api/attendance.py:534-540` widens the day by ±4 h in UTC. **Probe:** a planted next-day 06:00 point came back to a supervisor whose trail for that day returns 403. | A small location leak. | Clip to the scoped local day. | S |
| PRIV-10 | Privacy | Report files, import rows, open alerts, devices and sessions are never deleted | 4,345 generated reports and 78 exports in the demo. `docs/legal/04` sets periods for most of them. | Retention not met. | Add them to the retention job. | M |
| PRIV-12 | Privacy | Nothing on the server limits tracking to working time | Events are accepted at any hour; the contract has no end-of-day stop; coordinates are stored at about 0.1 m precision. | Minimisation gap (PDPL). | Owner: tracking window and precision. Mobile note. | M |
| FE-1 | Frontend | Attendance drawer Approve/Reject shown to Supervisors (403), hidden from Superintendents (verified; ← High) | `web/src/features/attendance/AttendanceDetailDrawer.tsx:81` (panel `:541-596`): S, E, A. The API (`api/attendance.py:372`) allows A, E and Superintendent. Superintendents can still decide from Approvals (`web/src/routes/Approvals.tsx:99`). Doc: doc 10 §3.6 vs doc 02. | Supervisors get errors; Superintendents must use another page. | Gate on A, E and Superintendent. | S |
| FE-3 | Frontend | Failed loads show as empty data (verified; ← High) | `web/src/api/apiCache.ts:192-194` returns `null` on failure. Approvals (l.149) and Employees keep their empty state. `web/src/routes/Boundaries.tsx:233` ignores `!res.ok`. **Seen:** a 403 showed as "Pending (0)" and "100% Done". This is the 19 Nov M4 back through the cache. | A server error reads as "nothing to review" on a first, uncached load. | Return the error from `loadAll`. Show a banner with Retry. | M |
| FE-5 | Frontend | Employee page requests salaries for non-Admins; the 403 text is a Python dict | `web/src/routes/EmployeeDetail.tsx:426`: a 403 on every visit for E, S and V. The detail reads `"{'code': 'FORBIDDEN', ...}"`. Doc: doc 10 "Compensation (Admin, Engineer-read)" vs DEC-47. | Noise and an unreadable error. | Fetch for Admin only. Fix the error formatting. | S |
| FE-6 | Frontend | Worksite pages request salary revisions for Superintendents and Supervisors | `web/src/routes/Worksites.tsx:189`, `web/src/routes/WorksiteDetail.tsx:298` → 403. | Console errors. Possibly missing figures. | Gate by role. | S |
| FE-7 | Frontend | Posting an attendance comment fails silently; three drawer inputs have no labels | `AttendanceDetailDrawer.tsx:120-145`; the inputs around `:570-640`. | Lost comments; accessibility. | Show the error. Add labels. | S |
| FE-8 | Frontend | The menu hides pages the API and docs allow | `web/src/nav.ts`: Settings only for A and E (DEC-67: everyone reads it); Documents only for A (`/documents/expiring` is open to all web roles). Doc: the doc 10 §2 navigation table disagrees with doc 02 in four places. | Roles can't find pages they're allowed. | Align the menu with the API and fix doc 10. | S |
| FE-9 | Frontend | Admin-only controls and raw errors on pages other roles can open by URL | "Check & Raise Alerts" shown to all (`web/src/routes/Documents.tsx:162`). `/salary-structures` and `/devices` show "Failed to fetch…" to a Supervisor. | Confusing errors. | A role guard per route. | S–M |
| TEST-1 | Tests | No test sends a malformed, expired or wrong-signature token, or a revoked device (verified; ← High) | `modules/identity/dependencies.py:93-110` and `modules/sync/routes.py` `get_mobile_auth_context` branches never run. No test mentions `INVALID_TOKEN` or `DEVICE_NOT_ACTIVE`. The refresh-token family is tested at service level. | A refactor could drop a check unnoticed. | One parametrised test file for both auth dependencies. | S |
| TEST-2 | Tests | `/auth/refresh`, `/auth/logout` and `/mobile/auth/refresh` have no HTTP test (verified; ← High) | `api/auth.py:115,150` never run, including the cookie flags. The service is tested. | The cookie flags and worker refusal on refresh are unguarded. | API tests. | S |
| TEST-3 | Tests | No route-inventory test; several guarded routes never run (verified; ← High; corrected) | No test walks `app.routes`. Never called over HTTP: `/audit-logs`, `/attendance/recalculate`, `/events`, `/employees/bulk-update`, grade-change, `/retention/anonymise`. (`/payroll/records` and `/my-records` are tested.) The verifier's walk found every non-public route authenticated. | No regression guard for new routes. | An inventory test with a public allow-list. Role tests for the listed routes. | M |
| TEST-5 | Tests | Several payroll and salary service paths are untested | `create_salary_revision` (`modules/payroll/service.py:411`, 0 %); future salary updates `:678-733`; `parse_salary_revision_file` `:2825-2902`; repository `:71, :96, :561`. The pure rules are at 98.9–100 %. | A salary revision bug would change pay unnoticed. | Tests for revisions and future-dated updates. | M |
| TEST-6 | Tests | 26 of 101 test files fail when run alone | `pytest tests/test_clock.py` → mapper error `'ImportBatch'`. The cause is the conftest at `tests/conftest.py:253-256`. `test_zz_…` is named to run last. Every test needs Postgres. | `-k`, single files and parallel runs break. | Import `fw.main` and `configure_mappers()` in conftest. Add a DB marker. | S |
| TEST-7 | Tests | A salary test fails on the last evening of each month | `tests/test_import_and_salary.py:352` uses `date.today()`, but the server uses Dubai time (`modules/payroll/service.py:513`). It fails 20:00–24:00 UTC on a month's last day in CI. | Random red builds near month end. | A frozen clock. Ban `date.today()` in tests. | S |
| TEST-8 | Tests | CI doesn't check the lockfile; a manual staging deploy skips CI; the migration check never upgrades back | `.github/workflows/ci.yml:44,114` run plain `uv sync`. `.github/workflows/deploy-staging.yml:7-8,18,33` dispatch without CI. `ci.yml:116-132` does `downgrade -1` only. | A stale lockfile, or a commit with failing CI, can reach the client's server. | `uv sync --locked`. The dispatch checks CI. Re-upgrade after the downgrade. | S |
| TEST-9 | Tests | Deprecated Node 20 actions; CI has no permissions, timeouts or concurrency | Every job warns about `checkout@v4`, `setup-node@v4`, `setup-uv@v3`, `pnpm/action-setup@v4` (`ci.yml:32,35,…,215`; `deploy-production.yml:67`). Cache restore gives 400 warnings. | CI may break when GitHub removes Node 20. | Upgrade and pin by SHA. Add `permissions`, timeouts and concurrency. | S |
| TEST-10 | Tests | actionlint isn't in CI; the docs promise update PRs and an image build that don't exist | No actionlint in CI or `check.sh`. `docs/15-dev-process.md:73` (monthly update PRs: there is no dependabot) and `:51` (build images on merge: none; the first build is in `deploy.sh`). | A broken Dockerfile is first found during a deploy to the client's server. | actionlint, dependabot and a `docker build` step. Fix doc 15. | S |
| TEST-11 | Tests | The scheduler failure path, app startup and the live-map listener are never run | `worker.py:99-104, 488-495, 502-514`; `main.py:44-86`; `modules/events/live_publisher.py` at 50 %; `core/errors.py:106`. | REL-3 and REL-7 went unnoticed. | Tests for a failing job, the lifespan, NOTIFY and the 500 handler. | M |
| TEST-12 | Tests | The log redaction filter and the anonymisation route are untested | `core/logging.py` at 31 %; `modules/archive/service.py:306` at 17/29 lines; the anonymisation route never runs; `verify_archive` at 34/52. | Redaction or anonymisation could silently break. | Unit and API tests. | S |
| DOC-2 | Docs | Runbook 03's incident SQL fails on the real schema (verified; ← High) | `docs/runbooks/03-…:49` uses `user_sessions.is_revoked` (the column is `revoked_at`); `:68` uses `audit_logs.client_ip` (it is `ip`); `:39` names a `ROGUE_DEVICE` alert type that doesn't exist. There is no psql access path for the rootless server. | During an incident the steps fail (loudly). | Correct the SQL. Add the `compose exec db psql` line. Point to JWT_SECRET rotation (runbook 11 §7.3). | S |
| DOC-3 | Docs | Runbook 10's archive and retention API section has the wrong paths, body and file name | `{year}` vs `{archive_id}`; `/admin/retention/purge` vs `/run`; wrong body keys, silently ignored (`modules/archive/schemas.py:51-58`); file `fwt_archive_{year}_{ts}.enc` (`service.py:108`). | Commands fail or do nothing. | Fix the runbook. | S |
| DOC-5 | Docs | Runbook 04's sync diagnostics and recovery don't work | `mobile_event_logs.created_at` doesn't exist; REJECTED events are never stored; resetting `last_acked_cursor` replays nothing (`modules/sync/routes.py:303`); there is no "activation code" (the real step is Devices › Reset); failure modes are stale. | Support can't diagnose phones. | Rewrite runbook 04. | S |
| DOC-6 | Docs | Runbook 11 §4's manual rollback reads a file that the scripted deploy doesn't write | `:389` reads `/tmp/fwt-previous-commit`; `deploy.sh` keeps `.deploy/last-ok` (`:69-80,187-192`). | A manual rollback fails. | Read `.deploy/last-ok`. | S |
| DOC-7 | Docs | Runbook 09 says to sign in as ADMIN001 on a fresh database, but no migration creates it | `09:82`. The real step is `backend/tools/admin_account.py create`. The `render.yaml:83` comment about the migrator URL fallback is false. | A fresh setup stalls. | Add the step. Fix the comment. | S |
| DOC-8 | Docs | Doc 08 lists routes that don't exist and misses real ones | Listed but missing: `DELETE /employees/{id}`, `PATCH /employees/{id}/documents`, group, zone and accommodation deletes, `GET /worksites/{id}/job-items`, `PATCH /standing-assignments`, `PATCH /leave-requests`. Not listed: 6 real routes. `template.xlsx` is Admin-only in the code. `/payroll/my-records` refuses worker tokens. | The API reference misleads. | Regenerate Appendix A from the routes. | S |
| DOC-9 | Docs | Runbooks 05 and 10 use wrong UI labels | E.g. "Admin Settings" (really Settings › Archive & Retention), "Run Retention Purge" (really "Purge Sync Changes (>60d) & Alerts (>6mo)"), the DSAR sheet names (`web/src/features/admin/ArchiveSettings.tsx:240-375`, `modules/archive/dsar.py:88,126`). | Admins can't find the buttons. | Fix the labels. | S |

### Low

| ID | Area | Title | Evidence | Fix | Effort |
|---|---|---|---|---|---|
| SEC-8 | Security | Changing your own password leaves other sessions open | `AuthService.change_password`; `modules/sync/service.py:340-370`. Only an Admin reset revokes them. | Revoke the user's other sessions. | S |
| SEC-11 | Security | `GET /devices` shows every phone to Engineers and Superintendents | `modules/sync/web_routes.py:15-21`. Doc: doc 02 says no access; doc 08 says A, E, S. | Admin-only or scoped. Align the docs. | S |
| SEC-12 | Security | Refused access is not audited | `modules/identity/dependencies.py:123-134`. Doc: doc 02 and doc 14 §1 say it is. | Log 403s with a rate cap. | S |
| SEC-13 | Security | `APP_ENV` defaults to `local` (blank Admin login, dev secrets, localhost CORS) | `core/config.py:17`; `modules/identity/service.py:93-120`. The deploy files set it today. | Fail closed. | S |
| MOB-9 | Mobile | The leave-approved DAY_PLAN change differs from the snapshot | `modules/sync/listeners.py:476-501`: the holiday flags are false and null, the standard hours fixed at 8. Doc: contract §7.5. | Use the shared resolver. | S |
| MOB-10 | Mobile | `expires_in: 900`, but tokens live 3,600 s (SEC-14) | `modules/sync/routes.py:162,201` vs `core/config.py:42`. | One setting. Mobile note. | S |
| MOB-11 | Mobile | The contract's error-code table doesn't match the code | A non-employee token gets 403 FORBIDDEN, not `NO_EMPLOYEE_LINKED`. `TOKEN_EXPIRED` and `ACCOUNT_INACTIVE` are undocumented. `426 APP_VERSION_UNSUPPORTED` is never sent (`min_app_version` is "1.0.0", `service.py:404`). | Align the docs or the code. | S |
| MOB-12 | Mobile | `sync/ack` echoes the request cursor, not the stored one | `modules/sync/service.py:957-961`. | Return the stored cursor. | S |
| MOB-14 | Mobile | Mobile doc drift | `docs/mobile/README.md:5` says revision 1.3.0 (current is 1.5.0). `UNKNOWN_SITE` is set on plain OUTSIDE. `DAY_PLAN.standard_hours` is an integer (`modules/sync/day_plans.py:130`: 7.5 → 8). | Fix the docs. Send a decimal (mobile note). | S |
| PAY-9 | Payroll | The "short day pending review" issue lists days with 0 deductible minutes | `modules/payroll/service.py:2042` (shortfall > grace; ignores `shortfall_grace_applies`). | Use the deductible minutes. | S |
| PAY-10 | Payroll | Rounding: OT hours per day; rate before multiplying | `service.py:1609-1611`: 26 × 10 min pays 4.42 h, not 4.33. `formulas.py:44`: 264.40, not 264.42. | Sum the minutes, then round once. | S |
| PAY-11 | Payroll | The Generate dialog's paid-leave text is fixed | `web/src/routes/Payroll.tsx:1917` vs `paid_leave_types` (DEC-78). (The settings part is in CODE-5.) | Read the setting. | S |
| PAY-12 | Payroll | An absent day isn't always deducted in full | The 15-minute rounding applies to absences too: a 470-min plan deducts 465. Doc: DEC-75. | Skip the rounding for absences, or reword. | S |
| REL-8 | Reliability | Settings › System shows the wrong "due" time for day close | `api/scheduled_jobs.py:49` leaves out `day_close_delay_minutes` (the worker uses it, `worker.py:393`). | Pass the delays. | S |
| REL-9 | Reliability | Pending-visit detection ignores its country | `modules/attendance/pending_visits.py:61-64`: the AE run flags Saudi visits an hour early. | Filter by the country of the day. | S |
| REL-10 | Reliability | Backup script gaps | `infra/backup/backup.sh:83-89`: `status.json` is truncated before writing. `cp`/`mv` failures go unrecorded. A failed Sunday skips the weekly copy. `rclone sync` is a mirror. No free-space check. | Temp file plus `mv`, an EXIT trap, `rclone copy` with versions. | S |
| REL-11 | Reliability | Deploy and operations hygiene | No `lock_timeout` in migrations (`migrations/env.py:126-147`). The worker has no SIGTERM handler. `/health/ready` returns `str(exc)` (`api/health.py:88-95`). The worker ignores `LOG_LEVEL` (`worker.py:502`). Runbook 10 says 250 MB of logs; the config gives 100 MB. | Small fixes. | S |
| PERF-9 | Performance | Attendance list rows are about 6 KB each | 50 rows = 318 KB. | Trim the list schema. | S |
| PERF-10 | Performance | About 27 queries per recalculation, 5 of them the same settings read | Day close for 458 absences: 15.2 s, 12,368 queries. | Cache settings per run. | S |
| PERF-11 | Performance | The payroll draft decodes JSON it doesn't use | About 20 s, the same as the baseline. | Defer the column. | S |
| PRIV-13 | Privacy | Privacy documents drift from the code | Runbook 10 retention fields. The notice lists push and email providers that don't exist and omits Google. Runbook 03 roles have no names or contacts. | Fix the docs. | S |
| FE-2 | Frontend | "Recalculate Day" shown to Superintendents (verified; ← High) | `web/src/routes/Attendance.tsx:125`; the API is Admin-only (`api/attendance.py:466`). | Admin only. | S |
| FE-10 | Frontend | The Payroll page says Engineers can access it | `web/src/routes/Payroll.tsx:763` vs DEC-47. | Fix the text. | S |
| FE-11 | Frontend | No not-found page | `router.tsx` has no `notFoundComponent`. | Add one. | S |
| FE-12 | Frontend | System times in the viewer's clock, with numeric dates | 36 `toLocale*` calls. Doc: doc 10 §1. Already queue item 16. | Item 16. | S |
| TEST-13 | Tests | Tests that rely on sleeps and prints | `tests/test_scheduler_catch_up.py:146`, `tests/test_planner_scenarios.py:239,246`, teardown sleeps. | Events or barriers instead. | S |
| TEST-14 | Tests | Report handlers about 20 % covered; the web planner, countries feature and 401 handler untested; two modules never imported | `document_expiry`, `weekly_roster`, `pending_visits`, `staffing_gaps` handlers. `core/audit.py` and `modules/events/routes.py` are never imported. | Smoke tests. Remove the dead modules. | M |
| CODE-10 | Code | Dead code and duplicates; an unused grade-change endpoint that ignores DEC-68 future dates | E.g. `broadcast_state_change` (doc 13 §12 says `state` is pushed), `create_salary_revision`, supervisor-break lookup ×4. `POST /employees/{id}/grade-change` applies a future date at once (`modules/org/service.py:557-600`). Monthly hours are hard-coded as daily × 26 (`modules/payroll/service.py:1894`, `web/src/routes/Payroll.tsx:1216`). | Delete or merge. | S |
| CODE-11 | Code | About 21 endpoints with no caller | Including `POST /auth/refresh` (see FE-4), `POST /alerts/{id}/resolve` (no screen resolves alerts), `/occurrences/{id}/recommendations`. | Delete, or record why they stay. | S |
| CODE-12 | Code | Settings read but not documented | `day_plan_alarm_lead_minutes`, `sync_cursor_floor`. `get_setting` defaults to the UTC date (the open 1 Dec L1). | Doc 16. | S |
| DOC-10 | Docs | README, AGENTS and CLAUDE are stale | `CLAUDE.md:21` warns about `infra/docker-compose.yml`, which no longer exists. `README.md:23` lists two compose files; there are four. `AGENTS.md:6-9,31-32` still describe phases. | Update. | S |
| DOC-11 | Docs | Two project skills point at moved code | `add-module:9` (routers are now in `fw/api/__init__.py`). `add-synced-entity:6` (no `SyncEntityType` enum). | Update. | S |
| DOC-12 | Docs | Small stale details in runbooks 07–11 | E.g. `11:741` "switch not tested yet"; `09:132` `--workers 3` (it is 2); `07:30` "Reset database" (now "Clear Database"); runbook 08 has no row for the client's host. | Update. | S |
| DOC-13 | Docs | Doc 02 role matrix drift | Superintendents may comment on attendance in the code (`api/attendance.py:333`), but doc 02 says read-only. Doc 08 marks two public mobile routes "mobile". | Update. | S |

## 3. Endpoint and role table (area 1)

Generated from `fw.main.create_app().routes` (268 routes) by walking each route's dependencies. Each route's scope rule was read in the code. Every non-public route returned 401 to:
- no token;
- an `alg=none` token;
- a wrong-key token;
- an expired token.

Every web route returned 403 `WEB_ACCESS_NOT_ALLOWED` to a worker token. The full table is in Appendix A. Rows flagged anything other than OK:

| Flag | Routes | Finding |
|---|---|---|
| NO SCOPE CHECK | The planner writes (`/scheduled-work`, `/standing-assignments`, `/operational-planner/shifts`, `/base-planner/templates`, cancel, reorder, end, delete) | SEC-2 |
| NO SCOPE CHECK | `PUT /worksites/{id}/boundary`, copy-boundary, copy-boundary-to, `PATCH /occurrences/{id}` | SEC-3 |
| WEAKER THAN DOC | `GET /generated-reports`, `GET /generated-reports/{id}/download` | SEC-1 |
| WEAKER THAN DOC | `GET /alerts`, `POST /alerts/{id}/resolve` | SEC-6 |
| WEAKER THAN DOC | `GET /devices` | SEC-11 |
| WEAKER THAN DOC | `GET /mobile/me/payroll` | MOB-8 |
| WEAKER THAN DOC | `GET /employees/{id}/dsar-export` (pay) | PRIV-1 |
| To investigate | `/occurrences/{id}/recommendations`, `/job-items/{id}/recommendations` (every worker to every staff role) | §6 |

## 4. Payroll rule and test table (area 3)

43 rules checked, each with a worked example run through the real code (Appendix B):
- **OK:** 31;
- **WRONG or DOC DISAGREES:** the payroll findings above;
- **No test:** 12 rules.

**The 12 rules with no test:**
1. Gross ≠ net (PAY-5).
2. Per-day OT rounding (PAY-10).
3. The grace setting (CODE-1).
4. The gross floor at 0.
5. Holiday and weekly-off shortfall (PAY-1).
6. A plan longer than the standard hours (PAY-8).
7. A mid-month salary row (PAY-4).
8. A joiner (PAY-2).
9. A leaver (PAY-2).
10. Approving a stale draft (PAY-3).
11. The absence cap (PAY-7).
12. Missed days for 10 h and 12 h workers (PAY-7).

## 5. Code vs documents (summary)

Each line names the findings that hold the detail.

- **Decision register:**
  - DEC-55 and ADR-009 (Azure, a Saudi stack) are superseded by DEC-74 and DEC-84 but not updated (PRIV-11).
  - DEC-38: purge 13 months back (DOC-1).
  - DEC-47: pay is Admin only (PRIV-1, FE-5, FE-10).
  - DEC-57: scope (SEC-1, SEC-2, SEC-6).
  - DEC-06: salary changes from the next month (PAY-4).
  - DEC-75: absent days in full (PAY-12).
  - DEC-83: 30-day web sessions (FE-4).
- **Doc 14:**
  - device-bound tokens (MOB-2);
  - alerting (REL-2);
  - recovery point and point-in-time recovery (REL-1);
  - refused access audited (SEC-12);
  - event storage estimate (PERF-4).
- **Doc 06:** gross and net, and the staff-cost basis (PAY-5); joiners and leavers (PAY-2).
- **Doc 02** (role matrix):
  - devices (SEC-11);
  - Superintendent comments (DOC-13);
  - the drawer decision (FE-1).
- **Doc 10** (navigation table): FE-8, FE-1, FE-5.
- **Doc 16:** 17 settings stored and editable but never read (CODE-1, CODE-2, CODE-4, CODE-5, MOB-4); 2 read but undocumented (CODE-12).
- **Mobile contract:**
  - consent (MOB-3, MOB-4);
  - the resync loop (MOB-1);
  - the payroll guards (MOB-8);
  - per-event rejections (MOB-6);
  - the error table (MOB-11);
  - DAY_PLAN (MOB-9);
  - the geofence radius (CODE-4);
  - `expires_in` (MOB-10);
  - the README revision (MOB-14).
  - **No breaking change since 1.2.0.**
- **Runbooks:**
  - 02 and 10 §6-7 (REL-1);
  - 03 (DOC-2);
  - 04 (DOC-5);
  - 05 and 10 (DOC-1, DOC-3, DOC-9);
  - 09 (DOC-7);
  - 11 (DOC-6, DOC-12).
- **Process docs:**
  - doc 15 (TEST-10);
  - README, AGENTS and CLAUDE (DOC-10);
  - the skills (DOC-11).
- **Legal docs:** the server and transfer basis (PRIV-11); the notice's providers and the "every access is logged" promise (PRIV-8, PRIV-13).

## 6. To investigate

Unproven doubts, each with what would settle it.

- **Phone upload rate.** How often does the app upload? This decides PERF-3's size. Ask the mobile team, or measure on a test phone.
- **App behaviour on resync, consent and end of day.** Does the app loop on `resync_required` (MOB-1)? Does it show the notice before tracking, stop at the end of the day, and stop on `CONSENT_WITHDRAWN`? Ask the mobile team.
- **Server location and data.** Where is the client's VPS, and are the provider's data-processing terms signed (PRIV-11)? Does the server, running as staging, already hold real workers' data?
- **Restore onto a fresh server.** The dump is made without `--create`, so grants and ownership need checking (with `init-roles.sh`). Run a drill in a throwaway container. Runbook 11 §5.5's files restore needs an empty `/storage`, and no safe way to empty it is given.
- **Live Map after a database restart (REL-7).** Reproduce with `pg_terminate_backend` on the listener, then NOTIFY.
- **The live stream past midnight.** Its scope is fixed when it opens (`api/live.py:101-103`). Does a stream left open past midnight keep pushing workers who are no longer in scope?
- **Recommendations.** `/occurrences/{id}/recommendations` and `/job-items/{id}/recommendations` return every worker to every staff role. This may be intended (DEC-73). The owner should confirm whether Supervisors need it.
- **Login lockout as denial of service.** There is no IP rate limit on the two login routes (no `limit_req` in `infra/host-nginx/fieldtracker.conf`). Anyone who knows Tally IDs can lock workers out for 15 minutes, repeatedly.
- **Scheduling and sync paths not probed:**
  - scope on reassignment approve, reject and cancel, and on leave bulk-cover;
  - workers scheduled only through a blueprint may not receive new boundaries;
  - removed roster entries may leave stale schedule items on the phone;
  - day close skipping the weekly off uses today's setting, not the one in force on that day.
- **Concurrency and data edge cases not probed:**
  - approve during a long re-run (a probable 500 instead of 409);
  - an import committed from a preview older than another commit;
  - night shifts split at local midnight (doc 05 is silent);
  - device fields longer than their columns.
- **Payroll edges:**
  - the Ramadan standard hours against the drivers' 720 plan (PAY-8);
  - payroll's leave query ignores `LeaveRequest.is_active`;
  - a leaver left out of the run keeps unlocked days.
- **Deploy and worker edges:**
  - a deploy whose SSH session drops;
  - an advisory lock leaked when `run_due_jobs` is cancelled;
  - the archive's memory on the real 2026 data.
- **Tests that use the real date** (not proven flaky): `test_mobile_sync.py:42,263,416`, `test_phase09_live_map_pending_alerts.py:389,534`, `test_holiday_sync.py:77`, `test_batch4_features.py:219`. Run them with the clock frozen at 21:00 UTC. Also: what the 21 CI warnings are, and when GitHub removes Node 20.
- **Frontend checks not run:**
  - keyboard and focus in dialogs and menus;
  - the contrast of the status badges;
  - DEC-85 times for a Saudi worker (the demo has UAE workers only);
  - 422 field errors in the forms;
  - dynamic `navigate()` targets.
- **Not reached:**
  - docs 07, 10, 11 and 16 against the code;
  - guide 19 and the demo flow;
  - a DEC-by-DEC check of "done";
  - migration downgrade and upgrade on data;
  - money rounding outside payroll;
  - shellcheck on the scripts.

## 7. Checked, no issues

- **Authentication:**
  - JWTs are HS256 only.
  - `alg=none`, wrong-key and expired tokens get 401.
  - Staging and production refuse a weak `JWT_SECRET` or `ARCHIVE_ENCRYPTION_KEY`.
  - Refresh tokens are opaque (32 bytes), stored as SHA-256 hashes and rotated on use.
  - A reuse revokes the family and is audited.
  - Sessions last 30 days on the web and 90 on a phone.
  - The cookie is httpOnly, Secure and SameSite=Strict.
- **Passwords:**
  - Argon2id.
  - The lockout is checked before the password.
  - An unknown user costs the same hashing time.
  - A worker's web sign-in is refused.
  - The default-password gate holds.
  - A new password can't be the old one or the default.
  - The default is stored only as a hash.
- **Every route authenticated:** all 256 API route and method pairs, apart from the intended public ones. Confirmed twice, by the security review and by a verifier's walk.
- **Out-of-scope detail requests:** all got 403 or 404, for employee detail, history, lines, documents, salary, DSAR and devices; attendance detail, calculations and timeline; the trail; worksite detail and supervisors; job-item validation; the base template; leave; exports; jobs; payroll runs.
- **Scoped lists:** employees, roster, planner coverage and roster, leave, reassignments, attendance, live positions, expiring documents and the dashboard.
- **Scoped writes:** employee edit, leave, comments, decisions and closing a pending visit all hold.
- **Admin-only areas:** audit logs, imports and the payroll APIs. Workers can't use the web.
- **The live stream (SSE):** it uses a one-time 30-second ticket stored in the database (not the JWT in the URL), fixes its scope when it opens, and is audited.
- **Uploads:** a size limit; zip only; no macros or external links; limits on unpacked size, sheets and rows; `data_only=True`; and a 12 MB limit in nginx.
- **CORS and headers:**
  - CORS is an allow-list.
  - The security headers are set in the API, nginx and Caddy.
  - The CSP has no `unsafe-eval` and has `frame-ancestors 'none'`.
  - `/docs` is not reachable through the web.
- **Repository:** gitleaks found no leaks in 249 commits. `pip-audit` and `pnpm audit --prod` are clean. The fixes from earlier audits (C1, H1, H5, M3, M5, M7) still hold.
- **The mobile contract:**
  - The generated contract equals the committed one, and nothing breaking has changed since 1.2.0.
  - Duplicates: a batch sent twice, a new `batch_id` and an in-batch duplicate all give DUPLICATE.
  - Out-of-order events and events 6 days late are accepted.
  - The per-event reasons are correct.
  - `CLOCK_SKEW` is set at +3 minutes.
  - The default-password and device gates hold on the sync routes.
  - Refresh rotation works.
  - `resync_required` is sent below the floor.
  - Paging and coalescing match the contract.
  - Late events after a country move go to the old country's day.
  - Withdrawing consent blocks uploads and raises an Admin alert.
- **Payroll:**
  - The salary portion, gratuity, leave salary, provisions, HR overhead and final staff cost match the client sheet's formulas.
  - OT rates and the OT1 and OT2 day rules hold, and OT is paid only when approved.
  - DEC-75 grace and blocks, DEC-85 pending days, DEC-78 leave pay by type and DEC-80 working days with the cap all hold.
  - DEC-76 drivers and "Not tracked" hold, as do the missing-salary and no-schedule cases.
  - DEC-79: re-run, cancel, and 409 after approval.
  - The approval lock uses each day's country.
  - Cost allocation splits add up exactly, and the DEC-77 weights hold.
  - DEC-86 and DEC-87 are covered by tests.
  - OT1 and OT2 are computed in one place.
- **Data integrity:**
  - Committing the same import batch twice is now locked (the 9 Dec M4 fix holds).
  - The web's payroll draft job is deduplicated.
  - The timed jobs run under one advisory lock, and catch-up is capped at 31 days.
  - Event logs and audit logs are append-only in the database.
  - One attendance record per worker and day, and unique calculation versions, are enforced.
- **Deploy and backup scripts:**
  - `deploy.sh` backs up before migrating, keeps the `:previous` images, refuses to roll back past a migration, takes a lock, and gates on health and the smoke test.
  - Migrations run in one transaction, and the old API keeps running during them.
  - `backup.sh` verifies the dump through `pg_restore`, and its files are owner-only.
  - `restore.sh` restores into an empty database only, refuses while there are connections, and keeps the old database.
  - Backups use gpg AES-256 and are kept for a bounded time.
  - Archives use AES-256-GCM and are checked by a test decryption.
- **External services:**
  - When Google Maps is down, the web degrades with a clear message, and the backend never calls Google.
  - The live stream sends a 20 s heartbeat and falls back to polling.
- **Performance at 500 workers:**
  - Event upload: 143–291 ms for 200 events (the target is under 500 ms).
  - One day's recalculation: 25–30 ms.
  - Live map: 251 ms.
  - Dashboard: 70 ms.
  - Attendance list: 52 ms.
  - The planners are still fast, and reports never read the raw event table.
- **Frontend:**
  - Admin: no console errors and no failed requests on all 27 pages.
  - Every menu target exists.
  - Access notices show on Users, Audit Logs and Imports.
  - Payroll sends no requests for non-Admins.
  - The map without a key shows a clear message.
  - The planners hide edits from Supervisors.
- **Tests:**
  - No skipped or xfailed tests; CI runs the same 594.
  - The pure rules are at 92–100 %.
  - Ingest idempotency and the scheduler lock are tested.
  - The test-database name guard holds.
  - The deploy workflows have concurrency, timeouts and repository guards.
  - gitleaks is pinned by digest.
- **Code health:**
  - No TODO, FIXME, XXX or HACK markers.
  - `fw/rules` is pure.
  - Storage and push go only through adapters.
- **Docs:**
  - 0 broken relative links or anchors in 168 files.
  - Runbook 11's backup and restore commands, names and retention are right.
  - `render.yaml` matches runbook 09.
  - The tool flags in runbooks 06 and 07 exist.

---

## Appendix A. Endpoint and role table

_Generated by the security review from `create_app()` (probe scripts kept outside the repository). Roles: A Admin, E Engineer, S Superintendent, V Supervisor._

| Method | Path | Tag | Allowed roles | Enforced by | Scope rule | Flag |
|---|---|---|---|---|---|---|
| GET | `/openapi.json` | framework | public | none | API only; not routed by web/nginx.conf (goes to the SPA) | OK |
| GET | `/docs` | framework | public | none | API only; not routed by web/nginx.conf (goes to the SPA) | OK |
| GET | `/docs/oauth2-redirect` | framework | public | none | API only; not routed by web/nginx.conf (goes to the SPA) | OK |
| GET | `/redoc` | framework | public | none | API only; not routed by web/nginx.conf (goes to the SPA) | OK |
| GET | `/health/liveness` | Health | public | none (/fw/api/health.py:38) | health | OK |
| GET | `/health` | Health | public | none (/fw/api/health.py:38) | health | OK |
| GET | `/health/readiness` | Health | public | none (/fw/api/health.py:61) | health | OK |
| GET | `/health/ready` | Health | public | none (/fw/api/health.py:61) | health | OK |
| POST | `/api/v1/auth/login` | auth | public | none (/fw/api/auth.py:28) | public | OK |
| POST | `/api/v1/auth/change-password` | auth | web (any, pw change pending ok) | get_current_user_password_pending (/fw/api/auth.py:92) | self | OK |
| POST | `/api/v1/auth/refresh` | auth | public | none (/fw/api/auth.py:115) | refresh cookie | OK |
| POST | `/api/v1/auth/logout` | auth | web (any, pw change pending ok) | get_current_user_password_pending (/fw/api/auth.py:150) | self (refresh cookie) | OK |
| GET | `/api/v1/auth/me` | auth | web (any, pw change pending ok) | get_current_user_password_pending (/fw/api/auth.py:172) | self | OK |
| GET | `/api/v1/employees` | employees | web (any) | get_current_user (/fw/api/employees.py:164) | directory scope (crew + site workers), AccessScope | OK |
| GET | `/api/v1/employees/export` | employees | A E | require_role (/fw/api/employees.py:206) | directory scope | OK |
| GET | `/api/v1/employees/{employee_id}/export-dsar` | employees | web (any) | get_current_user (/fw/api/employees.py:274) | in-body: Admin only (403 for others, probed) | OK |
| POST | `/api/v1/employees/{employee_id}/withdraw-consent` | employees | A | require_role (/fw/api/employees.py:302) | all (Admin only) | OK |
| POST | `/api/v1/employees/{employee_id}/reset-password` | employees | A | require_role (/fw/api/employees.py:319) | all (Admin only) | OK |
| POST | `/api/v1/employees` | employees | A | require_role (/fw/api/employees.py:345) | all (Admin only) | OK |
| GET | `/api/v1/employees/hierarchy` | employees | web (any) | get_current_user (/fw/api/employees.py:370) | ScopeService crew | OK |
| POST | `/api/v1/employees/bulk-update` | employees | A E | require_role (/fw/api/employees.py:379) | crew (ScopeService) | OK |
| GET | `/api/v1/employees/hierarchy-violations` | employees | A | require_role (/fw/api/employees.py:412) | all (Admin only) | OK |
| GET | `/api/v1/employees/hierarchy-violations/export` | employees | A | require_role (/fw/api/employees.py:421) | all (Admin only) | OK |
| POST | `/api/v1/employees/hierarchy-violations/{line_id}/deactivate` | employees | A | require_role (/fw/api/employees.py:436) | all (Admin only) | OK |
| POST | `/api/v1/employees/hierarchy-violations/{line_id}/move-to-supervisor` | employees | A | require_role (/fw/api/employees.py:452) | all (Admin only) | OK |
| GET | `/api/v1/employees/check-tally-id` | employees | A | require_role (/fw/api/employees.py:468) | all (Admin only) | OK |
| GET | `/api/v1/employees/{employee_id}` | employees | web (any) | get_current_user (/fw/api/employees.py:483) | directory scope, 403 OUT_OF_SCOPE (probed) | OK |
| POST | `/api/v1/employees/{employee_id}/change-tally-id` | employees | A | require_role (/fw/api/employees.py:500) | all (Admin only) | OK |
| GET | `/api/v1/employees/{employee_id}/deactivation-impact` | employees | A | require_role (/fw/api/employees.py:519) | all (Admin only) | OK |
| POST | `/api/v1/employees/{employee_id}/deactivate` | employees | A | require_role (/fw/api/employees.py:553) | all (Admin only) | OK |
| POST | `/api/v1/employees/{employee_id}/reactivate` | employees | A | require_role (/fw/api/employees.py:667) | all (Admin only) | OK |
| PATCH | `/api/v1/employees/{employee_id}` | employees | web (any) | get_current_user (/fw/api/employees.py:747) | crew; 403 OUT_OF_SCOPE (probed) | OK |
| POST | `/api/v1/employees/{employee_id}/grade-change` | employees | A | require_role (/fw/api/employees.py:808) | all (Admin only) | OK |
| PATCH | `/api/v1/employees/{employee_id}/profile-details` | employees | A | require_role (/fw/api/employees.py:825) | all (Admin only) | OK |
| POST | `/api/v1/employees/{employee_id}/country-move` | employees | A | require_role (/fw/api/employees.py:843) | all (Admin only) | OK |
| GET | `/api/v1/employees/{employee_id}/country-correction` | employees | A | require_role (/fw/api/employees.py:888) | all (Admin only) | OK |
| POST | `/api/v1/employees/{employee_id}/country-correction` | employees | A | require_role (/fw/api/employees.py:910) | all (Admin only) | OK |
| GET | `/api/v1/employees/{employee_id}/pending-profile-changes` | employees | A | require_role (/fw/api/employees.py:945) | all (Admin only) | OK |
| DELETE | `/api/v1/employees/{employee_id}/pending-profile-changes/{change_id}` | employees | A | require_role (/fw/api/employees.py:962) | all (Admin only) | OK |
| GET | `/api/v1/employees/{employee_id}/attribute-history` | employees | web (any) | get_current_user (/fw/api/employees.py:984) | directory scope (probed 403) | OK |
| GET | `/api/v1/employees/{employee_id}/reporting-lines` | employees | web (any) | get_current_user (/fw/api/employees.py:1000) | directory scope (probed 403) | OK |
| POST | `/api/v1/employees/{employee_id}/reporting-lines` | employees | A | require_role (/fw/api/employees.py:1013) | all (Admin only) | OK |
| DELETE | `/api/v1/employees/{employee_id}/reporting-lines/{line_id}` | employees | A | require_role (/fw/api/employees.py:1041) | all (Admin only) | OK |
| GET | `/api/v1/employees/{employee_id}/documents` | employees | web (any) | get_current_user (/fw/api/employees.py:1057) | directory scope (probed 403) | OK |
| POST | `/api/v1/employees/{employee_id}/documents` | employees | A | require_role (/fw/api/employees.py:1070) | all (Admin only) | OK |
| GET | `/api/v1/employees/{employee_id}/devices` | employees | A | require_role (/fw/api/employees.py:1089) | all (Admin only) | OK |
| GET | `/api/v1/users` | users | A | require_role (/fw/api/users.py:24) | all (Admin only) | OK |
| PATCH | `/api/v1/users/{user_id}` | users | A | require_role (/fw/api/users.py:55) | all (Admin only) | OK |
| POST | `/api/v1/users/{user_id}/unlock` | users | A | require_role (/fw/api/users.py:80) | all (Admin only) | OK |
| POST | `/api/v1/users/{user_id}/reset-password` | users | A | require_role (/fw/api/users.py:101) | all (Admin only) | OK |
| GET | `/api/v1/groups` | org_entities | web (any) | get_current_user (/fw/api/org_entities.py:27) | all (reference data) | OK |
| POST | `/api/v1/groups` | org_entities | A | require_role (/fw/api/org_entities.py:36) | all (Admin only) | OK |
| PATCH | `/api/v1/groups/{group_id}` | org_entities | A | require_role (/fw/api/org_entities.py:48) | all (Admin only) | OK |
| GET | `/api/v1/zones` | org_entities | web (any) | get_current_user (/fw/api/org_entities.py:62) | all | OK |
| POST | `/api/v1/zones` | org_entities | A | require_role (/fw/api/org_entities.py:71) | all (Admin only) | OK |
| PATCH | `/api/v1/zones/{zone_id}` | org_entities | A | require_role (/fw/api/org_entities.py:83) | all (Admin only) | OK |
| GET | `/api/v1/accommodations` | org_entities | web (any) | get_current_user (/fw/api/org_entities.py:97) | all | OK |
| GET | `/api/v1/accommodations/next-code` | org_entities | A E | require_role (/fw/api/org_entities.py:115) | no data (next code) | OK |
| POST | `/api/v1/accommodations` | org_entities | A E | require_role (/fw/api/org_entities.py:125) | all (DEC-61) | OK |
| PATCH | `/api/v1/accommodations/{acc_id}` | org_entities | A E | require_role (/fw/api/org_entities.py:137) | all (DEC-61 by design) | OK |
| GET | `/api/v1/devices` | devices | A E S | require_role (/fw/modules/sync/web_routes.py:15) | ALL devices, no scope | WEAKER THAN DOC 02 (SEC-11) |
| POST | `/api/v1/devices/{device_id}/revoke` | devices | A | require_role (/fw/modules/sync/web_routes.py:24) | all (Admin only) | OK |
| POST | `/api/v1/devices/{device_id}/reset` | devices | A | require_role (/fw/modules/sync/web_routes.py:24) | all (Admin only) | OK |
| POST | `/api/v1/mobile/auth/login` | mobile | public | none (/fw/modules/sync/routes.py:146) | tally ID + password + device binding | OK |
| POST | `/api/v1/mobile/auth/change-password` | mobile | mobile | get_mobile_worker_for_password_change (/fw/modules/sync/routes.py:174) | own device/employee | OK |
| POST | `/api/v1/mobile/auth/refresh` | mobile | public | none (/fw/modules/sync/routes.py:189) | refresh token (not device-bound) | SEC-4 |
| POST | `/api/v1/mobile/auth/logout` | mobile | public | none (/fw/modules/sync/routes.py:207) | refresh token | DOC says mobile; code takes refresh token (OK) |
| POST | `/api/v1/mobile/consent` | mobile | mobile | get_current_mobile_worker,get_mobile_auth_context (/fw/modules/sync/routes.py:216) | own device/employee | OK |
| POST | `/api/v1/mobile/consent/withdraw` | mobile | mobile | get_current_mobile_worker,get_mobile_auth_context (/fw/modules/sync/routes.py:232) | own device/employee | OK |
| GET | `/api/v1/mobile/policy/location` | mobile | public | none (/fw/modules/sync/routes.py:249) | public text | DOC says mobile; code public (harmless) |
| PUT | `/api/v1/mobile/device` | mobile | mobile | get_current_mobile_worker,get_mobile_auth_context (/fw/modules/sync/routes.py:258) | own device/employee | OK |
| POST | `/api/v1/mobile/heartbeat` | mobile | mobile | get_current_mobile_worker,get_mobile_auth_context (/fw/modules/sync/routes.py:273) | own device/employee | OK |
| GET | `/api/v1/mobile/sync/snapshot` | mobile | mobile | get_current_mobile_worker,get_mobile_auth_context (/fw/modules/sync/routes.py:288) | own device/employee | OK |
| GET | `/api/v1/mobile/sync/changes` | mobile | mobile | get_current_mobile_worker,get_mobile_auth_context (/fw/modules/sync/routes.py:301) | own device/employee | OK |
| POST | `/api/v1/mobile/sync/ack` | mobile | mobile | get_current_mobile_worker,get_mobile_auth_context (/fw/modules/sync/routes.py:317) | own device/employee | OK |
| POST | `/api/v1/mobile/events/batch` | mobile | mobile | get_current_mobile_worker,get_mobile_auth_context (/fw/modules/sync/routes.py:332) | own device/employee | OK |
| GET | `/api/v1/audit-logs` | audit | A | require_role (/fw/api/audit.py:164) | all (Admin only) | OK |
| POST | `/api/v1/map-usage` | settings | web (any) | get_current_user (/fw/api/settings.py:60) | self counter | OK |
| GET | `/api/v1/map-usage` | settings | A | require_role (/fw/api/settings.py:70) | all (Admin only) | OK |
| GET | `/api/v1/settings` | settings | web (any) | get_current_user (/fw/api/settings.py:83) | all; money keys hidden by rules/settings_visibility | OK |
| GET | `/api/v1/settings/staff-grades` | settings | web (any) | get_current_user (/fw/api/settings.py:120) | all | OK |
| GET | `/api/v1/settings/default-password` | settings | A | require_role (/fw/api/settings.py:138) | all (Admin only) | OK |
| PUT | `/api/v1/settings/default-password` | settings | A | require_role (/fw/api/settings.py:157) | all (Admin only) | OK |
| PUT | `/api/v1/settings/{key}` | settings | A | require_role (/fw/api/settings.py:179) | all (Admin only) | OK |
| GET | `/api/v1/settings/{key}/history` | settings | web (any) | get_current_user (/fw/api/settings.py:242) | all; settings_visibility | OK |
| GET | `/api/v1/public-holidays` | settings | web (any) | get_current_user (/fw/api/settings.py:257) | all | OK |
| POST | `/api/v1/public-holidays` | settings | A | require_role (/fw/api/settings.py:304) | all (Admin only) | OK |
| PUT | `/api/v1/public-holidays/group` | settings | A | require_role (/fw/api/settings.py:334) | all (Admin only) | OK |
| DELETE | `/api/v1/public-holidays` | settings | A | require_role (/fw/api/settings.py:368) | all (Admin only) | OK |
| DELETE | `/api/v1/public-holidays/{holiday_id}` | settings | A | require_role (/fw/api/settings.py:399) | all (Admin only) | OK |
| GET | `/api/v1/consent-policies` | settings | web (any) | get_current_user (/fw/api/settings.py:425) | all | OK |
| POST | `/api/v1/consent-policies` | settings | A | require_role (/fw/api/settings.py:435) | all (Admin only) | OK |
| GET | `/api/v1/settings/reset-database` | settings | A | require_role (/fw/api/settings.py:473) | all (Admin only) | OK |
| POST | `/api/v1/settings/reset-database` | settings | A | require_role (/fw/api/settings.py:482) | all (Admin only) | OK |
| GET | `/api/v1/time-rules` | settings | web (any) | get_current_user (/fw/api/time_rules.py:217) | _visible(): company + rules in scope | OK |
| POST | `/api/v1/time-rules` | settings | web (any) | get_current_user (/fw/api/time_rules.py:242) | in-body _check_edit: A E S, level + scope (DEC-71) | OK |
| PATCH | `/api/v1/time-rules/{rule_id}` | settings | web (any) | get_current_user (/fw/api/time_rules.py:288) | in-body _check_edit (old and new) | OK |
| DELETE | `/api/v1/time-rules/{rule_id}` | settings | web (any) | get_current_user (/fw/api/time_rules.py:357) | in-body _check_edit | OK |
| GET | `/api/v1/time-rules/resolve` | settings | web (any) | get_current_user (/fw/api/time_rules.py:386) | ScopeService | OK |
| GET | `/api/v1/lookups/{list_key}` | lookups | web (any) | get_current_user (/fw/api/lookups.py:55) | all (reference) | OK |
| GET | `/api/v1/lookups/{list_key}/filter-options` | lookups | web (any) | get_current_user (/fw/api/lookups.py:79) | all | OK |
| GET | `/api/v1/lookups/{list_key}/{value_id}/usage` | lookups | A | require_role (/fw/api/lookups.py:105) | all (Admin only) | OK |
| POST | `/api/v1/lookups/{list_key}` | lookups | A | require_role (/fw/api/lookups.py:142) | all (Admin only) | OK |
| PATCH | `/api/v1/lookups/{list_key}/{value_id}` | lookups | A | require_role (/fw/api/lookups.py:166) | all (Admin only) | OK |
| GET | `/api/v1/imports/template` | imports | A | require_role (/fw/api/imports.py:32) | all (Admin only) | OK |
| POST | `/api/v1/imports` | imports | A | require_role (/fw/api/imports.py:54) | all (Admin only) | OK |
| GET | `/api/v1/imports/{batch_id}/preview` | imports | A | require_role (/fw/api/imports.py:136) | all (Admin only) | OK |
| POST | `/api/v1/imports/{batch_id}/commit` | imports | A | require_role (/fw/api/imports.py:185) | all (Admin only) | OK |
| POST | `/api/v1/imports/{batch_id}/rollback` | imports | A | require_role (/fw/api/imports.py:207) | all (Admin only) | OK |
| GET | `/api/v1/imports/{batch_id}/errors.xlsx` | imports | A | require_role (/fw/api/imports.py:229) | all (Admin only) | OK |
| GET | `/api/v1/imports` | imports | A | require_role (/fw/api/imports.py:252) | all (Admin only) | OK |
| GET | `/api/v1/employees/{employee_id}/salary` | salary | web (any) | get_current_user (/fw/api/salary.py:23) | in-body Admin only (probed 403) | OK |
| POST | `/api/v1/employees/{employee_id}/salary` | salary | A | require_role (/fw/api/salary.py:51) | all (Admin only) | OK |
| PATCH | `/api/v1/employees/{employee_id}/salary/{salary_id}` | salary | A | require_role (/fw/api/salary.py:73) | all (Admin only) | OK |
| DELETE | `/api/v1/employees/{employee_id}/salary/{salary_id}` | salary | A | require_role (/fw/api/salary.py:95) | all (Admin only) | OK |
| GET | `/api/v1/salary-structures` | salary | A | require_role (/fw/api/salary.py:115) | all (Admin only) | OK |
| POST | `/api/v1/payroll/runs` | payroll | A | require_role (/fw/modules/payroll/api.py:44) | all (Admin only) | OK |
| POST | `/api/v1/payroll/runs/jobs` | payroll | A | require_role (/fw/modules/payroll/api.py:63) | all (Admin only) | OK |
| GET | `/api/v1/payroll/runs` | payroll | A | require_role (/fw/modules/payroll/api.py:99) | all (Admin only) | OK |
| GET | `/api/v1/payroll/runs/{run_id}` | payroll | A | require_role (/fw/modules/payroll/api.py:114) | all (Admin only) | OK |
| GET | `/api/v1/payroll/runs/{run_id}/issues` | payroll | A | require_role (/fw/modules/payroll/api.py:128) | all (Admin only) | OK |
| POST | `/api/v1/payroll/runs/{run_id}/approve` | payroll | A | require_role (/fw/modules/payroll/api.py:138) | all (Admin only) | OK |
| POST | `/api/v1/payroll/runs/{run_id}/cancel` | payroll | A | require_role (/fw/modules/payroll/api.py:154) | all (Admin only) | OK |
| GET | `/api/v1/payroll/records` | payroll | A | require_role (/fw/modules/payroll/api.py:172) | all (Admin only) | OK |
| GET | `/api/v1/mobile/me/payroll` | payroll,mobile,payroll | any active user incl. WORKER | get_current_user_any_role (/fw/modules/payroll/api.py:187) | own approved slips; NO must_change_password / device check | WEAKER (SEC-10) |
| GET | `/api/v1/payroll/my-records` | payroll,payroll | web (any) | get_current_user (/fw/modules/payroll/api.py:225) | own slips | OK |
| GET | `/api/v1/grades` | payroll | web (any) | get_current_user (/fw/modules/payroll/api.py:248) | all (codes only) | OK |
| GET | `/api/v1/salary-revisions` | payroll | A E | require_role (/fw/modules/payroll/api.py:263) | all (codes, names, dates) | OK |
| GET | `/api/v1/salary-revisions/{code}` | payroll | A | require_role (/fw/modules/payroll/api.py:273) | all (Admin only) | OK |
| GET | `/api/v1/salary-revisions/{code}/export-template` | payroll | A | require_role (/fw/modules/payroll/api.py:283) | all (Admin only) | OK |
| POST | `/api/v1/salary-revisions` | payroll | A | require_role (/fw/modules/payroll/api.py:301) | all (Admin only) | OK |
| POST | `/api/v1/salary-revisions/diff` | payroll | A | require_role (/fw/modules/payroll/api.py:319) | all (Admin only) | OK |
| POST | `/api/v1/salary-revisions/preview-file` | payroll | A | require_role (/fw/modules/payroll/api.py:336) | all (Admin only) | OK |
| PUT | `/api/v1/payroll/worksites/{worksite_id}/revision` | payroll | A | require_role (/fw/modules/payroll/api.py:391) | all (Admin only) | OK |
| POST | `/api/v1/payroll/auto-run-check` | payroll | A | require_role (/fw/modules/payroll/api.py:416) | all (Admin only) | OK |
| GET | `/api/v1/payroll/budget-vs-actual` | budget | A | require_role (/fw/modules/budget/api.py:31) | all (Admin only) | OK |
| GET | `/api/v1/worksites/{worksite_id}/planned-vs-actual` | budget | web (any) | get_current_user (/fw/modules/budget/api.py:50) | worksites in scope (404 probed) | OK |
| POST | `/api/v1/worksites/{worksite_id}/job-items/budget-preview` | budget | A E | require_role (/fw/modules/budget/api.py:73) | worksites in scope | OK |
| POST | `/api/v1/job-items/budget-preview` | budget | A E | require_role (/fw/modules/budget/api.py:87) | no data written (preview of unsaved rows) | OK |
| GET | `/api/v1/worksites` | jobs | web (any) | get_current_user (/fw/api/jobs.py:109) | worksites in scope | OK |
| GET | `/api/v1/worksites/supervisor-proposals` | jobs | A | require_role (/fw/api/jobs.py:148) | all (Admin only) | OK |
| GET | `/api/v1/worksites/job-number-check` | jobs | A | require_role (/fw/api/jobs.py:157) | all (Admin only) | OK |
| POST | `/api/v1/job-items/validation-preview` | jobs | A E | require_role (/fw/api/jobs.py:167) | no data written (preview) | OK |
| POST | `/api/v1/worksites/supervisors/bulk-assign` | jobs | A | require_role (/fw/api/jobs.py:177) | all (Admin only) | OK |
| GET | `/api/v1/job-items/destinations` | jobs | A E S V | require_role (/fw/api/jobs.py:194) | all job items (DEC-57 by design) | OK |
| GET | `/api/v1/worksites/export` | jobs | A E | require_role (/fw/api/jobs.py:203) | worksites in scope | OK |
| GET | `/api/v1/worksites/time-rule-options` | jobs | A | require_role (/fw/api/jobs.py:335) | all (Admin only) | OK |
| POST | `/api/v1/worksites` | jobs | A | require_role (/fw/api/jobs.py:347) | all (Admin only) | OK |
| GET | `/api/v1/worksites/{worksite_id}` | jobs | web (any) | get_current_user (/fw/api/jobs.py:365) | worksites in scope (404 probed) | OK |
| GET | `/api/v1/worksites/{worksite_id}/supervisors` | jobs | web (any) | get_current_user (/fw/api/jobs.py:384) | worksites in scope (404 probed) | OK |
| POST | `/api/v1/worksites/{worksite_id}/supervisors` | jobs | A E | require_role (/fw/api/jobs.py:397) | worksites in scope | OK |
| DELETE | `/api/v1/worksites/{worksite_id}/supervisors/{supervisor_id}` | jobs | A E | require_role (/fw/api/jobs.py:419) | worksites in scope | OK |
| GET | `/api/v1/worksites/{worksite_id}/deactivation-impact` | jobs | A | require_role (/fw/api/jobs.py:445) | all (Admin only) | OK |
| POST | `/api/v1/worksites/{worksite_id}/deactivate` | jobs | A | require_role (/fw/api/jobs.py:482) | all (Admin only) | OK |
| POST | `/api/v1/worksites/{worksite_id}/reactivate` | jobs | A | require_role (/fw/api/jobs.py:578) | all (Admin only) | OK |
| PATCH | `/api/v1/worksites/{worksite_id}` | jobs | A | require_role (/fw/api/jobs.py:662) | all (Admin only) | OK |
| GET | `/api/v1/boundary-queue` | jobs | A E | require_role (/fw/api/jobs.py:680) | all worksites/accommodations | OK |
| GET | `/api/v1/boundaries/export` | jobs | A E | require_role (/fw/api/jobs.py:700) | all worksites/accommodations | OK |
| POST | `/api/v1/boundaries/import` | jobs | A | require_role (/fw/api/jobs.py:743) | all (Admin only) | OK |
| PUT | `/api/v1/worksites/{worksite_id}/boundary` | jobs | A E | require_role (/fw/api/jobs.py:758) | NONE: any worksite (probed 200 out of scope) | NO SCOPE CHECK (SEC-3) |
| POST | `/api/v1/worksites/{worksite_id}/copy-boundary` | jobs | A E | require_role (/fw/api/jobs.py:775) | NONE: any worksite | NO SCOPE CHECK (SEC-3) |
| POST | `/api/v1/worksites/{worksite_id}/copy-boundary-to` | jobs | A E | require_role (/fw/api/jobs.py:792) | NONE: any target (probed 200) | NO SCOPE CHECK (SEC-3) |
| PUT | `/api/v1/accommodations/{accommodation_id}/boundary` | jobs | A E | require_role (/fw/api/jobs.py:809) | all (DEC-61) | OK |
| POST | `/api/v1/worksites/{worksite_id}/job-items` | jobs | A E | require_role (/fw/api/jobs.py:827) | worksites in scope | OK |
| PATCH | `/api/v1/job-items/{job_item_id}` | jobs | A E | require_role (/fw/api/jobs.py:850) | in scope (404 probed) | OK |
| POST | `/api/v1/job-items/{job_item_id}/generate-occurrences` | jobs | A E | require_role (/fw/api/jobs.py:876) | in scope | OK |
| GET | `/api/v1/job-items/{job_item_id}/deactivation-impact` | jobs | A | require_role (/fw/api/jobs.py:897) | all (Admin only) | OK |
| POST | `/api/v1/job-items/{job_item_id}/deactivate` | jobs | A | require_role (/fw/api/jobs.py:923) | all (Admin only) | OK |
| POST | `/api/v1/job-items/{job_item_id}/reactivate` | jobs | A | require_role (/fw/api/jobs.py:1003) | all (Admin only) | OK |
| GET | `/api/v1/job-items/{job_item_id}/validation` | jobs | web (any) | get_current_user (/fw/api/jobs.py:1070) | in scope (404 probed) | OK |
| GET | `/api/v1/occurrences` | jobs | web (any) | get_current_user (/fw/api/jobs.py:1083) | worksites in scope | OK |
| GET | `/api/v1/worksites/{worksite_id}/occurrences` | jobs | web (any) | get_current_user (/fw/api/jobs.py:1134) | in scope | OK |
| GET | `/api/v1/worksites/{worksite_id}/calendar` | jobs | web (any) | get_current_user (/fw/api/jobs.py:1159) | in scope | OK |
| GET | `/api/v1/job-items/{job_item_id}/occurrences` | jobs | web (any) | get_current_user (/fw/api/jobs.py:1185) | in scope | OK |
| PATCH | `/api/v1/occurrences/{occurrence_id}` | jobs | A E | require_role (/fw/api/jobs.py:1210) | NONE: any occurrence (probed 200 out of scope) | NO SCOPE CHECK (SEC-3) |
| GET | `/api/v1/roster` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:68) | directory scope | OK |
| GET | `/api/v1/occurrences/{id}/recommendations` | scheduling | A E S V | require_role (/fw/api/scheduling.py:112) | NONE on job item; returns all workers (DEC-73) | To investigate |
| GET | `/api/v1/job-items/{id}/recommendations` | scheduling | A E S V | require_role (/fw/api/scheduling.py:128) | NONE on job item; all workers (DEC-73) | To investigate |
| GET | `/api/v1/standing-assignments` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:149) | directory/worksite scope | OK |
| POST | `/api/v1/standing-assignments` | scheduling | A E S | require_role (/fw/api/scheduling.py:163) | NONE (probed 201 out of scope) | NO SCOPE CHECK (SEC-2) |
| POST | `/api/v1/standing-assignments/{id}/end` | scheduling | A E S | require_role (/fw/api/scheduling.py:180) | NONE (no scope code) | NO SCOPE CHECK (SEC-2) |
| POST | `/api/v1/scheduled-work/validate` | scheduling | A E S V | require_role (/fw/api/scheduling.py:199) | none needed (no write) | OK |
| POST | `/api/v1/scheduled-work` | scheduling | A E S | require_role (/fw/api/scheduling.py:211) | NONE (probed 201 out of scope) | NO SCOPE CHECK (SEC-2) |
| POST | `/api/v1/scheduled-work/batch` | scheduling | A E S | require_role (/fw/api/scheduling.py:229) | NONE (no scope code) | NO SCOPE CHECK (SEC-2) |
| DELETE | `/api/v1/scheduled-work/{id}` | scheduling | A E S | require_role (/fw/api/scheduling.py:247) | NONE (no scope code) | NO SCOPE CHECK (SEC-2) |
| PATCH | `/api/v1/scheduled-work/{id}` | scheduling | A E S | require_role (/fw/api/scheduling.py:258) | NONE (probed 200 out of scope) | NO SCOPE CHECK (SEC-2) |
| POST | `/api/v1/scheduled-work/reorder` | scheduling | A E S | require_role (/fw/api/scheduling.py:273) | NONE (no scope code) | NO SCOPE CHECK (SEC-2) |
| GET | `/api/v1/base-planner/worksites` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:289) | worksites in scope | OK |
| GET | `/api/v1/base-planner/templates/{job_item_id}` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:300) | in scope (404 probed) | OK |
| POST | `/api/v1/base-planner/templates` | scheduling | A E S | require_role (/fw/api/scheduling.py:317) | NONE (probed 201; removed 35 future shifts) | NO SCOPE CHECK (SEC-2) |
| GET | `/api/v1/operational-planner/coverage` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:337) | worksites in scope | OK |
| GET | `/api/v1/operational-planner/roster` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:351) | worksites in scope | OK |
| POST | `/api/v1/operational-planner/shifts` | scheduling | A E S | require_role (/fw/api/scheduling.py:365) | NONE (probed 201 out of scope) | NO SCOPE CHECK (SEC-2) |
| DELETE | `/api/v1/operational-planner/shifts/{shift_id}` | scheduling | A E S | require_role (/fw/api/scheduling.py:380) | NONE (no scope code) | NO SCOPE CHECK (SEC-2) |
| POST | `/api/v1/leave-requests` | scheduling | A E S V | require_role (/fw/api/scheduling.py:396) | crew (probed 403) | OK |
| GET | `/api/v1/leave-requests/summary` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:411) | request scope | OK |
| GET | `/api/v1/leave-requests/cover-availability` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:425) | AccessScope | OK |
| GET | `/api/v1/leave-requests/template.xlsx` | scheduling | A | require_role (/fw/api/scheduling.py:450) | all (Admin only) | OK |
| POST | `/api/v1/leave-requests/import` | scheduling | A | require_role (/fw/api/scheduling.py:465) | all (Admin only) | OK |
| GET | `/api/v1/operational-planner/assignments.xlsx` | scheduling | A E S | require_role (/fw/api/scheduling.py:506) | worksites in scope | OK |
| POST | `/api/v1/operational-planner/assignments/import` | scheduling | A E S | require_role (/fw/api/scheduling.py:526) | worksites in scope (assignments_io.py:246) | OK |
| GET | `/api/v1/leave-requests` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:543) | request scope | OK |
| GET | `/api/v1/leave-requests/{leave_id}` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:563) | request scope (404 probed) | OK |
| POST | `/api/v1/leave-requests/{leave_id}/approve` | scheduling | A E S | require_role (/fw/api/scheduling.py:574) | crew | OK |
| POST | `/api/v1/leave-requests/{leave_id}/reject` | scheduling | A E S | require_role (/fw/api/scheduling.py:585) | crew | OK |
| POST | `/api/v1/leave-requests/{leave_id}/bulk-cover` | scheduling | A E S | require_role (/fw/api/scheduling.py:599) | crew | OK |
| POST | `/api/v1/leave-requests/{leave_id}/cancel` | scheduling | A E S V | require_role (/fw/api/scheduling.py:615) | requester or crew | OK |
| POST | `/api/v1/reassignment-requests` | scheduling | A E S V | require_role (/fw/api/scheduling.py:631) | crew | OK |
| POST | `/api/v1/reassignment-requests/preview` | scheduling | A E S V | require_role (/fw/api/scheduling.py:646) | crew | OK |
| GET | `/api/v1/reassignment-requests` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:657) | request scope | OK |
| GET | `/api/v1/reassignment-requests/{request_id}` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:675) | request scope (404) | OK |
| POST | `/api/v1/reassignment-requests/batch` | scheduling | A E S V | require_role (/fw/api/scheduling.py:686) | crew | OK |
| POST | `/api/v1/reassignment-batches/{batch_id}/approve` | scheduling | A E S | require_role (/fw/api/scheduling.py:701) | crew (not probed) | OK |
| POST | `/api/v1/reassignment-batches/{batch_id}/reject` | scheduling | A E S | require_role (/fw/api/scheduling.py:717) | crew (not probed) | OK |
| POST | `/api/v1/reassignment-requests/{request_id}/approve` | scheduling | A E S | require_role (/fw/api/scheduling.py:733) | crew (not probed) | OK |
| POST | `/api/v1/reassignment-requests/{request_id}/reject` | scheduling | A E S | require_role (/fw/api/scheduling.py:749) | crew (not probed) | OK |
| POST | `/api/v1/reassignment-requests/{request_id}/cancel` | scheduling | A E S V | require_role (/fw/api/scheduling.py:765) | requester or crew (not probed) | OK |
| GET | `/api/v1/approvals/counts` | scheduling | A E S | require_role (/fw/api/scheduling.py:781) | crew | OK |
| GET | `/api/v1/approvals` | scheduling | A E S | require_role (/fw/api/scheduling.py:800) | crew | OK |
| GET | `/api/v1/staffing-gaps` | scheduling | web (any) | get_current_user (/fw/api/scheduling.py:849) | crew + my worksites | OK |
| GET | `/api/v1/attendance` | attendance | web (any) | get_current_user (/fw/api/attendance.py:162) | site-day rule (operations_clause) | OK |
| GET | `/api/v1/attendance/exceptions` | attendance | web (any) | get_current_user (/fw/api/attendance.py:231) | site-day rule | OK |
| GET | `/api/v1/attendance/{attendance_id}` | attendance | web (any) | get_current_user (/fw/api/attendance.py:252) | site-day (403 probed) | OK |
| GET | `/api/v1/attendance/{attendance_id}/calculations` | attendance | web (any) | get_current_user (/fw/api/attendance.py:283) | site-day (403 probed) | OK |
| GET | `/api/v1/attendance/{attendance_id}/timeline` | attendance | web (any) | get_current_user (/fw/api/attendance.py:315) | site-day (403 probed) | OK |
| POST | `/api/v1/attendance/{attendance_id}/comments` | attendance | A E S V | require_role (/fw/api/attendance.py:333) | site-day (403 probed) | DOC DISAGREES (S comments; doc 02 says R) |
| POST | `/api/v1/attendance/{attendance_id}/decisions` | attendance | A E S | require_role (/fw/api/attendance.py:368) | crew (403 probed) | OK |
| POST | `/api/v1/attendance/manual-times` | attendance | A E | require_role (/fw/api/attendance.py:412) | crew | OK |
| POST | `/api/v1/attendance/recalculate` | attendance | A | require_role (/fw/api/attendance.py:463) | all (Admin only) | OK |
| GET | `/api/v1/events` | attendance | web (any) | get_current_user (/fw/api/attendance.py:499) | site-day, one employee-day; window +-4 h (see To investigate) | To investigate |
| POST | `/api/v1/live/stream-ticket` | live | web (any) | get_current_user (/fw/api/live.py:63) | self | OK |
| GET | `/api/v1/live/stream` | live | stream ticket | in-body consume_ticket (/fw/api/live.py:76) | 30 s one-time ticket; site-day today | OK |
| GET | `/api/v1/live/positions` | live | web (any) | get_current_user (/fw/api/live.py:157) | site-day today | OK |
| GET | `/api/v1/live/trail/{employee_id}` | live | web (any) | get_current_user (/fw/api/live.py:299) | site-day (403 probed) | OK |
| GET | `/api/v1/live/boundaries` | live | web (any) | get_current_user (/fw/api/live.py:377) | worksites in scope | OK |
| GET | `/api/v1/live/trail/{employee_id}/days` | live | web (any) | get_current_user (/fw/api/live.py:448) | site-day | OK |
| GET | `/api/v1/pending-visits` | pending-visits | web (any) | get_current_user (/fw/api/pending_visits.py:27) | worksite rows | OK |
| POST | `/api/v1/pending-visits/{id}/explain` | pending-visits | A E V | require_role (/fw/api/pending_visits.py:57) | site scope | OK |
| POST | `/api/v1/pending-visits/{id}/reschedule` | pending-visits | A E | require_role (/fw/api/pending_visits.py:74) | scope | OK |
| POST | `/api/v1/pending-visits/{id}/close` | pending-visits | A E | require_role (/fw/api/pending_visits.py:92) | scope (403 probed) | OK |
| POST | `/api/v1/pending-visits/detect` | pending-visits | A E | require_role (/fw/api/pending_visits.py:109) | global job | OK |
| GET | `/api/v1/documents/expiring` | documents | web (any) | get_current_user (/fw/api/documents.py:22) | crew chain | OK |
| POST | `/api/v1/documents/check-alerts` | documents | A | require_role (/fw/api/documents.py:50) | all (Admin only) | OK |
| GET | `/api/v1/dashboard/summary` | dashboard | web (any) | get_current_user (/fw/api/dashboard.py:74) | site-day | OK |
| GET | `/api/v1/alerts` | alerts | web (any) | get_current_user (/fw/modules/notifications/router.py:16) | target user OR TARGET ROLE OR crew: role-wide alerts leak | WEAKER THAN DOC (SEC-6) |
| POST | `/api/v1/alerts/{alert_id}/resolve` | alerts | web (any) | get_current_user (/fw/modules/notifications/router.py:26) | same rule as list (role-wide) | WEAKER THAN DOC (SEC-6) |
| GET | `/api/v1/reports` | reports | web (any) | get_current_user (/fw/modules/reports/api.py:27) | role list | OK |
| GET | `/api/v1/reports/{key}` | reports | web (any) | get_current_user (/fw/modules/reports/api.py:35) | role + AccessScope | OK |
| POST | `/api/v1/reports/{key}/export` | reports | web (any) | get_current_user (/fw/modules/reports/api.py:51) | role + AccessScope | OK |
| GET | `/api/v1/exports/{export_id}` | reports | web (any) | get_current_user (/fw/modules/reports/api.py:72) | own export (Admin all) | OK |
| GET | `/api/v1/exports/{export_id}/download` | reports | web (any) | get_current_user (/fw/modules/reports/api.py:86) | own export (Admin all) | OK |
| GET | `/api/v1/generated-reports` | reports | web (any) | get_current_user (/fw/modules/reports/api.py:105) | visible_roles only, NO scope | WEAKER THAN DOC (SEC-1) |
| GET | `/api/v1/generated-reports/{report_id}/download` | reports | web (any) | get_current_user (/fw/modules/reports/api.py:119) | visible_roles only: company-wide file (probed 200, 21/24 workers out of scope) | WEAKER THAN DOC (SEC-1) |
| GET | `/api/v1/admin/archives` | admin-archive | A | require_role (/fw/modules/archive/api.py:34) | all (Admin only) | OK |
| POST | `/api/v1/admin/archives/generate` | admin-archive | A | require_role (/fw/modules/archive/api.py:45) | all (Admin only) | OK |
| GET | `/api/v1/admin/archives/{archive_id}` | admin-archive | A | require_role (/fw/modules/archive/api.py:60) | all (Admin only) | OK |
| GET | `/api/v1/admin/archives/{archive_id}/download` | admin-archive | A | require_role (/fw/modules/archive/api.py:75) | all (Admin only) | OK |
| POST | `/api/v1/admin/archives/{archive_id}/verify` | admin-archive | A | require_role (/fw/modules/archive/api.py:109) | all (Admin only) | OK |
| POST | `/api/v1/admin/retention/run` | admin-retention | A | require_role (/fw/modules/archive/api.py:126) | all (Admin only) | OK |
| POST | `/api/v1/admin/retention/anonymise` | admin-retention | A | require_role (/fw/modules/archive/api.py:141) | all (Admin only) | OK |
| GET | `/api/v1/scheduled-jobs` | scheduled-jobs | A | require_role (/fw/api/scheduled_jobs.py:71) | all (Admin only) | OK |
| POST | `/api/v1/scheduled-jobs/run-due` | scheduled-jobs | A | require_role (/fw/api/scheduled_jobs.py:84) | all (Admin only) | OK |
| GET | `/api/v1/background-jobs` | background-jobs | web (any) | get_current_user (/fw/api/background_jobs.py:16) | own (Admin all) | OK |
| GET | `/api/v1/background-jobs/{job_id}` | background-jobs | web (any) | get_current_user (/fw/api/background_jobs.py:35) | own (404 probed) | OK |

## Appendix B. Payroll rule and test table

_From the payroll review. Probes A, B and C are scripts kept outside the repository; all amounts and the AUDP-D950-* Tally IDs are invented._

| # | Rule (plain words) | DEC / source | Where in code | Tests | Worked example: expected → actual | Verdict |
|---|---|---|---|---|---|---|
| 1 | Salary portion = basic + special + fixed OT + bonus + telephone + housing/transport | doc 06 §2, client sheet col L | rules/payroll/salary.py:21 | tests/test_salary_rules.py::test_calculate_salary_portion; tests/test_payroll_breakdown.py::test_six_components_add_up_to_salary_portion | 1100+550+275 → 1925.00 → **1925.00** | OK |
| 2 | Gratuity = basic/365×30; leave salary = basic/12 | BR-PY-02, owner | rules/payroll/formulas.py:47,54 | tests/test_payroll_rules.py::test_gratuity_and_leave_salary_formulas, ::test_gratuity_and_leave_salary_pin_1100 | 1100 → 90.41 / 91.67 → **90.41 / 91.67** | OK. The settings `gratuity_days_per_year` and `leave_salary_divisor` are ignored (PAY-11) |
| 3 | Five company provisions, one value per country, as of the period end | DEC-39, BR-PY-03 | modules/payroll/service.py:1347-1390 | tests/test_payroll_rules.py::test_provisions_and_final_total_staff_cost | 132+65+30+550+65 → 842.00 → **842.00** | OK |
| 4 | Per-month provision = provisions + gratuity + leave salary | doc 06 §3 | formulas.py:79; service.py:1676-1683 | same | 842+90.41+91.67 → 1024.08 → **1024.08** | OK |
| 5 | Total staff cost = gross + per-month provision; HR OH 5%; final = total + HR OH | BR-PY-04, DEC-39 | formulas.py:122-146; service.py:1684-1686 | tests/test_payroll_rules.py::test_provisions_and_final_total_staff_cost | No OT or deduction: 2949.08 / 147.45 / 3096.53 → **same** | OK. The doc's "gross" is before deductions, but the code uses gross after deductions (PAY-5) |
| 6 | Gross = salary portion + OT; net = gross − missed deductions | BR-PY-04, BR-PY-09, DEC-30, doc 06 §3 | formulas.py:103-119; service.py:1664-1670 (`net_pay = gross_pay`) | NO TEST of gross ≠ net | Portion 2600, OT 125, deduction 80 → gross 2725 / net 2645 → **gross 2645 / net 2645**. Probe B E1: slip shows deduction 565.00, gross 2053.75, net 2053.75 | DOC DISAGREES (PAY-5) |
| 7 | OT rate = basic/208 × 1.25 (OT1) or × 1.5 (OT2) | DEC-01, BR-PY-05 | formulas.py:32; service.py:1658-1661 | tests/test_payroll_rules.py::test_documented_overtime_rate_example | 1100 → 6.61 / 7.93 → **6.61 / 7.93**. 40 h OT1: exact 264.42 → **264.40**, because the rate is rounded first | OK (rounding note, PAY-10) |
| 8 | OT1 = minutes past standard hours on an assigned normal day | DEC-01, doc 05 §6 | rules/attendance/engine.py:240-243 | tests/test_attendance_engine* (engine), not payroll | doc 05 ex. A: 510 worked, std 480 → 30 → **30** | OK |
| 9 | OT1 = all hours on an unassigned non-off day | DEC-01 | engine.py:236-239 | engine tests | 8 h → 480 → **480** | OK |
| 10 | OT2 = all hours on a public holiday or the worker's own weekly off | DEC-01, DEC-21 | engine.py:231-235 | engine tests | 8 h on a holiday → OT2 480 → **480** | OK |
| 11 | OT is paid only once its day is approved | DEC-01, DEC-43 | service.py:1569-1611 | tests/test_payroll_api.py::test_unapproved_overtime_issues_and_approval | E1: OT 90 min approved and OT 60 min pending → 1.50 h, 18.75 → **1.50 h, 18.75**, UNAPPROVED_OVERTIME listed | OK. But approval of a stale draft drops OT approved after the draft (PAY-3) |
| 12 | OT hours summed per day, each day rounded to 0.01 h | DEC-19 (money only) | service.py:1565,1609,1611 | NO TEST | 26 days × 10 min → 4.33 h → **4.42 h**; 26 × 5 min → 2.17 → **2.08** | WRONG (small, PAY-10) |
| 13 | Shortfall within the grace is not deducted; beyond it, whole 15-minute blocks rounded down | DEC-75, BR-PY-06 | rules/payroll/shortfall.py:15; service.py:1584-1604 | tests/test_shortfall_deduction.py::test_deductible_shortfall_minutes, ::test_draft_deducts_only_shortfall_beyond_grace_in_whole_blocks | 9→0, 10→0, 11→0, 14→0, 15→15, 37→30, 480→480 → **all match**. E1 in the draft: 37 → 30 | OK |
| 14 | An absent day is deducted in full | DEC-75 ("an absent day in full") | shortfall.py:27-28 (rounding also applies to ABSENT) | test covers 480 only | Plan 470 → 470 → **465** | DOC DISAGREES / ambiguous (PAY-12) |
| 15 | The grace is the company setting `grace_period_minutes` | DEC-75, doc 16 | engine.py:38 (default 10); modules/attendance/service.py:308-326 never passes it | NO TEST | SA setting 20 → day closed with grace 20 → **grace_minutes 10** (Probe B, E9) | WRONG (PAY-6) |
| 16 | A short day is deducted only once approved; pending days go to `shortfall_minutes_pending` and PENDING_SHORTFALL | DEC-85 | service.py:1595-1604, 2037-2058 | tests/test_shortfall_deduction.py::test_short_day_is_deducted_only_once_approved | E1 09-06, 45 min pending → pending 45, PENDING_SHORTFALL → **same** | OK |
| 17 | An ABSENT day is deducted only once explicitly APPROVED | DEC-30, owner 25 Nov | service.py:1595-1598 | tests/test_payroll_api.py (pending absence) | E1 09-07 approved, 480 → 8 h → **8 h**; E9 pending → PENDING_ABSENCE, not deducted → **same** | OK |
| 18 | Leave days never add shortfall | doc 06 §3 (v1.22.0) | service.py:1587 | tests/test_leave_working_days.py::test_draft_counts_working_days_and_caps_the_month | No overlap in E1 → OK | OK |
| 19 | Paid leave types come from the setting `paid_leave_types` (default ANNUAL, SICK) | DEC-78 | service.py:1375,1636; rules/scheduling/leave.py | tests/test_driver_sched_and_leave_pay.py::test_paid_leave_types_setting_values, ::test_draft_driver_sched_and_leave_pay_by_type | E1 ANNUAL 2 d → paid 16 h, no deduction → **16 h paid** | OK |
| 20 | Unpaid leave counts working days only (no weekly off, no holiday), each at the standard hours | DEC-80 | rules/payroll/leave.py:14; service.py:1621-1639 | tests/test_leave_working_days.py::test_leave_working_days | E1 EMERGENCY Sun 13 to Sat 19 Sep, off Friday → 6 d × 8 = 48 h, 480.00 → **48 h, 480.00** | OK |
| 21 | Unpaid leave deduction capped at the basic (208 h) | DEC-80 | leave.py:36; service.py:1642-1643 | tests/test_leave_working_days.py::test_unpaid_leave_hours_are_capped_at_the_divisor | E8 whole month, std 12 → 300 h counted, 208 deducted → 2080 → **2080, capped** | OK. The absence cap is missing (PAY-7) |
| 22 | Missed-hours deduction = missed h × basic/208 | DEC-30 | formulas.py:89; service.py:1650-1655 | tests/test_payroll_rules.py::test_missed_hours_deduction | E1 56.5 h × 10 → 565.00 → **565.00** | OK |
| 23 | Gross is never negative | (code only) | formulas.py:116-118 | NO TEST | Deduction 500 on portion 100 → 0.00 → **0.00** | UNTESTED |
| 24 | A day scheduled on a public holiday or weekly off: hours worked are OT2, and missing it is not a deduction (the day is paid, cf. DEC-80) | DEC-01, DEC-80, ADR-032 | engine.py:111, 195-196 (shortfall vs plan on every day type); service.py:1584-1604; modules/attendance/day_close.py:84-90 (skips weekly off, not holidays) | NO TEST | E2: absent on SA National Day (scheduled) → 0 → **8 h deducted (80.00)**; half day on a weekly-off cover → OT2 4 h, no deduction → **OT2 4 h + 4 h deducted** | WRONG (PAY-1) |
| 25 | A driver's plan = planned camp-to-camp minus the break; Sched uses the same plan | DEC-76 | engine.py:116-119; service.py:191-229, 1517-1532 | tests/test_driver_sched_and_leave_pay.py::test_driver_planned_minutes, ::test_draft_driver_sched_and_leave_pay_by_type | doc 05 ex. E: 720 plan, 645 worked → 75 short → **75**; Sched 2 d → 24 h → **24 h** | OK. With std < plan the same hour is deducted and lost from OT (PAY-8) |
| 26 | Plan longer than standard hours (any worker) | ADR-032 ("more hours than the standard day … warning") | engine.py:195-243 | NO TEST | Sched 10 h, std 8, worked 9 h → **60 min short AND 60 min OT1** | DOC SILENT (PAY-8) |
| 27 | Not tracked: a non-worker with no plan and no attendance has no shortfall; unpaid leave still deducted | owner 7 Dec 2026 | service.py:1549-1551, 1645-1647 | tests/test_payroll_screen_polish.py::test_draft_not_tracked_missing_salary_and_no_schedule | E6 supervisor, UNPAID Mon-Tue → not_tracked, 16 h × 15 = 240 → **240, not_tracked true** | OK |
| 28 | No scheduled work: monthly salary, NO_SCHEDULED_WORK issue | owner 7/10 Dec | service.py:2125-2141 | tests/test_payroll_screen_polish.py | E5/E7/E8 listed → **listed** | OK |
| 29 | Missing salary structure: zero cost, out of totals, issue | owner 7 Dec | service.py:1672-1689, 2080-2095 | tests/test_payroll_screen_polish.py | (covered by test) | OK |
| 30 | Salary used for a month = the latest row effective on or before the month end; a change applies from the next payroll month | DEC-06, BR-PY-01 | repository.py:433-459; service.py:1469-1471; api/salary.py:56 accepts any date | NO TEST for a mid-month row | E5: 2000, then 3000 dated 15 Sep (API 201) → Sep pays 2000 (or refused) → **3000 for all of September** | WRONG (PAY-4) |
| 31 | Mid-month joiner | doc 06 §4.6 ("handled outside the system") | service.py:1414 (join_date ignored) | NO TEST | E3 joined 21 Sep → flagged for manual handling → **full 2600.00, no issue** | WRONG / UNTESTED (PAY-2) |
| 32 | Mid-month leaver | doc 06 §4.6 | repository.py:396-412 (`is_active == True`, end date ignored); api/employees.py:603-607 | NO TEST | E4 worked 9 days, deactivated with end date 30 Sep → in the September run → **not in the run (no record, no cost, no issue)** | WRONG (PAY-2) |
| 33 | One run per calendar month and country; re-run replaces the draft; cancel; approved is final | DEC-79 | service.py:1219-1306, 2203-2247; rules/payroll/period.py | tests/test_payroll_period_month.py (3 tests + rules) | Re-run after approval → 409 PAYROLL_ALREADY_APPROVED → **409** | OK |
| 34 | Approval locks the month's attendance of the country (country of the day) | DEC-45, DEC-86 | repository.py:331-356; attendance/service.py:531-552, 749-756 | tests/test_payroll_api.py::test_approved_run_immutability | E1 09-02 locked → **locked true** | OK. But the approved draft may be stale (PAY-3) |
| 35 | Approving needs an up-to-date draft (re-run picks up new approvals) | DEC-45 ("Admin re-runs … and approves"), UI tooltip | service.py:2203-2301 (no staleness check) | NO TEST | E1 OT approved after the draft: issues go from UNAPPROVED_OVERTIME to none, approve 200 → paid 2.5 h → **1.5 h paid, day locked, re-run 409** | WRONG (PAY-3) |
| 36 | Job cost allocation by approved attended minutes, else scheduled, else none; parts add up | owner 25 Nov, DEC-59 | rules/payroll/allocation.py:13; service.py:1770-1793; rules/jobs/budget.py:277 | tests/test_payroll_cost_allocation.py::test_draft_with_scheduled_work_allocates_cost_per_worksite | 3096.53 split 600/300/100 → 1857.92 + 928.96 + 309.65 = 3096.53 → **exact** | OK |
| 37 | Supervision cost by responsibility, then the overhead pool | DEC-77 | allocation.py:37-67; service.py:142-188, 1796-1817 | tests/test_supervision_cost.py (4 tests) | Equal split when the crew has no minutes; pool basis SUPERVISION_POOL → **same** | OK |
| 38 | Country move: the run of the country on the 1st; the salary from the move date | DEC-86 | repository.py:396-412, 462-524 (`employee_country_on`) | tests/test_country_move.py::test_days_before_a_move_keep_the_old_country and others | (by tests; moves start on the 1st, so no split month) | OK |
| 39 | Country correction: allowed only while nothing depends on the country; drafts listed to re-run | DEC-87 | modules/payroll/country_correction.py | tests/test_country_correction.py (4 tests) | (by tests) | OK |
| 40 | Money half-up to 2 dp per line | DEC-19 | formulas.py:26 | tests/test_salary_rules.py::test_round_money_half_up | 0.005 → 0.01 (test) | OK |
| 41 | Absence deduction never more than the basic (as leave is) | DEC-80 by analogy; DEC-30 | service.py:1613, 1650 (no cap) | NO TEST | E7 std 12, absent every working day: 300 h → **3000.00 deducted from basic 2080**, gross 120.00; E8 same month on unpaid leave keeps 1040.00 | DOC SILENT (PAY-7) |
| 42 | Standard hours 10/12 h: an unpaid day = std hours × basic/208 | DEC-30, DEC-80 | service.py:1634 | NO TEST | std 12, basic 2080: one day → 120.00 (1/26 of basic = 80.00) | Per DEC, owner question (PAY-7) |
| 43 | Payslip (worker) shows salary, OT, deduction, gross, net | doc 06 §4 end, DEC-47 | service.py:2304-2347 | tests/test_payroll_api.py::test_worker_mobile_own_approved_payroll | E1 slip: portion 2600, OT 18.75, deduction 565, **gross 2053.75 = net 2053.75** | DOC DISAGREES (PAY-5) |

Rules checked: 43. Rules with NO TEST: 12 (rows 6, 12, 15, 23, 24, 26, 30, 31, 32, 35, 41, 42).
