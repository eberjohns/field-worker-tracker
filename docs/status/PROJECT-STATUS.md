# Project status

**The living status document.** It replaces `handover-2026-11-19.md` and `handover-addendum-batches-8-10.md` (now in `../archive/`). **Every batch PR updates it**: what's built, the queue, the open questions.

_Last updated: 31 Dec 2026, v1.94.0 (`fix/escalation-filter`)._

## 0. Handover for the next developer (17 Dec 2026)

This section is the starting point for a developer carrying on **without Claude**. Read it with [`docs/SYSTEM-MAP.md`](../SYSTEM-MAP.md), which shows how the system fits together: modules, the main flows with their tables and jobs, where each rule lives, and the country model. The rest of the file keeps the detail: the owner's confirmations (§1), what's built (§2), the queue with every fix's history (§3), the open questions (§4), the environments (§5) and how to run things (§6).

### 0.1 Where things stand
- **Version 1.83.0** on `main`, deployed to the client's server, `https://fieldtracker.italianplanters.com/` (`APP_ENV=staging`, DEC-84). The phone app's API is `…/api`; the app is built by another team (`docs/mobile/handover-v2.md`, contract 1.5.2).
- **Stack:** FastAPI and async SQLAlchemy (`backend/`), React and TypeScript (`web/`), PostgreSQL 16 + PostGIS. Architecture: doc 13. Module layers are enforced by import-linter (`[tool.importlinter]` in `backend/pyproject.toml`).
- **The source of truth:** the owner's confirmations in §1 win over the requirements doc and the v1.0 PDFs; then `docs/decisions/decision-register.md` (DEC-01 … DEC-90). If two documents disagree, ask the owner.
- **Built:** everything in §2. The pre-pilot audit fixes done: DOC-1, PRIV-1 + SEC-1, MOB-2 + MOB-3, PAY-3, PAY-1 (overtime and paid days off), PAY-2 (joiners and leavers), contract 1.5.2, REL-2 + REL-3 (failed jobs and backups on the dashboard), and REL-1 + PRIV-11 docs (§3 item 20).
- **For the pilot:** the user guides and the pilot plan are in [`docs/user-guide/`](../user-guide/README.md).

### 0.2 Open audit findings
All of them, with ID, suggested fix and effort, are in [`open-audit-findings.md`](open-audit-findings.md) (generated from the audit report, which has the evidence). The owner skipped the Medium and Low findings before 17 Dec. **The Critical and High ones still open, in the suggested order:**

| # | ID | What | Suggested fix | Effort |
|---|---|---|---|---|
| 1 | **PERF-1** | The yearly purge can't finish: five foreign keys to `mobile_event_logs` have no index | A migration adding the five indexes (concurrently), with a purge test on realistic volumes. **Before 1 Feb 2027**, the first day 2025 can be purged (§3 item 21) | S |
| 2 | **PRIV-5** (Medium, but dated) | The purge aborts while a worker's last known position points at an event of that year; events are purged by UTC year, visits and gaps by local date | Clear or move the last-known-position link before the purge; purge by the same local-date rule everywhere. **Before 1 Feb 2027**, with PERF-1 | M |
| 3 | **FE-4** | The web never refreshes its token: users are signed out about hourly and lose unsaved work | Use `/auth/refresh` before the token expires (one refresh at a time), and keep the form state on a 401 | S–M |
| 4 | **PERF-2** | The yearly archive builds the whole year in memory, on the event loop | Stream it in chunks, off the event loop; measure with a year of data | M |
| 5 | **TEST-4** | Import rollback and the import error report are never tested | Tests for both | S |
| 6 | **REL-1** (docs done) | Backups only on the same server, once a day | **Client:** an off-server bucket (`BACKUP_REMOTE`, runbook 11 §5.2, the code is ready), and backups every 6 hours if the cost is small (`BACKUP_CRON`) | S (client) |
| 7 | **PRIV-11** (docs done) | The server's country and the Saudi transfer basis are not recorded | **Owner and counsel** (O16); then update the legal docs | decision |
| – | **MOB-8** (Medium, queued by the owner) | `GET /mobile/me/payroll` skips the phone sign-in checks | Use the mobile auth context; a short mobile note, no contract change | S |

Also low but known: `test_migration_0034_scrubs_stored_default_passwords_once` failed once in a full run and passed on re-run; find the cause (§3 item 20).

### 0.3 Open items for the owner, the client and the mobile team
- **Owner:** O1–O9 and O12–O16 in §4 (Google billing, payroll rules, onboarding with the shared password, privacy with counsel).
- **Client:** C1–C7 in §4 (provisions, grades, legal review, shortfall and leave pay). Plus the **off-server backup** and the **recovery point** they accept (doc 14 §5).
- **Mobile team:** M1–M5 in §4, and the checks and questions in `docs/mobile/handover-v2.md` §16–17.

### 0.4 Monitoring
- **UptimeRobot** checks `https://fieldtracker.italianplanters.com/health`. **The owner set it up; it is not in the code.** It alerts the owner when the site or the API stops answering. `/health` doesn't check the database; adding a second monitor on `/health/ready` would catch a database outage.
- **In the app** (v1.82.0): the Admin dashboard's red **System needs attention** banner lists a stopped job runner, failed or late timed jobs, a failed or late backup, and worker-days a day close couldn't calculate. Settings › System shows every job's last success and failure.
- **Not monitored:** disk space, error rate. No email (it needs an SMTP account).

### 0.5 Deploying and rolling back
- **Merges to `main` go to the Render demo** (demo data only, our internal test environment; runbook 09). Render deploys main by itself; Actions › **Render demo check** confirms the new version is up and working.
- **The client's server gets tagged releases only, by hand** (owner, 22 Dec 2026; checklist: **runbook 13**). Actions › **Release to the client server**, version `vX.Y.Z`: it checks the tag, the client's release notes (`docs/releases/vX.Y.Z.md`) and CI, then runs `infra/deploy/deploy.sh` through the deploy gate. That takes a backup first (`predeploy/`), refuses to go back past a migration, builds, migrates, starts, runs the smoke test, and writes a **deploy summary** (each scheduled job's status, one-off counts) in the run's page. After a good deploy the GitHub Release is published with the notes.
- **Deploy staging (automatic)** is off, ready for a future staging subdomain (runbook 13, last section).
- **Never change the server by hand** unless the owner agrees: no SSH from development machines; the deploy pipeline is the way in (CLAUDE.md).
- **After every merge:** read the Render demo check. **After every release:** read the release run's deploy summary: every job `ok`.
- **Rollback** (runbook 11 §4):
  - *No migration in the release:* run *Release to the client server* with the previous release's tag.
  - *A migration ran:* restore the backup taken just before the deploy (runbook 11 §5.5), then deploy the previous commit; or fix forward with a new PR (often better for small problems). Decide with the owner: entries made after the backup are lost.
- **Backups and restores:** runbook 11 §5 (daily at 02:30, the monthly `restore.sh drill`, a real restore keeps the old database renamed).
- **Production** waits for a second hostname (DEC-84; runbook 12). The Deploy production workflow is off.

### 0.6 Running the code and the tests
1. **Database:** `docker compose up -d db` from the repo root (container `field-worker-tracker-db-1`). Don't use `infra/docker-compose.yml` for this. `fw_db` is the owner's demo data: never run tests or tools against it.
2. **Backend** (`backend/`, Python 3.12 with `uv`):
   - `uv run pytest` (about 680 tests, 4 minutes). The tests switch to the `fw_test` database by themselves, then drop and rebuild it at the start of each run. Don't run two test runs at once.
   - `uv run ruff check .`, `uv run ruff format --check .`, `uv run pyright`, `uv run lint-imports`, `uv run alembic check`.
   - On Windows set `UV_LINK_MODE=copy`. Pyright may need `NODE_OPTIONS=--max-old-space-size=4096`.
3. **Web** (`web/`, pnpm): `pnpm run lint`, `pnpm run test`, and `VITE_GOOGLE_MAPS_API_KEY= VITE_GOOGLE_MAPS_MAP_ID= pnpm run build`. On a machine short of memory: `node --import ./scripts/register-ts.mjs --test --test-concurrency=2 "src/**/*.test.ts" "src/**/*.test.tsx" "scripts/*.test.mjs"`.
4. **After an API change:** from `backend/`, `uv run python ../tools/export_openapi.py --out openapi.json` (the repo-root tool, not `backend/tools/`), then `pnpm run codegen:api` in `web/`. CI fails when `openapi.json` is stale. If the mobile part changes (`--tag mobile`), that is a **contract change**: stop and agree it with the owner and the mobile team.
5. **Deploy files:** `bash infra/deploy/check.sh` (set `MSYS_NO_PATHCONV=1` in Git Bash).
6. **CI** runs all of the above plus migrations and security scans on every PR.

### 0.7 Working rules
- **One branch and one PR per change**, from the latest `main`; the owner merges. Every PR updates this file and the CHANGELOG.
- **Versions:** the pre-commit hook (`tools/version.py auto`) bumps the version (minor on a new branch, patch after) and stages the version files. Set `backend/uv.lock`'s own version line (around line 228) to the same version by hand before committing, and use it as the CHANGELOG heading.
- **The repository is public:** never commit real worker names, salaries, client files (`docs/reference/client-files/`, git-ignored) or secrets. Use Tally IDs in docs and tests.
- **The phone app is another team's:** never change it here; anything that affects it gets a note in `docs/mobile/` and, for the contract, the owner's approval.
- **Business rules the docs don't answer:** ask the owner; record the answer in §1 and the decision register.
- The project's step-by-step skills are in `.agents/skills/` (add an endpoint, a migration, a dependency…), and the rules in `.agents/rules/`.


## 1. Owner confirmations (18–19 Nov 2026 and later)

These win over `docs/reference/field_workforce_system_requirements.md` and the v1.0 PDFs wherever they disagree (CLAUDE.md, "Source of truth"). Each is also a row in [`decision-register.md`](../decisions/decision-register.md).

| Topic | Confirmed rule | DEC |
|---|---|---|
| Overtime | OT2 = all hours on a public holiday or the worker's own weekly off, nothing else. OT1 = hours past standard hours on any other day, including stacked remote work; a day worked with no planned job is all OT1. OT is reviewed before payment | DEC-01 |
| Deductions | Missed hours at basic / 208 per hour; unpaid leave and approved ABSENT days are deducted | DEC-30 |
| Salary and cost data | Admin only: salaries, payroll, budgets, cost reports. Exception (15 Dec): a person's data export of their own record includes their own pay | DEC-47 |
| Roles | Supervisor: view only plus requests (leave, reassignment, explanations, comments). Superintendent: edits the plan, approves and rejects. Engineer: approves and rejects, manual attendance times in scope. Admin: everything; a standalone account (ADR-023) | DEC-10, DEC-57 |
| Settings, holidays, consent notices | Admin only to change; everyone else reads (30 Nov) | DEC-67 |
| Admin-only actions | Only Admin creates worksites and employees, runs imports, adds groups and zones, deactivates or reactivates anything (23 Nov) | DEC-61 |
| Scope | Worksite-based: a supervisor sees their assigned worksites; superintendents and engineers see their supervisors' worksites; a site-day is visible to the supervisors of that site; reassignment destinations list all worksites | DEC-57 |
| Crew structure | A worker has exactly one supervisor; superintendents and engineers attach to supervisors only | DEC-10 |
| Breaks | Crew break, unless a season or Worksites rule that day has a longer one; an Employee or Drivers rule's break wins; else the rules' break (longest on a mixed day), else the company default (2 Dec) | DEC-03, DEC-41, DEC-71 |
| Drivers | Measured camp to camp, minus the break | DEC-49 |
| Jobs | One job number per job; a PERMANENT job fills the day; REMOTE jobs stack while hours remain | — |
| Payroll formulas | Gratuity = basic / 365 × 30; leave salary = basic / 12 | — |
| Import | The fixed template only; no column mapping | DEC-65 |
| Maps | Google Maps only; MapLibre, MapTiler and Nominatim removed (25 Nov) | ADR-033 |
| Holidays on phones | Holiday add, move and remove reach phones on the next incremental sync, with the snapshot's day plan; removing one never marks anyone off (30 Nov) | DEC-69 |
| Working on a holiday | A worker scheduled on a public holiday gets a working day on the phone (times and alarm) flagged as a holiday; phone times follow attendance's time-rule resolution and crew break (30 Nov) | DEC-70 |
| Standing assignments on holidays | Scheduled as normal (OT2), like Base Planner templates (30 Nov) | ADR-032 |
| Time rules on phones | Create, edit, deactivate and import re-send the affected working day plans on the next incremental sync (30 Nov) | DEC-70 |
| Security must-fix (audit #65) | Stored copies of the default password (audit entries, import rows, replaced setting versions) are scrubbed by a migration. The default password is never returned by any API; Admin sees it masked with Change, other roles not at all. An account still on a default can only change its password (server-enforced on every web route). Workers can't use the web API. Pay and cost settings are Admin-only to read. The roster and its export follow DEC-57. Staging and production refuse development or short secrets (2 Dec) | — |
| Countries and accommodations | One central country list (code, name, time zone, currency, default weekly off, map area) read by everything; adding a country = one entry plus a constraint migration (doc 16 §5). An employee/worksite country difference is a warning, never a block: both planners, reassignment preview, wizard supervisor pick, import preview. Unused CountryRulePack classes deleted. New accommodation (Admin, Engineer; location on the map or typed, then the boundary). (7 Dec) | DEC-73 |
| Default password, one server, form fixes | One company default password again (set by Admin in Settings › Passwords, hash only; new, imported and reset accounts use it and must change it; changing it moves everyone still on it; no slips). One server for every country: day close and pending visits per country at its own midnight (L3 fixed); country stays a rule selector, not a filter. Wizard without renewal label and manual budget. Accommodation form without location, next code suggested. Add employee trade from the managed list only. My Location ignores internet guesses. Live Map place search. Demo generator gives pending visits every status (7 Dec) | DEC-74 |
| Payroll screen | Std / Worked shows "Not tracked" for a non-worker with no plan and no attendance that month (no shortfall; unpaid leave still deducted; DEC-49 kept). A record without a salary structure has no cost (shown "—", flagged) and is left out of the cost totals until a salary exists. New draft issue: workers with no scheduled work this month (7 Dec) | — |
| Shortfall and drivers (October review) | Per day, payroll deducts no shortfall within the grace and only whole 15-minute blocks, rounded down (settings `shortfall_grace_applies` true, `shortfall_rounding_minutes` 15; **pending client confirmation**). A short day is deducted only once its review is approved, like absent days and overtime; until then the draft lists it under pending review (DEC-85, owner 11 Dec 2026, pending client confirmation with C5). A driver's plan is the planned camp-to-camp day minus the break (confirmed 7 Dec) | DEC-75, DEC-76, DEC-85 |
| Supervision cost | A non-worker with no hours of their own is costed to the worksites they answer for (supervisor: assigned sites; superintendent or engineer: their supervisors' sites), weighted by crew attended minutes; no worksites: the overhead pool, by each site's share of worker cost. In budget vs actual the real cost replaces actual = planned on budget-only lines of the same staff type (counted once); no matching line: *Supervision, unbudgeted*. Shown in budget vs actual, planned vs actual and Job Costing (8 Dec) | DEC-77 |
| Driver Sched, leave pay | Payroll's Sched for a driver is the planned camp-to-camp day minus the break (DEC-76). Paid or unpaid leave is a setting per leave type (`paid_leave_types`, Settings › Leave Types, Admin only); defaults: annual and sick paid, emergency, unpaid and other unpaid (**pending client confirmation**, C6) (8 Dec) | DEC-76, DEC-78 |
| ~~Temporary passwords~~ (replaced by DEC-74) | No company default password. Every account gets its own random temporary password: shown once to Admin (Add employee, Reset password) or downloaded once as printable slips per supervisor plus CSV (after an import; Crew first passwords). Never stored in plain text, logged or audited; changed at first sign-in on web and phone; expires after 7 days. Imports make accounts for every role, awaiting the hand-out; phones no longer auto-provision. Setting deleted (migration 0035). Contract 1.4.0, behaviour only: the app needs no change (2 Dec) | DEC-72 |
| Payroll period (audit 9 Dec, H1, O9) | A payroll run is always one calendar month of one country; the Generate dialog asks only for the month; the server refuses any other period, a second run for an approved month and any overlap with another run of the country; a month's draft can be re-run or cancelled (kept as CANCELLED, ignored elsewhere), an approved run is final (9 Dec; payroll period PR) | DEC-79 |
| Unpaid leave (O7) | Unpaid leave deducts working days only (not the employee's weekly off or their country's public holidays); the leave deduction never exceeds the month's basic (**pending client confirmation**, C7) (9 Dec) | DEC-80 |
| Clear Database (O8) | Off in production (`APP_ENV=production`: API refuses, tab hidden); local and staging keep it (9 Dec) | DEC-81 |
| Payroll draft (H6) | Stays manual: Admin creates it; from the 1st of each month the Dashboard shows Admin a reminder per country until last month's draft exists; docs corrected (2 Dec; correctness PR) | DEC-45 |
| New worksite and time rules (F1) | A new worksite is offered the active Worksites time rules; same job kind ticked by default in the wizard; an import warns per new site about the same-kind rules it isn't in (2 Dec) | — |
| Managed lists (#63) | Usage counts in the deactivate confirm count active records only; deactivating a budget-only role leaves the budget-only setting unchanged, and the confirm says so (2 Dec) | — |
| Time rule levels | Employee > Drivers > Worksites > Company season > Company default; no team or outdoor/indoor rules (migrated); mixed day: start from the first site, end from the last, longest break; Admin edits company, season and drivers rules, Engineers and Superintendents worksite and employee rules in scope; no change inside an approved payroll month (2 Dec) | DEC-71 |
| Environments and releases | VPS: production (`fwt`, `tracker.<domain>`) and staging (`fwt-staging`, `staging.<domain>`, demo data only) from the same repository behind the edge proxy. Every merge to main deploys to staging by itself (GitHub Actions, after CI); production only by hand (Deploy production workflow, a version): tagged `vX.Y.Z` on what staging runs, backup first, smoke test after, rollback documented. Render + Neon stays as a staging / demo site, demo data only; Clear Database stays on there (`APP_ENV=staging`) (10 Dec) | DEC-82 |
| The client's server | `https://fieldtracker.italianplanters.com`: the host's nginx (Certbot, shared with other sites) in front of rootless Docker as `fielddev`, project `field-worker-tracker` (`docker-compose.vps.yml`), existing volumes kept. **Runs as staging** (`APP_ENV=staging`): every merge to main deploys there. Production promotion waits for a second hostname. Phone base URL `https://fieldtracker.italianplanters.com/api` (10 Dec) | DEC-84 |
| Timed jobs on Render | `RUN_SCHEDULER_IN_API=true`: the API runs the jobs under an advisory lock and catches up missed days on wake; production keeps the worker container (30 Nov) | — |
| A worker's country (11 Dec) | A move to another country starts on the 1st of a month, never in the past, with the salary in the new currency; past days and payroll keep the old country (DEC-86). A country entered by mistake is corrected in place, only while the worker has no attendance, phone events, approved payroll or move; draft runs are listed to re-run; the Profile shows the salary in the new currency with a confirmation, and the import lists each correction by name with "salary now read in <currency>, check it" (DEC-87) | DEC-86, DEC-87 |
| Joiners and leavers (15-16 Dec) | Paid the calendar days employed, from the join date up to the last working day: fixed monthly pay (basic and every fixed allowance) and employer provisions x days employed / days in the month; hourly rates on the full basic. A worker deactivated before the draft is in it; the draft lists joiners and leavers as information. The end date is the last working day everywhere (the deactivation dialog asks for it); end dates saved by earlier deactivations move back one day (one-off) | DEC-90 |
| Grade codes by designation (2 Jan 2027) | A designation's grade level filters its Grade Code dropdowns to that level and the next existing level below and above (Team Leader G3: G2–G4). Default levels: G1 Gardener Helper, Gardener - Hand Watering; G2 Gardener Expert, Irrigation Technician, Palm Tree Technician; G3 Team Leader; G5 Foreman Without DL, Supervisor; G6 Foreman With DL; G7 Superintendent; G11 Admin; G16 the engineers and Commercial - QS; G20 Project Manager. The Admin changes them in Managed Lists | DEC-92 |
| Accommodation by role (2 Jan 2027) | A new Worker needs an accommodation answer: a camp or Self accommodation (import `SELF`); Supervisors, Superintendents and Engineers may be left without one. Self is stored as no accommodation | DEC-93 |
| Role fit (2 Jan 2027) | Designated Driver: Workers, Supervisors, Superintendents only. Each designation lists the roles it fits (Settings › Managed Lists; none = every role); seed defaults: worker trades → Worker; Foreman With/Without DL → Worker, Supervisor; Supervisor; Superintendent; engineers, Commercial - QS, Project Manager, Admin → Engineer | DEC-94 |
| Explanation beyond limits (2 Jan 2027) | Worked vs required, start, end and break: 15 min each way by default, per country (Settings). Beyond one, approval waits for an Explanation comment by the supervisor or anyone above; rejecting doesn't | DEC-95 |
| Out of scope | Transport (DEC-44), email (DEC-62), weekly scorecard (DEC-63), push in v1 (DEC-64), column mapping (DEC-65) | |

## 2. What's built (by area)

PR numbers are GitHub pull requests; versions are in `CHANGELOG.md`.

| Area | What works | References |
|---|---|---|
| Foundation | FastAPI modular monolith, PostgreSQL/PostGIS, Alembic (head `0033_time_rule_levels`), import boundaries, CI | PR #1, ADR-001/002/010 |
| Access and people | Fixed roles, one login per person (username = Tally ID), standalone Admin, default password with forced change and expiry, Admin reset (re-locks the expiry window), login lockout 5 tries / 15 min with Admin unlock, Users page with names | PR #2, #19, #44, #47; DEC-53, DEC-66, ADR-023 |
| Crews and scope | Fixed crew hierarchy; worksite-based scope applied to every list, planner and report | PR #18, #23, #25, #36; DEC-10, DEC-57, ADR-024/027 |
| Settings and time rules | Effective-dated company settings, time rules by level (Company default, season, Worksites, Drivers, Employee; one resolver for attendance, phone and planner; Time rules sections on worksite and employee pages; DEC-71, v1.45.0) with check tool, public holidays (year and month views, ranges, moon-sighting flag, payroll-lock check; PR for Batch 10 C), managed lists (staff types, grade codes), consent notices | PR #3, #29, #30; DEC-03, DEC-60, ADR-008/012/030; [`16-company-settings.md`](../16-company-settings.md) |
| Import | Master Data Import from the fixed template (15 sheets, preview, commit, rollback), Leave sheet, Worksite_Supervisors, salary revisions | PR #4, #25, #39; ADR-013; [`11-import-pipeline.md`](../11-import-pipeline.md) |
| Worksites and jobs | Add Worksite wizard, job items with frequencies and occurrences, boundaries on Google Maps with usage counter and soft limits, boundary queue, Schedule calendar tab with day statuses (Batch 10 C) | PR #5, #22, #32, #43; ADR-029, ADR-033 |
| Budgets | One budget rule, live man-hours (and cost for Admin), worksite totals, planned vs actual per item and month | PR #28; DEC-59 |
| Planning | Base Planner templates materialised 4 weeks ahead, Operational Planner, staffing gaps with extra-staff rows, assignments export/import (add only) | PR #6, #39, #47; ADR-014/015/032 |
| Leave and approvals | Leave with cover, temporary reassignments, approvals inbox with counts and paging, cover availability | PR #7, #36, #47; ADR-016 |
| Mobile contract | Auth, device binding, consent, snapshot/delta sync, event batches, payslips; rev 1.3.0 (30 Nov: holiday fields on DAY_PLAN, DEC-70); holiday and schedule day plans in the change log match the snapshot (DEC-69, note of 30 Nov) | PR #8, #17, #44, #45; [`mobile/README.md`](../mobile/README.md) |
| Attendance | Events → enrichment → visits and gaps → versioned calculations; review and decisions; ABSENT at day close; manual times (Admin, Engineer in scope) | PR #9, #21, #39; ADR-005/018 |
| Live and follow-up | Live map with SSE, pending visits (explain, reschedule, close, escalation), dashboard alerts | PR #10, #47; ADR-019 |
| Payroll | Month-end draft as a background job, OT1/OT2, deductions, provisions, approval lock, job cost allocated by approved attended hours (shared with planned vs actual), budget vs actual, worker payslips | PR #13, #33, #34, #42, attended-hours PR; ADR-020 |
| Reports | 15 reports in SQL with Excel export, month-end package (11 reports), generated history | PR #14, #42; ADR-021; [`12-reports.md`](../12-reports.md) |
| Hardening | Archive and retention tools, anonymisation, audit log, backup/restore drill, performance work (gzip, caching, code splitting) | PR #15, #35, #36, #41; ADR-022 |
| Web UI | Component layer `web/src/ui`, one date picker, dialogs and toasts, `/dev/ui` gallery; Batch 10 C: success/confirm/error dialogs, type-to-confirm on irreversible actions, 5 s toasts, side panel, empty states and skeletons on every list, status colours from the mockups | PR #38, #40, Batch 10 C; ADR-031 |
| Demo | Demo import (mock people), activity generator with planted scenarios, simulator routes | PR #26, #37; runbook 07 |
| Deployment | Render: static web `field-worker-tracker-1`, backend `field-worker-tracker-2` (free plan, runs the timed jobs itself with catch-up on wake); Blueprint for new environments; Settings → System shows the scheduled jobs. The client's server: `docker-compose.vps.yml` (migrator, worker, backups, health checks), the host nginx site, deploy pipeline as `fielddev`, smoke test | PR #46, #80, this PR; runbooks 09 and 11; DEC-82, DEC-84 |
| Client documents v1.1 | `docs/v1.1/`: SRS, architecture and database schema, each with "changes since v1.0"; numbered docs 01–07, 12–14 and 17 corrected against the code; Procrastinate removed (`tzdata` pinned) | Docs PR (30 Nov) |

**Open PRs:** the audit PR #65 (`docs/audit-2026-12-01`, findings only, v1.47.0). #61, #63, #64 and #66 are in `main`. From now on every PR branches from the latest `main` and targets `main` (owner, 2 Dec); no stacking.

## 3. What's left (the queue, in order)

**The plan from 22 Dec 2026 (owner; the Claude plan extended a month).** Goal: every function correct, tested end to end, documented, and delivered to the client as tested releases. One small PR at a time from the latest main; a report after each; the owner merges before the next starts. It comes before the older items below.
- **Phase 0, foundations:**
  - 0.1 **release process** (#103, merged 22 Dec, v1.84.0; DEC-91; the first Render demo check passed: 1.84.0 up, database, site, `/api` rewrite, `APP_ENV` now staging): merges to main go to the Render demo, with a check workflow; the client's server gets tagged releases by hand with client release notes (`docs/releases/`); release checklist runbook 13; the automatic deploy kept, off, for a future staging subdomain;
  - 0.2 **`docs/SYSTEM-MAP.md`** (#104, merged 22 Dec, v1.85.0): modules and their tables, the main flows (employee setup, sites, schedules and day plans, phone events, attendance, day close, approvals, payroll, reports, archive) with their tables, jobs, events and rules linked to the DECs, and the country model. `CLAUDE.md`, `AGENTS.md`, the documentation rule and the finish skill say to read it with §0 every session and update it with any flow change;
  - 0.3 **the golden-month test** (#105, merged 22 Dec, v1.86.2; `docs/testing/golden-month.md`): Saudi Arabia, August 2026, one site and camp, a supervisor, a driver and four workers (a joiner with a day close absence, a leaver, a worked holiday plus unapproved overtime, a short day approved after the draft); setup, phone sign-in and events, day close, approvals, draft, the stale refusal, re-run, approve, the payslip and all 15 reports in every format, against hand-worked hours and money. **It found the release 1 variation bug:** the Daily Attendance report computes the variation again from the time rule's site hours, so a driver shows +120 (engine 0) and a worked holiday 0 (engine +480); the test is xfailed on exactly those rows until release 1 fixes it. The Daily Attendance Excel failure the client saw does **not** reproduce with these filters (release 1 looks for the data or filters that cause it). Also in it: the Render demo check never waits for the deploy (it had blocked Render's *After CI Checks Pass*, so the demo stayed on 1.84.0 after #104);
  - 0.4 **Playwright end-to-end tests** (#106, merged 22 Dec, v1.87.2; `web/e2e/README.md`; workflow *E2E*): the docker stack with the demo data (reset, the demo workbook imported through the API, the generator from the first day of last month); sign-in and the main screen with its menu for Admin, engineer, superintendent and supervisor; an employee added; an attendance day approved; last month's payroll drafted and approved; every report in every format downloaded. Fails on console errors, page errors and API 5xx; screenshots, report and traces kept as the *e2e-results* artifact. **From now on every screen change adds or updates a Playwright test, with before/after screenshots in the PR.** It found three things (release 1 unless said): (1) **report exports are broken on the client's server, two ways**: in the docker image (since 2 Dec, 8c6a685) every export answers **500** because the storage adapter always creates a fallback folder in the code directory (`adapters/storage/local.py`, `/app/src/storage`), which the unprivileged API user can't write (very likely the client's "An unexpected error occurred"); and where an export works, its `download_url` misses `/api/v1`, so the page saves the web page instead of the file (since 16 Nov). The test is an expected failure on exactly these until release 1, which fixes both first; (2) the attendance decision comment isn't shown anywhere in the day's drawer after approving; (3) Add Employee allows no join date, and such a person is then paid in full for earlier months (a new worker added today appears in November's payroll), a business rule to confirm.
- **Release 1.0 (owner, 22 Dec: the first release 1 PR, on its own, released to the client right away):** report downloads (`fix/report-downloads`, v1.88.0, notes `docs/releases/v1.88.0.md`):
  - the storage adapter no longer creates or writes the old fallback folder in the code directory, which failed for the image's unprivileged user and made every export answer 500 since 2 Dec;
  - export links carry `/api/v1` (one helper for both links the server builds; the web builds all its other links with `/api/v1` already);
  - the reports e2e test no longer allows these.
  Months approved between 2 Dec and the update have no stored month-end reports (the notes say so).
- **The Render demo deploys again** (`fix/demo-deploy`, v1.89.1, owner 30–31 Dec). The demo stayed on 1.87.2 and the scheduled *Render demo check* failed from 22 Dec 10:38 on. Three causes:
  - **Every endpoint answered before its commit:** FastAPI ends a `yield` dependency after the response unless it is `scope="function"`, so `get_db` committed after the 200 went out. The *E2E* run on #107's merge signed in a role user one second after the import and missed the account, the run failed, and Render (*After CI Checks Pass*) skipped the commit. Now all 255 uses are `Depends(get_db, scope="function")`, with `test_db_session_scope.py` checking every route. The same race could make a save look lost on reload, and could report success for a commit that then failed.
  - **The demo never migrated:** the service used the image's own start (uvicorn only), so its database stayed on 0035 from 10 Dec while the code needed 0041, and every sign-in answered 500 (`user_sessions.family_id`). Applied by hand on 30 Dec with the owner's permission (0036 → 0041). The runbook's `sh -c "... && ..."` command then failed on Render, which ran it without a shell. Now `dockerCommand: python tools/render_start.py` migrates, then starts uvicorn (runbook 09 §2).
  - **Nothing noticed:** `/health/ready` now reports `migration` and `migration_head`, and the demo check fails when they differ. When the demo is behind, it also names the failed checks on main's latest commit (runbook 09 §6 step 6).
- **Release v1.90.0 (owner, 31 Dec: v1.89.1's fix as a client release on its own):** notes `docs/releases/v1.90.0.md`. Saves are confirmed only after they're stored; demo fixes not mentioned. The same code as 1.89.1, versioned 1.90.0 because the notes' commit is the tagged one. v1.88.0 went to the client on 30 Dec (smoke test passed). After #108 the demo deployed 1.89.1 and the demo check passed with migrations 0041.
- **v1.90.0 released to the client on 30 Dec** (run 52826044668): 1.88.0 → 1.90.0, smoke test passed, every job ok.
- ***Refresh Render demo*** (`feat/refresh-render-demo`, v1.91.0, owner 31 Dec; runbook 09 §9.1). A manual workflow that fills the demo with the E2E run's data (the shared `.github/actions/demo-stack`).
  - **How:** built on the runner, then copied to Neon in one transaction.
  - **Refuses:** unless the input is `REFRESH`, the demo API answers staging with the same migration head, and the database is a Neon host.
  - **Passwords:** the Admin and role users' and the default/worker one come from the `render-demo` environment's secrets. Set up by the owner; first run on 31 Dec (run 52953317368): migrations 0041, ADMIN001 signs in, 32 employees.
- **GitHub Actions on Node 24** (`chore/actions-node24`, v1.92.0; audit TEST-9): every action at its newest major, pinned by commit SHA (checkout v7.0.1, setup-node v7.2.0, upload-artifact v7.0.2, setup-uv v10.4.2, pnpm/action-setup v6.1.1). CI now has a read-only token, job timeouts and concurrency (an older run of the same branch or pull request is cancelled; never on main).
- **Release 1: the variation bug** (`fix/variation-sign`, v1.93.0; client feedback 22 Dec, "−9 h for an 8 h plan"). The Daily Attendance report's *Var. Worked Time* is now the engine's variation (worked − required), the one behind grace, flags and approvals and on the web's day details; it used to be worked minus the time rule's site hours. The golden-month test's xfail is gone: every report row must match the hand-worked days. **Open, for the owner:** the report's *Planned Worked Time* column (and the web table's) still shows the time rule's site hours, so on a driver's day or a holiday it differs from the required time behind the variation.
- **Release 1: pending-visit escalation** (`fix/escalation-filter`, v1.94.0; client feedback 22 Dec). The *3+ Days Escalated Only* filter was ignored by the API, and the list, dashboard count and report each had their own rule. Now one rule, `VisitEscalation`: OPEN and at least `pending_visit_escalation_days` (3) past due, in the worksite's country date; the filter works in SQL and its label shows the setting. The import template's example said 7; now 3. **For the owner:** if the client's server has the setting at 7 (from the template), Settings shows it; 3 is the documented value.
- **Release 1: report dates** (`fix/report-dates`, v1.95.0; client feedback 22 Dec, "Invalid report generation date"). An export with a date it couldn't read failed inside the job as a 500 ("An unexpected error occurred"), on every date report and format. Now every run and export answers 422 `INVALID_REPORT_FILTERS` with a clear message for an unreadable date, From after To, over 366 days, attendance history starting after today, or a bad month; the Reports page blocks a reversed range and shows the message. Valid dates with no data still give a file. The year list now follows the current year.
- **Release 1: approval only after the day** (`fix/approval-after-shift`, v1.96.0; client feedback 22 Dec, "Premature attendance approval"). A day is approved or rejected only from its scheduled end (planned return to accommodation, else last site end) plus its grace minutes, in the employee's country time; overnight shifts the next morning; no scheduled times at the end of the date. Earlier: 409 `DAY_NOT_OVER`; the drawer and the Approvals page say from when.
- **Release 1: approver details** (`feat/approver-details`, v1.97.0; client feedback 22 Dec). The day's *Review & Comments* tab lists each decision with the approver's name, designation (Trade/Designation, else the role), date and time in the employee's zone, and the decision comment (the owner's answer of 22 Dec). The API's "Reviewer" and "User" placeholders are gone.
- **Release 1: Settings side menu** (`feat/settings-side-menu`, v1.98.0; client feedback 22 Dec, Settings scrolling and the hard-to-find default password). The tab strip is replaced by a grouped side menu with every section in view; Passwords is under *Access & privacy*; `?tab=` follows the open section.
- **Release 1: sticky tables** (`feat/sticky-tables`, v1.99.0; client feedback 22 Dec, horizontal scrolling across pages). Long lists scroll inside a box that fits the window (sideways scrollbar always on screen and shown), with the header row and first column fixed: Employees, Attendance, Reports, Payroll, Pending Visits, Approvals, Documents, Users, Devices, Audit Logs.
- **Release 1: employee search** (`feat/employee-search`, v1.100.0; client feedback 22 Dec). Employees' search has its own full-width line, a clearer box and a clear (x) button; Esc clears. New `ui/SearchField`.
- **Release 2: mandatory explanation beyond limits** (`feat/supervisor-comment-limits`, v1.106.0; client feedback 22 Dec, owner 2 Jan 2027, DEC-95). Four per-country limits, 15 min each way (worked, start, end, break); approval waits for an Explanation comment by the supervisor or anyone above. Migration 0044. **Found, not fixed:** the engine never reads the `grace_period_minutes` setting; it always uses 10 (`modules/attendance/service.py` builds the inputs without it).
- **Release 2: role and designation combinations** (`feat/role-designation-rules`, v1.105.0; client feedback 22 Dec, owner 2 Jan 2027, DEC-94). Designated Driver only for Workers, Supervisors, Superintendents; each designation has its roles (Managed Lists); form filters and disables, API and import refuse. Migration 0043.
- **Release 2: accommodation optional** (`feat/accommodation-optional`, v1.104.0; client feedback 22 Dec, owner 2 Jan 2027). New Worker: a camp or Self required (form, API, import `SELF`); other roles optional. Import now applies camp-only changes.
- **Release 2: grade codes by designation** (`feat/grade-by-designation`, v1.103.0; client feedback 22 Dec). Admin maps a designation to a grade level (Managed Lists); grade dropdowns offer that level and the adjacent ones. Migration 0042 sets the levels the owner confirmed on 2 Jan 2027 (DEC-92).
- **Release 1: join date required** (`feat/join-date-required`, v1.102.0; owner answer 22 Dec). Required on create (form, API, import), never cleared; older employees without one are paid the month and listed in the draft (`NO_JOIN_DATE`). Admin edits it on the Profile. Demo workbook given join dates.
- **Release 1: deactivated accommodations** (`feat/accommodation-reactivate`, v1.101.0; client feedback 22 Dec). Active / Deactivated / All switch with counts, a hidden-count line, a Deactivated badge and Reactivate (Admin). Owner, 1 Jan 2027: no deactivation while active employees live there (409 `ACCOMMODATION_HAS_RESIDENTS`; Employees column).
- **Owner answers, 22 Dec (release 1):** **join date** required for new employees (form, import, API), no default; existing employees without one get a payroll draft issue "No join date: set it, then re-run", never a guessed date. The **attendance decision comment** is shown with the decision, the decider's name, designation and date/time on the day's details, done with the approver-details item.
- **Phase 1, release 1** (client feedback of 22 Dec): the variation sign bug (−9 h for an 8 h plan), the 3+ days escalation filter and rule, the Daily Attendance Excel download (owner, 22 Dec: the client's heading was "Invalid report generation date"; test Daily Attendance in every format with a future date, today before day close, a date with no attendance, a date before any data, and from/to reversed; any invalid date must give a clear 4xx message on screen, never a 500 or "An unexpected error occurred"; the other date-based reports the same way; plus the download URL found by 0.4), approval only after the scheduled end plus grace; Settings side menu, sticky table headers and first column, a clearer employee search, deactivated accommodations with Reactivate.
- **Phase 2, release 2** (rules and validation): grade codes mapped from designations, accommodation required only for workers, allowed role/designation combinations, approver details on attendance, a mandatory comment beyond per-country limits, Settings › Countries, the testing setting for locations outside operating countries.
- **Phase 3, before the pilot:** the open audit findings in §0.2's order (PERF-1 and PRIV-5 before 1 Feb, FE-4, PERF-2, TEST-4, MOB-8, the flaky migration test); every user-guide step walked on the Render demo; the docs updated to match.

Audit 2026-12-01 ([`reviews/audit-2026-12-01.md`](../reviews/audit-2026-12-01.md), #65) accepted on 2 Dec. Fix order, one PR each, each from the latest main (no stacked PRs):

1. ~~**Security PR**~~ (#66, v1.46.x, merged and deployed on Render 2 Dec): C1, H1, H2, H3, H5; stored default passwords scrubbed (migration 0034); `tools/default_password_accounts.py` (read-only, Tally IDs only).
2. ~~**Correctness PR**~~ (#67, v1.48.x, merged 2 Dec): F1 (new worksites offered the matching Worksites time rules, wizard and import), M1, M2, M3, M4, H6 (payroll draft stays manual; Admin dashboard reminder; docs corrected). Left for later: M5, M6, M7.
3. ~~**VPS deployment batch**~~ (#68, merged 2 Dec): the client's Contabo server (Ubuntu 24.04, 6 vCPU / 12 GB, shared with future modules). Shared edge proxy `infra/edge` (Caddy, ports 80/443, hostnames from env, CSP with Google Maps); `docker-compose.prod.yml` project `fwt` with no host ports (db, migrator, api with 3 uvicorn workers, worker, web, encrypted daily backups with rclone); `.env.production.example`; runbook 11 with hardening, deploy, update, rollback, backups, restore drill and new modules; `infra/smoke-test.sh`; `tools/admin_account.py` (first Admin and emergency reset); mobile note on the production base URL. Waiting on the client's answers (runbook 11, top checklist).
4. ~~**Temporary passwords**~~ (#69, merged 2 Dec): per-account one-time passwords replace the company default (DEC-72, contract 1.4.0).
5. **Countries and accommodations** (PR #70, merged, DEC-73): central country list, country-mismatch warnings, New accommodation. **The owner's review fixes** (`feat/default-password-review-fixes`, this batch, DEC-74): the company default password, one server for every country (L3), wizard and form fixes, Live Map search, pending-visit demo data. Both merged (#71); demo run on `fw_db` done (7 Dec). **Payroll screen polish** (#72, merged). Then the October draft review (`feat/payroll-october-review`, this batch, DEC-75 pending client confirmation, DEC-76 confirmed). Both merged (#72, #73); demo re-run on `fw_db` done (7 Dec). Supervision cost to worksites (#74, merged, DEC-77). **Driver Sched and leave pay by type** (`feat/driver-sched-leave-pay`, this batch, DEC-78 pending client confirmation). Both merged (#74, #75); `fw_db` regenerated and the October and November drafts re-run, not approved (8 Dec; October confirmed by the owner). **Demo workbook: mock engineer salaries** (#76, merged 10 Dec): the owner re-imports the Employee_Salary sheet before the client demo. **Full audit 2026-12-09** (#77, merged 10 Dec, findings only, [`reviews/audit-2026-12-09.md`](../reviews/audit-2026-12-09.md)): 2 High, 4 Medium, 5 Low and three owner questions (O7 leave days, O8 Reset database in production, O9 payroll periods always one calendar month). Proposed fix order: a payroll period PR (H1, L3), then a correctness PR (H2, M1, M4, L1, L2, L4, L5), then M2 and M3 after the answers.
6. **Audit 2026-12-09** (`reviews/audit-2026-12-09.md`, #77, merged 10 Dec), owner's order: (a) the payroll period, H1 + O9 (#78, merged 10 Dec, DEC-79); (b) **correctness** (#79, merged 10 Dec): H2 no-activity watchdog, M1 phone default-password expiry, M2 unpaid leave on working days with the basic as the cap (O7, DEC-80, C7), M3 Clear Database off in production (O8, DEC-81), M4 unchanged re-imports, L1 scope on three reads, L2 each worker's country's day, L3 local web dates, L4 wording and test-only code, L5 country lists; (c) after the deploy pipeline (item 7): H4 (resync for phones offline past the purge; mobile note first), M5 upload limits, M6 the trail query in SQL, M7 Render security headers and the doc-14 gaps.
7. ~~**Deploy pipeline**~~ (#80, merged 10 Dec, DEC-82): GitHub Actions deploys, the SSH gate, the deploy script, the smoke test.
8. ~~**Audit leftovers**~~ (#81, merged 10 Dec, v1.62.0, DEC-83 proposed): the 1 Dec audit's H4 (the purge raises `sync_cursor_floor`), M5 (upload limits), M6 (the trail in SQL) and M7 (sign-in limits and reused refresh tokens, `audit_logs` append-only trigger, 30 s statement timeout, security headers on API responses and Render's static site, deferred edge headers, CI "Security scans"). Mobile note, no contract change. Doc 14 has no "not implemented yet (audit)" notes left.
9. ~~**The client's server**~~ (#82, merged 10 Dec, v1.63.0, DEC-84): `docker-compose.vps.yml` fitted to the server as it is (host nginx, rootless Docker as `fielddev`, project `field-worker-tracker`, existing volumes), the host nginx site file, runbook 11 rewritten for it (DEC-82's layout kept as runbook 12), deploys as `fielddev` with a backup first, production promotion off until a second hostname, mobile note with the base URL.
10. ~~**Vite 5 → 6**~~ (#83, merged 11 Dec, v1.64.0, ADR-035): Vite **6.4.6** and `@vitejs/plugin-react` **5.2.0**. `pnpm audit` goes from 9 advisories (1 high, all in the development server) to none. No configuration change was needed, and the build is the same: 70 chunks, main bundle +1 KB gzipped. Node 22 for every web build: `.node-version` added for Render. Vite 8 waits until 6.x stops getting fixes.
11. ~~**Client feedback, 10 Dec**~~ (#84, merged 11 Dec, v1.65.0; tested on the server's old 1.46.1):
    - the top bar's "Deployment: AE (UAE North)" label is removed (it read like a cloud region; one server serves both countries, DEC-74). The System page shows the countries and their time zones, and the default country from the server, instead of the hard-coded "UAE North";
    - payroll with no scheduled work: the rule is unchanged and now visible. Under Gross Pay: "No scheduled work: monthly salary". The record's breakdown and the `NO_SCHEDULED_WORK` issue (built 7 Dec) state the rule.
12. ~~**Local time everywhere, and DEC-85**~~ (#85, merged 11 Dec, v1.66.0):
    - **Times:** the 10 Dec check found the screens and three exports printing the **UTC** hour (a Dubai 07:04 entry showed 03:04 next to a planned 07:00). Now every time of an employee's day is in their own country's zone, named where countries mix ("Dubai time", "07:04:09 Riyadh"). This covers the Attendance list, the day's detail, timeline, comments and versions, the manual times dialog, the Live Map trail replay, and the daily attendance, employee movement and site visits reports (a new Time Zone column).
    - **Reports:** "All countries" is the default. The money reports (payroll, provisions, job costing) keep one country for their currency; the payroll and provisions reports now use it with a month too (before, any country's run for that month). The page's **Export** buttons work: they sent no request body, so every export was refused (422) since 16 Nov.
    - **DEC-85** (owner, pending client confirmation with C5): a short day's shortfall is deducted only once its review is approved; until then the draft lists it under pending review (`PENDING_SHORTFALL`).
13. **The client's server, first setup** (owner, 11 Dec: a one-time SSH exception to "local database only", now **ended**; this PR restores the rule in AGENTS.md, CLAUDE.md and `.agents/rules/safety.md`). The owner runs the server work; the teammate is no longer involved.
    - **Done on 11 Dec:**
      - **Storage:** the volume belonged to root while the API runs as uid 10001, so uploads and exports failed. It now belongs to 10001:999.
      - **#86 (v1.67.0):** fixed backups over 64 KB, added storage to the health checks, added `SMOKE_HOST_NGINX_PENDING`.
      - **Backup and drill:** the backup image was rebuilt from main. The first encrypted backup (`daily/fwt-db-2026-12-11_1540.dump.gpg`, 791,361 bytes, plus the files copy) and the restore drill passed. `backups/before-vps-switch` is deleted.
      - **Permissions:** the backup folders were 777 and the files 666. They are now 700 and 600; this PR makes `backup.sh` do it itself.
      - **Deploy:** `SMOKE_HOST_NGINX_PENDING=1` was added to `.env`, then `deploy.sh` deployed main. 1.64.0 became **1.67.0**, with a pre-deploy backup; smoke test passed, `/health` reports 1.67.0, every service healthy.
      - **Deploy key:** made on the server for `fielddev`. It is forced through a copy of the gate outside the checkout (`/opt/landscape-sme/modules/field-tracker/deploy-gate/`, no sudo; runbook 11 §6.1). Tested on the server: `status staging` answers, anything else is refused.
    - **The owner, to switch on automatic deploys:**
      - copy the private key into the `DEPLOY_SSH_KEY` secret straight from the server, then delete it there;
      - set `DEPLOY_USER` (`fielddev`), `DEPLOY_KNOWN_HOSTS` (the ed25519 line) and `DEPLOY_HOST`.
      - Setting `DEPLOY_HOST` switches them on: every merge to `main` then deploys there.
      - Only localhost was tested: the first deploy shows whether GitHub's runners can reach port 22.
    - **Open:**
      - the host nginx site (§2.7, sudo). Then remove `SMOKE_HOST_NGINX_PENDING=1` from `.env`; the smoke test reminds you.
      - install the gate as root in `/usr/local/bin` and point the key there (§6.1, sudo);
      - the Google Maps key in the server's `.env`, then a web rebuild (the next deploy rebuilds it);
      - client confirmations C5, C6, C7.
    - **Open, for the client: backups are on this server only.** `BACKUP_REMOTE` is empty, so if the server is lost, the data is lost with it. An off-server copy needs storage the client provides, such as an S3-compatible bucket (runbook 11 §5.2).
14. Then the pilot user-guide docs PR (the admin guide there takes doc 19 §4, Passwords).
15. **Done in fix 6 (v1.82.0):** ~~Medium priority (owner, 11 Dec): a failed backup must be visible.~~ The backup records each run as the job `backup`, and the Admin dashboard shows a failed or late backup. Email is still not built (it needs an SMTP account). Nothing would have told anyone that backups failed.
    - **Proposal, in the app:** `backup.sh` records each run as a "backup" job in `scheduled_job_runs`. It already connects to the database. Settings › System › Scheduled jobs then shows its last success and failure.
    - **The alert:** the worker raises an Admin dashboard alert, like the payroll draft reminder, when the last backup failed or nothing has succeeded for 26 h. That also catches a backup container that stopped.
    - **Already there:** the smoke test and deploys fail on a failed backup.
    - **Email:** the app has no email sending today. It would need an SMTP account (a credential) and new code; it could come later on top.
16. **Low priority (owner, 11 Dec):** system times (an import ran, a payroll run was created, audit entries) in the server's default country time with the zone named, instead of the viewing computer's clock. About 40 places on the web.
17. **Owner's two small PRs (11 Dec):**
    - **(a) Country on the Employee Profile** (#88, merged, v1.70.0, DEC-86): Admin moves a worker to another country from the 1st of a month, with the salary in the new currency; past days and past payroll runs keep the old country. Mobile note: `docs/mobile/note-2026-12-11-country-move.md` (no contract change).
    - **(b) `day_close_delay_minutes`** (#89, merged and deployed, v1.69.0): **kept and used.** Day close waits that many minutes after each country's midnight (default 120, so 02:00 local; 0–720). Pending visits stay at midnight.
18. **Country correction** (owner, 11 Dec, medium; #90, merged, v1.71.0, DEC-87): a country entered by mistake is corrected in place (no dated history, so every day reads it), only while the worker has no attendance days, phone events, approved payroll or move. Profile › *Correct the country…* (Admin; salary rows shown in the new currency with a confirmation checkbox; draft runs to re-run listed) and the import (same checks, re-checked at commit; the result lists each correction by name with "Salary now read in <currency>, check it"). Audited `CORRECT_EMPLOYEE_COUNTRY`. Mobile note: `docs/mobile/note-2026-12-11-country-correction.md` (no contract change). Also fixes #88's Profile not loading a pending move until the edit dialog was opened.

19. **Pre-pilot audit** (owner, 11 Dec; #91, merged, v1.72.0, review only): [`audit/2026-12-pre-pilot-audit.md`](../audit/2026-12-pre-pilot-audit.md). Eleven areas on `main` @ `abe023a`; every High and Critical re-checked by a second reviewer (no false positives). **1 Critical, 15 High, 73 Medium, 34 Low.** Pilot NO-GO list: PAY-1 (holidays and weekly offs deducted), PAY-3 (approving a stale draft), PAY-2 (leavers dropped, joiners paid in full), PRIV-1 (pay in the data export for non-Admins), SEC-1 (stored reports unscoped), MOB-3 (a second consent notice breaks phones), MOB-2 (a revoked phone works again), REL-1 (backups on the same server), REL-2 and REL-3 (silent job and backup failures, alert flood), PRIV-11 (server country and Saudi transfer basis), DOC-1 (archive purge ticked by default). **Owner chose the fixes on 15 Dec (item 20).** Owner decisions are O10–O16 below.

20. **Audit fixes** (owner, 15 Dec; one small PR at a time from main, each with tests that fail before the fix; the owner merges before the next starts). Order:
    1. **DOC-1, archive purge guard** (#92, merged, v1.73.0): the archive dialog never ticks the purge; purging needs the typed text `PURGE <year>`, is refused until 13 months after the year ends (DEC-38), and deletes only the rows of the archive made in the same transaction (counts compared; on any difference or failure nothing is deleted and the new file is removed). The archive now holds every column of events, site visits and tracking gaps. Runbooks 05 §2 and 10 §1 rewritten.
    2. **PRIV-1 + SEC-1, pay and stored reports** (#93, merged, v1.74.2): the data export (DSAR) has pay only when an Admin makes it, or when a person exports their own record (DEC-47 exception, owner 15 Dec); a stored month-end report downloaded by a non-Admin is rebuilt with that user's scope (DEC-57), the stored all-workers file stays the Admin's; every data export (12 routes) writes a `DATA_EXPORTED` audit entry (who, what, filters, rows, when). CI checked: tests run without pipes and both deploy steps set `pipefail`, so a failure can't show green.
    3. **MOB-2 + MOB-3, revoked phones and consent notices** (#94, merged, v1.75.0; contract rev 1.5.1 approved by the owner): phone access tokens name their device and are refused (`403 DEVICE_NOT_ACTIVE`) on any other phone, even after the worker's new phone is bound; a refresh is refused unless the sign-in started on the bound phone; an Admin reset ends the phone's sign-ins. The notice in force is the highest published version: `GET /mobile/policy/location` no longer fails with two versions, `SETTINGS.location_policy_version` is real, publishing a version sends bound phones a `SETTINGS` change, consent to an unpublished version is refused (MOB-4) and a withdrawal records the current version. Mobile contract rev 1.5.1 (behaviour only) and note `docs/mobile/note-2026-12-15-device-revoke-and-consent.md`. MOB-8 (`/mobile/me/payroll` skips the phone check) is not in it.
    4. **PAY-3, out-of-date drafts** (#95, merged, v1.76.1): approving a draft is refused (409 `PAYROLL_DRAFT_STALE`) when any of the month's attendance changed after it was run (new calculation, review decision, manual time, edit of the day) or leave overlapping the month was approved or changed, or (owner, 15 Dec) a salary row effective by the month's end was added, edited or rolled back, or a country move or correction touched the month; the message names the days (Tally ID and date) and the Payroll page offers *Re-run draft*. Also in it (owner, 15 Dec): the consent notice publish dialog warns that phones stop tracking until each worker accepts, so publish outside working hours.
    5. **PAY-1 bug part, overtime hours never deducted** (#96, merged, v1.77.0; DEC-88; owner agreed the one-standard-day cap, 16 Dec): payroll deducts only a day's shortfall in regular hours. The plan counts up to the standard day (a 10 h plan on an 8 h standard: 9 h worked is 1 h OT1 and nothing deducted, an absent day deducts 8 h), and a holiday or weekly off worked in part deducts nothing (3 h worked of a scheduled 8 h: 3 h OT2, no deduction). Attendance still shows the measured shortfall; the record's snapshot and breakdown show the minutes not deducted. A scheduled holiday or weekly off with no work at all is 5a.
    5a. **PAY-1 holiday rules, paid days off** (#97, merged 16 Dec, v1.78.1; owner answer O10, 15 Dec; DEC-89): public holidays and weekly offs are paid days off, never deducted, worked or not; hours worked on them are OT2, paid once approved like other overtime. On these days attendance has no required hours (no shortfall, no "Short hours"), a scheduled day not worked is REST (not ABSENT, no review), day close skips holidays as it skips weekly offs, and payroll deducts nothing for them, including days calculated before the rule. Worked examples in doc 06 and the tests. The day-close tests now use a fixed working day as "yesterday" (they would otherwise fail the day after a holiday). **Days calculated before the rule** (owner, 16 Dec, before merging): they kept their old calculation, so the 1–3 Dec holidays closed by day close stayed ABSENT and "Short hours" in Approvals. A one-off scheduler job (`recalc_paid_days_off_dec89`, v1.78.1) recalculates them once after the deploy, never in a month whose payroll is approved, and logs the counts (audit entry `PAID_DAYS_OFF_RECALCULATED`). A paid day off with no phone events is no longer flagged "No attendance data".
    5a-2. **Deploy summary and mobile handover v2** (owner, 16 Dec; #98, merged, v1.79.0; decisions 1–3 agreed):
      - **Deploy summary:** after a deploy, the workflow polls `status staging` (through the gate, no other SSH) every 30 s until the worker's first scheduler pass after the deploy has finished, for up to 10 minutes. The run's summary then gets each scheduled job's status, plus the counts of one-off jobs such as `recalc_paid_days_off_dec89`. Statuses, times and counts only. Each scheduler pass records its end (`scheduler_pass`, `fw.job_summary`); runbook 11 §3.
      - **Standing rule (owner):** after every merge, watch that Deploy staging run with `gh` and report its summary.
      - **`docs/mobile/handover-v2.md`:** one self-contained document for the mobile team, who have received nothing so far. It gives the current state at contract 1.5.1, a list of checks with test cases, and open questions. `handover-v1.md` and every dated note are marked superseded. No contract change.
      - **Contract gaps found while writing it:** fixed in 5a-3 (contract 1.5.2), except that one-off jobs aren't listed in Settings › System (the deploy summary and the audit log show them).
    5a-3. **Contract 1.5.2** (owner, 16 Dec, approved; #99, merged, v1.80.0; deployed to staging 16 Dec, every scheduled job ok):
      - **Server:** a phone's access token lasts 15 minutes (`MOBILE_ACCESS_TOKEN_SECONDS`, 900), as the contract and the replies' `expires_in` say. Before, it lasted `ACCESS_TOKEN_MINUTES` (60). Web tokens are unchanged.
      - **Contract:**
        - §11 lists `TOKEN_EXPIRED`, `ACCOUNT_INACTIVE` and `FORBIDDEN`, with when each is sent;
        - `426 APP_VERSION_UNSUPPORTED` is marked reserved, not sent yet;
        - §7.5 describes the time-rule levels (DEC-71);
        - §4.3 lists the refresh errors.
      - **Mobile docs:** the 1.5.2 note, and `handover-v2.md` updated to 1.5.2. Docs 08, 13 and 14 state the token lifetimes (doc 08 wrongly said the web token lasts 15 minutes).
    5b. **PAY-2 joiners and leavers** (owner answer O11, 15 Dec; choices of 16 Dec; `fix/payroll-joiners-leavers`, v1.81.2, #100 **merged 16 Dec**; staging deploy ok, one-off `shift_end_dates_dec90`: found=0, shifted=0, left_alone=0; DEC-90):
      - **Who is in the draft:** everyone employed for at least one day of the month (join date on or before its last day; last working day in the month or later, or none and active). A worker deactivated before the draft is in it for the days worked. An inactive worker with no last working day is listed in the draft's issues, "set it, then re-run" (owner, 16 Dec), and a deactivated employee's page has a *Last working day* field.
      - **Pay:** the whole fixed monthly pay and the employer provisions x days employed / days in the month (owner: all fixed pay, provisions too). Hourly rates stay on the full basic; days outside the days employed are neither paid nor deducted.
      - **The draft:** `JOINED_IN_MONTH` and `LEFT_IN_MONTH` information lines; the breakdown shows the proration; a change to the days employed after the draft makes it out of date (PAY-3).
      - **The end date is the last working day** (owner): the deactivation dialog asks for it and cancels schedules after it; the one-off `shift_end_dates_dec90` (owner: yes) moves end dates saved by earlier deactivations back one day.
      - **Docs:** DEC-90, docs 03, 06, 07, 08, 10, 19, the import template; a mobile note (payslip values only, no contract change).
    6. **REL-2 + REL-3** (with item 15; `fix/rel-job-failures-visible`, v1.82.0, #101 **merged 17 Dec**; staging deploy ok, `job backup: never run` until the first daily backup by the new image):
       - **Day close works worker by worker:** one savepoint each. A worker-day that fails is skipped and listed in one `DAY_CLOSE_INCOMPLETE` alert; the day still closes, so later days aren't blocked.
       - **One `JOB_FAILURE` alert per job:** it is updated on each failure and resolves itself on success. A failed job waits 15 minutes before its retry; *Run due jobs now* retries at once.
       - **Backups record themselves** as the job `backup` (`backup.sh`).
       - **Admin dashboard banner, System needs attention:** a stopped job runner, failed or late jobs and backups, a failed remote copy, no backup recorded (servers), and day-close leftovers. The API computes it on every load.
       - **Not done (REL-2's other suggestions):** an external uptime monitor on `/health/ready`, a disk-space check and email alerts. They stay listed for the handover.
    7. **REL-1 + PRIV-11 docs, user guides and the handover** (owner, 17 Dec: one PR; `docs/pilot-handover`, v1.83.0):
       - **Docs match the server:** doc 14 §5, §7, §9, §11, runbooks 01 (superseded), 02 (rewritten), 03 and 10, doc 13, DEC-55 (superseded), ADR-009 and the legal docs say what is true: the client's Contabo server, one daily encrypted backup on the same server, a monthly restore drill, up to 24 hours of entries lost on a restore. Off-server backup, more frequent backups, the server's country and the Saudi basis are open items.
       - **UptimeRobot** on `/health` is set up by the owner (not code): doc 14 §7, §0.4.
       - **User guides** (`docs/user-guide/`): Admin, Engineer/Superintendent/Supervisor, a one-page worker phone guide, and the pilot plan.
       - **`docs/mobile/handover-v2.md` §11** has the 5b payslip note folded in (no contract change).
       - **This file:** §0, the handover, and [`open-audit-findings.md`](open-audit-findings.md).
    8. **MOB-8** (owner, 15 Dec): `GET /mobile/me/payroll` uses the phone sign-in check (revoked phone, forced password change), with a mobile note. Small PR after fix 7.
    Then: list the remaining High findings with a suggested order.
    **Owner, 16 Dec: the Claude subscription ends on 17 Dec.** Priorities until then, in order, one PR each:
      1. ~~fix 6~~ (#101, merged 17 Dec; staging deploy ok);
      2.–5. ~~fix 7, the user guides, the payslip note in handover-v2, this file as the handover~~: one PR (item 7 above).
    Not in that list: MOB-8 stays queued. The remaining Medium and Low findings are skipped (owner); they stay listed in the audit report.
    Low (owner, 16 Dec): `test_migration_0034_scrubs_stored_default_passwords_once` is flaky (failed once in a full run, passed alone and on re-run). Find why and fix it; don't just re-run.

21. **Before 1 Feb 2027** (the first day a year, 2025, can be purged): **PRIV-5** (a purge aborts while a worker's last known position points at an event of that year; events are purged by UTC year but visits and gaps by local date) and **PERF-1** (five foreign keys to `mobile_event_logs` have no index, so a yearly purge can't finish at real size). Owner, 15 Dec: so a yearly purge works at real size.

**Owner checks (holidays and weekly offs, O10):** on a test month, a worker scheduled on a public holiday with no phone events: after day close the day has no attendance row (before: ABSENT, in review); the draft deducts nothing for it. After the deploy: Settings › Audit Logs has one `PAID_DAYS_OFF_RECALCULATED` entry with the counts, and the 1–3 Dec holidays no longer appear in Approvals; a draft for a month it changed says it is out of date (re-run it). A worker who works 3 h on their weekly off: the day is in review for "Overtime" only (no "Short hours"); once approved the draft pays 3.00 h OT2 and deducts nothing.

**Owner checks (overtime hours never deducted, PAY-1 bug part):** on a test month, a worker with an 8 h standard scheduled on their weekly off, with phone events for 3 h, approved in Approvals › Attendance: the draft pays 3.00 h OT2 and deducts nothing, and the record's breakdown says "Not deducted: 5.00h short in overtime hours". A worker scheduled 10 h on an 8 h standard who works 9 h: 1.00 h OT1, nothing deducted.

**Owner checks (out-of-date drafts, PAY-3):** on a test month, generate the draft, then approve a pending overtime day in Approvals › Attendance, then approve the draft: it is refused with "Run #… is out of date: 1 attendance day (… on …)", and the dialog offers *Re-run draft*. After the re-run, the overtime is paid and approval works. Settings › Consent Policies › Publish shows the amber warning.

**Owner checks (revoked phones and consent notices, MOB-2 + MOB-3):** with a test worker, sign in on phone A, reset it in Settings › Devices, sign in on phone B: phone A returns to the login screen and stays there; phone B works. Publish a new notice version in Settings › Consent Policies: a phone that is already signed in asks for acceptance after its next sync, and a new phone's consent step shows the new version. (Needs the app; the mobile team has a note.)

**Owner checks (pay and stored reports, PRIV-1 + SEC-1):** as a Supervisor, Export DSAR on a crew member: the *Payroll Slips* sheet has a note instead of pay; on the Supervisor's own record it has their own pay; as Admin it has the pay. Reports › Generated Reports › download a daily attendance file as a Supervisor: only that supervisor's workers. Settings › Audit Logs shows a `DATA_EXPORTED` entry for each.

**Owner checks (archive purge guard, DOC-1):** Settings › Archive & Retention › Run Yearly Archive: the delete box is unticked; for 2025 or 2026 it is disabled with "It can be deleted from …"; for an older year, ticking it asks for `PURGE <year>` and the button stays off until it is typed exactly. Running the archive without the box deletes nothing.

**Owner checks (day close wait):** after the deploy, Settings › System › Scheduled jobs shows `day_close_AE` and `day_close_SA` running shortly after 02:00 Dubai and Riyadh time, and the pending visits jobs at midnight. Changing `day_close_delay_minutes` in Settings to 0 brings day close back to midnight; 721 or text is refused.

**Owner checks (country move, DEC-86):**
- Employee › Profile shows the Country; as Admin, *Move to another country…* offers the 1st of next month (and today on a 1st), the salary fields in the new currency and a reason. Engineers see the country without the button.
- A move dated next month shows "Moves to … on …" with *Cancel the move*; the Salary tab lists the new salary from that date. Cancelling removes both.
- After a move, the worker's earlier days on Attendance and in the reports keep the old country's time zone; the old country's payroll draft for an earlier month still includes the worker.
- Re-importing the Employees sheet with a different country for a worker who has attendance shows a warning (saying what is on record) and keeps the country.
- After a reload, a pending move still shows "Moves to … on …" and the Move button stays off (fixed with item 18).

**Owner checks (country correction, DEC-87):**
- On a new worker with no attendance yet, as Admin: *Correct the country…* is on. The dialog lists the salary rows in the new currency; *Correct the country* is refused until *These amounts are in …* is ticked. After it, the Country shows the new one and History lists `CORRECT_EMPLOYEE_COUNTRY` with the reason.
- On a worker with attendance, the button is off and its tooltip says why ("has 54 attendance days …").
- With a draft payroll run that includes the worker, the dialog lists it (and the new country's draft) to re-run; after re-running both, the worker is in the new country's run only.
- Import: an Employees sheet with a corrected country for a new worker previews a `COUNTRY_CORRECTED` warning; after the commit, the page lists the worker by Tally ID and name with "Salary now read in SAR, check it".

**Owner checks (local time, DEC-85):**
- On Attendance, a Saudi employee's times are Riyadh time and a UAE employee's Dubai time; with both in the list, the zone is named under each date.
- Reports open on "All countries"; the daily attendance, site visits and employee movement exports have a Time Zone column.
- Payroll: a short day still in review is listed under "short days pending review" and not deducted until approved. Re-run the open drafts after the deploy: their deductions can go down.
- Send the client the updated timeline explanation; DEC-85 goes with C5 for their confirmation.

**Owner checks (client feedback, 10 Dec):** the top bar no longer shows a country; Settings › System shows the countries and the default one. On a payroll draft, a worker with no scheduled work shows "No scheduled work: monthly salary" under Gross Pay.

**Owner checks (Vite 6):** after the next Render deploy, the static site's build log should show Node 22 (from `.node-version`). If it shows something else, set `NODE_VERSION=22` on the static site (runbook 09 §1). Nothing changes on the client's server: its web image already builds with Node 22.

**Owner checks (audit leftovers):**
- Confirm the sign-in limits (DEC-83): **30 days on the web, 90 on a phone**, and a reused refresh token ending the sign-in. Changing a number is a server setting (`SESSION_MAX_DAYS_WEB`, `SESSION_MAX_DAYS_MOBILE`), no code.
- **Render static site:** add the six headers by hand (runbook 09 §2 step 4), check `VITE_API_URL` is not set, then check the Live Map in a private window (no CSP errors in the console).
- **Edge proxy:** not used on the client's server (DEC-84): there the host nginx file sets the headers once each (runbook 11 §8). On a server of our own, copy `Caddyfile` and `sites/fwt-app.conf` to `/srv/edge` and reload Caddy (runbook 12 §5).
- Send `docs/mobile/note-2026-12-10-sessions-and-sync-floor.md` to the mobile team.
- After the deploy, everyone signed in stays signed in; their 30 or 90 days count from the deploy.

**Owner checks (the client's server, DEC-84; runbook 11):**
- **The one-time switch** (§2), by someone who can `sudo -n -u fielddev`. Steps:
  - read-only checks first; stop and send us the output if the tables don't belong to `fw_migrator`;
  - a backup;
  - the teammate's edits saved on a local branch;
  - `main`, `.env` from `.env.vps.example` (reuse `JWT_SECRET` and `ARCHIVE_ENCRYPTION_KEY`; a new `BACKUP_PASSPHRASE` kept in the password manager);
  - `compose up -d --build`.
- **The host nginx site** (§2.7, §8), by someone with sudo: apply `infra/host-nginx/fieldtracker.conf` to this hostname only, keeping the Certbot lines, and run `nginx -t` before the reload.
- **Send us the teammate's `infra/init-db.sh`.** It is not in the repository; `main` uses `infra/db/init-roles.sh` for a new volume.
- **Clear Database is on** on this server while it runs as staging (DEC-81). Decide before real client data is kept there: production on its own hostname, or this server switched to `APP_ENV=production`.
- **GitHub secrets for the client server** (§6, environment `staging`): `DEPLOY_HOST`, `DEPLOY_USER=fielddev`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` (`DEPLOY_PORT` if not 22), after the gate is installed and the key added. Releases then deploy there (runbook 13).
- **The Maps key** must allow `https://fieldtracker.italianplanters.com/*` (runbook 08).
- **An off-server backup copy** (`BACKUP_REMOTE`) is optional, and recommended (§5.2).
- **Render:** set `APP_ENV=staging` there (runbook 09 §2).

**Owner checks:** after this PR deploys, set the company default password in Settings › Passwords: accounts on it (new, imported, reset) can't sign in until it is set. Workers who never signed in on a phone may have **no account** (phones don't create one since #69): Reset password on their profile creates it on the default. Also Render `JWT_SECRET`, `ARCHIVE_ENCRYPTION_KEY` and `APP_ENV` (since #66, staging/production refuse development or short secrets); the read-only boundary centroid query on Render.

**On hold:** provisions from the grade's revision line waits for confirmation (question C1).

## 4. Open questions

**For the owner**
- O1. Google key: enable billing and the Geocoding API on the key's project (place search returned `REQUEST_DENIED` on 25 Nov). Runbook 08.
- O2. Render performance run (`tools/perf --read-only`) after the merges, and send the JSON.
- O3. A worker moved to a crew with no crew break keeps the old crew's break in their salary row: clear it so the time rule applies, or keep it?
- O4. Confirm crews never nest (supervisor-to-supervisor links are rejected).
- O5. Approving the October payroll on the demo server locks October: approve it in the demo or not?
- ~~O6.~~ Answered 7 Dec: DEC-76 confirmed; supervision cost goes to worksites by responsibility (weighted by crew attended minutes), with an overhead pool for anyone without site assignments, shown as its own line (built: DEC-77, `feat/supervision-cost`).
- O7. Leave days (audit 2026-12-09 M2): does approved leave count calendar days (today: a week of unpaid leave deducts 7 days, a whole month 248 h, i.e. 119 % of basic) or working days only, without the weekly off and public holidays?
- O8. Reset database (audit 2026-12-09 M3): keep it on the production server (RESET plus the Admin's password), or disable it there?
- O9. Payroll periods (audit 2026-12-09 H1): is a run always exactly one calendar month? If yes, the server refuses any other period; if not, it refuses only overlapping runs.
- O10. **Answered 15 Dec, done in 20.5a (DEC-89)**: paid days off, never deducted; work on them is OT2, approved like other overtime. Was: Public holidays (pre-pilot audit PAY-1): is a public holiday a paid day off for a worker scheduled on it? And on a holiday or weekly off worked in part, should only OT2 be paid, with no shortfall?
- O11. **Answered 15 Dec, done in 20.5b (DEC-90)**: prorated by calendar days (basic ÷ days in month × days employed); leavers deactivated before the draft still appear; joiners and leavers listed as an info line. Was: Joiners and leavers (PAY-2): include everyone employed in the month and flag them; prorate the salary, or keep proration outside the system (doc 06 §4.6)?
- O12. Absences and long days (PAY-7, PAY-8): cap absence deductions at the basic, as unpaid leave is (DEC-80)? When the plan is longer than the standard hours, deduct only below the shorter of the two?
- O13. Gross and net (PAY-5): show the gross before deductions and the net after (BR-PY-04), and which one is the staff-cost basis? (Changes the phone payslip's meaning: mobile note.)
- O14. Mid-month salary dates (PAY-4): accept only the 1st, or apply a mid-month row from the next month (DEC-06)?
- O15. Phones and onboarding (MOB-7, SEC-5): correct events from a phone clock more than 5 minutes fast? How to onboard with the shared default password (batches, a shorter expiry, Admin approval of the first phone)?
- O16. Privacy (PRIV-6, PRIV-11, PRIV-12; with counsel): the server's country and the Saudi transfer basis; what the data export must contain; tracking hours and location precision.

**For the client**
- C1. Which provision values are current: the plan uses revision R2-2026's provisions (1,720 a month for most grades, 482 for G11A/G14A/G16A/G20A), payroll uses the settings (842). Is a transportation provision needed?
- C2. Grades: in the client's files, the salary file's grade differs from Staff Hierarchy R3 for most people. Which one is right?
- C3. Legal: worker notice, DPIA, data inventory and the breach runbook await the client's and counsel's review (DEC-56, `docs/legal/`).
- C4. ~~Saudi Arabia: a separate stack~~ Superseded by DEC-74: one server for every country.
- C5. Shortfall deduction (DEC-75): is a day's shortfall within the 10-minute grace not deducted (default), and are only whole 15-minute blocks deducted, rounded down (default)? Or deduct only the minutes beyond the grace? With it, DEC-85: a short day is deducted only once its review is approved (owner, 11 Dec 2026).
- C6. Leave pay (DEC-78): is emergency leave paid (default: unpaid)? How is sick leave paid over a year (default: always fully paid; for example full pay for the first days, then half, then unpaid)?
- C7. Unpaid leave (DEC-80): are only working days deducted (not the weekly off or public holidays), and is the deduction capped at the month's basic? Alternative: every calendar day of the leave.

**For the mobile team**
- M1. Rev 1.2.0 (`mobile/handover-v1.md`): handle `403 ACCOUNT_LOCKED` with `locked_until`, stop expecting push and the scorecard, accept gzip. Forward it once #44 is deployed.
- M4. Rev 1.3.0 (`mobile/note-2026-11-30-contract-1.3.0.md`): a scheduled holiday is now `WORKING` with `is_public_holiday`; ring the alarm and track as on any working day. Forward it once the PR is deployed.
- M2. The app's own 30-second login lock is in memory only; align it with the server lockout or drop it.
- M5. Time rule levels (`mobile/note-2026-12-02-time-rule-levels.md`): no contract change; `DAY_PLAN` planned times follow the levels and the day's sites. Forward it once this PR is deployed.
- M3. Android Maps key: send us the package name and SHA-1s, and run the release checklist in `mobile/google-maps-key.md`.

## 5. Environments

| Environment | What | Notes |
|---|---|---|
| Local | `docker compose up -d db` (repo root; container `field-worker-tracker-db-1`), backend on :8000, web on :5173, proxy on :8085 | Databases: `fw_db` (the owner's data, never reset by tools), `fw_test` (tests), `fw_perf`, `fw_demo` (scratch) |
| Render (**internal test environment, demo data only**) | Static web `field-worker-tracker-1`; backend `https://field-worker-tracker-2.onrender.com` (free plan); managed PostgreSQL | Every merge to main deploys here (Render's own auto-deploy); the Render demo check workflow verifies it. Migrations run in the start command on the free plan (runbook 09). Google key restricted by referrer. **Its `APP_ENV` is `production` (22 Dec): set it to `staging` (runbook 09 §2 step 5)** |
| The client's server (**staging for now**) | `https://fieldtracker.italianplanters.com/` (API `…/api`); rootless Docker as `fielddev`, `/opt/landscape-sme/modules/field-tracker/field-worker-tracker`, project `field-worker-tracker`, `docker-compose.vps.yml`. Before this PR: the teammate's `docker-compose.dev.yml`, migration 0034 | Runbook 11 (switch: §2); **tagged releases only**, by hand (runbook 13, since 22 Dec 2026); smoke test `infra/smoke-test.sh`; emergency Admin reset in §7.2 |
| Production | Waits for a second hostname (DEC-84); the Deploy production workflow is off (`FWT_PRODUCTION_DEPLOYS`) | Layout for it: runbook 12 (`docker-compose.prod.yml`, edge proxy) |

## 6. How to run things

| Task | Command or place |
|---|---|
| Start locally | root [`README.md`](../../README.md) quick start |
| Backend checks | from `backend/`: `uv run pytest`, `uv run ruff check`, `uv run ruff format --check`, `uv run pyright`, `uv run lint-imports`, `uv run alembic check` |
| Web checks | from `web/`: `pnpm lint`, `pnpm test`, `pnpm build` |
| Reset a scratch database | `tools/reset_database.py` |
| Demo data | runbook [07](../runbooks/07-demo-data.md) |
| Phone simulator | [`tools/mobile-proxy/README.md`](../../tools/mobile-proxy/README.md) |
| Manual tests | [`testing/manual-testing-guide.md`](../testing/manual-testing-guide.md) |
| Client demo | [`demo/demo-flow.md`](../demo/demo-flow.md) |
| Performance | runbook [06](../runbooks/06-performance-measurement.md) |
| Regenerate OpenAPI | from `backend/`: `uv run python ../tools/export_openapi.py --out openapi.json`, and `--tag mobile --out ../docs/mobile/openapi-mobile.json` |
| Import template | `tools/generate_import_template.py` |
