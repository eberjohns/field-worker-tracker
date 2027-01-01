# System map

How Field Worker Tracker fits together: the modules, the main flows with the tables and jobs each one uses, where each business rule lives, and the country model. **Read it at the start of every session, with [PROJECT-STATUS §0](status/PROJECT-STATUS.md). Update it in the same PR as any change to a flow, a module's tables, a scheduled job or where a rule lives.**

_Last checked against the code: 22 Dec 2026, v1.85.0._

The details live elsewhere; this page points to them:
- the architecture: [doc 13](13-architecture.md);
- the data model: [doc 07](07-data-model.md);
- the API: [doc 08](08-api-spec.md) and `backend/openapi.json`;
- the rules: [doc 03](03-business-rules.md) and the [decision register](decisions/decision-register.md). The owner's confirmations in PROJECT-STATUS §1 win over both.

## 1. The pieces

```
 Workers' phones (another team's app)            Web dashboard (web/, React)
   │  /api/v1/mobile/...  (contract: docs/mobile)   │  /api/v1/...
   ▼                                                ▼
 ┌──────────────────────── API (FastAPI, backend/src/fw) ──────────────────────────┐
 │ api/ and modules/*/api.py, routes.py: HTTP only, no rules                        │
 │ modules/: services, models, listeners (one PostgreSQL schema)                    │
 │ rules/:  pure business rules (no database, no HTTP), imported by the modules     │
 │ core/:   config, database, clock and time zones, in-process event bus, audit     │
 └──────────────────────────────────────────────────────────────────────────────────┘
   ▲ the same code                                   │
 Worker process (python -m fw.worker): timed jobs     ▼
 (RUN_SCHEDULER_IN_API=true runs them in the API)   PostgreSQL 16 + PostGIS
```

- **One modular monolith.** A module imports another only through its `__init__.py`, and only downwards in this order, enforced by import-linter (`[tool.importlinter]` in `backend/pyproject.toml`):
  1. `reports`, `imports`, `archive`
  2. `budget`
  3. `payroll`
  4. `attendance`
  5. `sync`, `notifications`
  6. `scheduling`, `events`
  7. `jobs`
  8. `org`
  9. `lookups`
  10. `settings`, `identity`, `audit`
  11. `tasks`
  12. `core`

  `fw.rules` may not import modules, adapters, FastAPI or SQLAlchemy.
- **The in-process event bus** (`core/events.py`) lets a lower module announce something, and a higher one react, in the same transaction (`subscribe_sync`) or after commit (`subscribe_post_commit`). The events, the modules that publish them, and who listens:
  - `EventsIngested` (events) → attendance;
  - `ScheduledWorkChanged` and `ScheduledWorkRemoved`, `LeaveApprovedEvent`, `HolidayChanged`, `TimeRuleChanged`, `WorksiteBoundaryChanged`, `AccommodationBoundaryChanged`, `EmployeeProfileChanged`, `EmployeeCountryChanged` and `ConsentPolicyPublished` → sync (the phones' change log). `EmployeeProfileChanged` also goes to jobs;
  - leave, reassignment, location and consent events, and `DeviceMismatchAttempted` → notifications (alerts);
  - `PayrollRunCreated` and `PayrollRunApproved` (payroll) → reports (month-end reports).
- **Adapters** (`adapters/`): file storage (`local`) and push (none configured, DEC-64). Email isn't built (DEC-62).
- **Audit:** `core/audit.py` writes `audit_logs` for every change people make.

### Modules and their tables
| Module | What it owns | Tables |
|---|---|---|
| `identity` | accounts, sign-in, sessions, lockout, the company default password | `users`, `user_sessions`, `company_default_password` |
| `org` | employees and their history, reporting lines, documents, accommodations (camps), groups, zones, phones, future-dated changes, country moves | `employees`, `employee_reporting_lines`, `employee_attribute_history`, `employee_grade_history`, `employee_documents`, `pending_profile_changes`, `registered_devices`, `accommodations`, `groups`, `zones` |
| `lookups` | managed lists (staff types, grade codes, designations…); a designation's grade level filters grade dropdowns (`rules/grades.py` `grades_for_level`) | `lookup_values` |
| `settings` | countries (DEC-96), company settings per country (effective-dated), public holidays, time rules, consent notices, map usage | `countries`, `company_setting_values`, `public_holidays`, `time_rules`, `time_rule_worksites`, `consent_policies`, `map_usage_counters` |
| `jobs` | worksites, job items, their occurrences, worksite supervisors | `worksites`, `job_items`, `job_occurrences`, `worksite_supervisors` |
| `scheduling` | Base Planner templates, standing assignments, scheduled work (the day plan), leave, reassignments, the approvals inbox, access scope | `base_roster_templates`, `base_roster_entries`, `standing_assignments`, `scheduled_work`, `leave_requests`, `reassignment_requests` |
| `events` | phone location events (immutable), enrichment against boundaries, last position, the live map stream | `mobile_event_logs`, `employee_last_position`, `stream_tickets`, `live_location_access_logs` |
| `sync` | the phones' snapshot and change log, the day plan sent to phones, consent | `sync_changes`, `consent_records` |
| `notifications` | alerts (no activity, silent phone, location off, job failure…) | `alerts` |
| `attendance` | attendance per worker-day (versioned), visits, gaps, manual times, comments, approvals, day close, pending visits, watchdogs | `attendance_records`, `attendance_calculations`, `site_visits`, `tracking_gaps`, `attendance_manual_times`, `attendance_comments`, `attendance_approvals`, `pending_visits` |
| `payroll` | salaries and revisions, payroll runs and records, job cost allocation, locks, country correction | `employee_salary`, `salary_revisions`, `salary_revision_lines`, `payroll_runs`, `payroll_records`, `job_cost_allocations` |
| `budget` | job budget and man-hours (reads jobs and payroll) | none of its own |
| `reports` | 15 reports, exports (xlsx, csv, pdf), stored month-end reports | `report_exports`, `generated_reports` |
| `imports` | master data import: template, preview, commit | `import_batches`, `import_rows` |
| `archive` | the yearly encrypted archive, the retention purge, the data export (DSAR) | `archive_records` |
| `audit` | the audit log | `audit_logs` |
| `tasks` | background jobs with progress, the scheduler's job state | `background_jobs`, `scheduled_job_runs` |

## 2. The main flows

The life of a working day, from setup to the archive. Each step names its code, tables, jobs and rules.

### 2.1 Employee setup
- **Web:** Employees › Add, Master Data Import, the Employee page tabs. **API:** `api/employees.py`, `api/org_entities.py`, `api/imports.py`, `api/salary.py`, `api/documents.py`, `api/users.py`.
- **Code:** `org` service, `org/accounts.py` (each employee gets a `users` row, username = Tally ID, on the company default password), `imports` (registry, validator, preview, then commit; imports never delete), `payroll` for salaries.
- **Tables:**
  - `employees`, `users`, `employee_reporting_lines` (the crew chain), `employee_salary`, `employee_documents`;
  - history in `employee_attribute_history` and `employee_grade_history`;
  - future-dated changes in `pending_profile_changes`, applied by the `profile_changes` job (DEC-68);
  - `registered_devices` (one phone per worker).
- **Rules:**
  - `rules/hierarchy.py`: reporting links (DEC-10);
  - `rules/grades.py` and `rules/lookups.py`: grade codes and managed lists (DEC-58, DEC-60);
  - `rules/password.py`: passwords (DEC-72, DEC-74);
  - `rules/imports/`: import checks (DEC-51, DEC-65);
  - `rules/payroll/salary.py`: salary rows (DEC-06).
- **Explanation beyond limits:** approving an undecided day whose worked time, start, end or break differs from the plan by more than its per-country limit (settings `explanation_limit_*_minutes`, 15 by default) needs an Explanation comment by the supervisor or anyone above (`rules/attendance/explanation.py`; `attendance` service `record_decision`, 409 `EXPLANATION_REQUIRED`; the day's API carries `explanation_needed` / `explanation_given`; DEC-95).
- **Role fit:** Designated Driver only for Workers, Supervisors and Superintendents; a designation only for the roles it lists (`lookup_values.roles`, Settings › Managed Lists; none: every role). Rule in `rules/role_fit.py`; checked in the `org` service (create, edit, profile details, a due change) and the import; the web form filters the designation dropdown and disables the driver option (DEC-94).
- **Accommodation:** a new Worker needs an answer, a camp or self accommodation (`rules/accommodation.py`; `org` service 422 `ACCOMMODATION_CHOICE_REQUIRED`; import `SELF`); other roles may be left without one (owner, 2 Jan 2027). Self is stored as no accommodation.
- **Joining:** the join date is required for a new employee (form, `POST /employees`, import `JOIN_DATE_REQUIRED`) and can't be cleared (`org` service, 422 `JOIN_DATE_REQUIRED`); an older employee without one is paid the whole month and listed in the payroll draft's issues (`NO_JOIN_DATE`, `payroll` service `get_run_issues`; owner, 22 Dec 2026).
- **Leaving:** deactivation with a last working day (`employment_end_date`), DEC-90. A country move or correction is in `org/country_history.py` and `payroll/country_correction.py` (DEC-86, DEC-87).

### 2.2 Sites, job items and boundaries
- **Code:** `jobs` service. Job items generate `job_occurrences` from their frequency: `rules/jobs/frequency.py` and `occurrences.py` (DEC-11, DEC-09, DEC-48). Boundaries are PostGIS polygons on `worksites` and `accommodations`. `worksite_supervisors` drives scope (DEC-57).
- **Budget:** `budget` with `rules/jobs/budget.py` (DEC-29, DEC-37, DEC-59).
- **Accommodations:** `org` service (`update_accommodation`). One can't be deactivated while active employees live there (409 `ACCOMMODATION_HAS_RESIDENTS`; owner, 1 Jan 2027); the list carries each one's `resident_count`.

### 2.3 Schedules and day plans
- **Base Planner** (the standing weekly pattern): `base_roster_templates` and `base_roster_entries`. The daily **`roster_materialise`** job (and every template save or leave decision) turns them into `scheduled_work` rows, `source = TEMPLATE`, from tomorrow to `roster_materialise_weeks` ahead (`scheduling/materialise.py`, ADR-032).
- **Operational Planner:** edits `scheduled_work` directly. `scheduled_work` is **the day plan everything else reads**: attendance, day close, pending visits, payroll, the live map and the phones.
- **Leave and reassignments:** `leave_requests` and `reassignment_requests`. They are requested, then approved in the approvals inbox (`api/scheduling.py`, `/approvals` and `/approvals/counts`). Rules:
  - `rules/scheduling/leave.py`: DEC-78;
  - `rules/scheduling/reassignment.py`: DEC-43;
  - `rules/scheduling/validation.py`: DEC-36;
  - `rules/scheduling/suggestions.py`: DEC-52.
- **Today's template slots without a row** are merged in by `scheduling/day_plan.py`, the same way the phone does.
- **To the phones:** `sync/day_plans.py` decides what a phone shows for a date (leave › holiday worked › holiday › scheduled › weekly off). Changes reach `sync_changes` through the sync listeners. The phone reads `/mobile/sync/snapshot` and `/mobile/sync/changes`, then acknowledges.
- **Planned times** come from **time rules**: `rules/time_rules.py` (DEC-03, DEC-41, DEC-71, DEC-12, DEC-76), effective-dated (DEC-35).

### 2.4 Phone events
- **API:** `POST /mobile/events/batch` (`events/routes.py`), after sign-in (`/mobile/auth/*`), device binding (`PUT /mobile/device`) and consent (`/mobile/consent`).
- **Tables:** `mobile_event_logs` is immutable. It is used for the last position (`employee_last_position`) and the live map's SSE stream (`api/live.py`, `stream_tickets`).
- **Then, in the same transaction**, `EventsIngested` goes to `attendance/listeners.py`. For each affected work date it:
  1. clears the day's no-activity alert;
  2. enriches the events against the planned worksites' and camps' boundaries (`events/enrichment.py`, PostGIS);
  3. **recalculates the day** (2.5);
  4. closes pending visits that a late upload confirmed.
- **Rules:** `rules/attendance/verdicts.py` handles clock tampering (DEC-14), and `rules/geo_bounds.py` the country map areas. The setting `allow_outside_locations_for_testing` (DEC-97, off) silences the outside-country warning: `settings.outside_locations_allowed`, read by `jobs.import_boundaries` and the master import's `_flag_boundary_country`; on the web, `features/map/testingLocations.ts` for My Location and the *Testing mode* banner.

### 2.5 Attendance calculation
- **Code:** `AttendanceService.recalculate_day` (`attendance/service.py`). The **engine** is `rules/attendance/engine.py`, with:
  - `visits.py`: visits and missing exits (DEC-05, DEC-24);
  - `gaps.py`: tracking gaps (DEC-04);
  - `manual_times.py`: manual times.
- **Inputs:** the day's events, `scheduled_work`, time rules, public holidays, weekly off, approved leave, and settings as of the work date.
- **Outputs:**
  - one `attendance_records` row per worker-day (DEC-16);
  - a new `attendance_calculations` version each time (never overwritten);
  - `site_visits` and `tracking_gaps`;
  - status, worked minutes, OT1 and OT2, shortfall, variation, flags and review reasons.
- **Rules in the engine:**
  - overtime: DEC-01, DEC-88;
  - status: DEC-17;
  - rounding: DEC-19;
  - who is measured how: DEC-49;
  - a driver's plan: DEC-76;
  - utilisation: DEC-28;
  - paid days off: DEC-89;
  - grace: `grace_period_minutes`.
- **Locked days:** a day covered by an approved payroll of its country isn't recalculated (`payroll/locks.py`).
- **Approved attended minutes** (`attendance/attended.py`) is the one definition used by job cost allocation and planned vs actual.

### 2.6 Day close and the daily follow-up jobs
- **`day_close_<country>`** (`attendance/day_close.py`, `rules/attendance/day_close.py`) runs after the country's day ends, plus `day_close_delay_minutes` (default 120). Each planned worker-day with no attendance is calculated: no visits → **ABSENT**, flagged `NO_ATTENDANCE_EVENTS`, sent to review. Leave, weekly offs and public holidays are skipped (DEC-89).
  - Each worker-day runs in its own savepoint. Failures raise one `DAY_CLOSE_INCOMPLETE` alert per country and day (v1.82.0).
- **`pending_visits_<country>`** (`attendance/pending_visits.py`): a planned site visit that didn't happen becomes a `pending_visits` row (DEC-32), explained, rescheduled or closed in the web. *Escalated* means OPEN and at least `pending_visit_escalation_days` (3) past due, the age counted in the worksite's country date. **One rule:** `VisitEscalation` (`attendance/pending_visits.py`) is used by the list and its `escalated_only` filter, the dashboard count (`api/dashboard.py`) and the Pending Visits report (v1.94.0).
- **`watchdogs`** (every 15 minutes, `attendance/watchdogs.py`): no-activity and silent or stale phone alerts.

### 2.7 Approvals
- **Attendance:** days with overtime, a variation or flags wait in review. Approve or reject (with a reason) in Attendance or Approvals: `attendance_approvals`, the record's review state, audited.
- **Not before the day is over** (`attendance/decision_window.py`, client feedback 22 Dec 2026): a decision opens at the scheduled end (planned return to accommodation, else last site end) plus the day's grace minutes, in the employee's country time on that day; an end at or before the start is the next morning; no scheduled times: when the date is over. Earlier: 409 `DAY_NOT_OVER`. Applies to approve and reject, every role.
- **Who decided** (client feedback 22 Dec 2026): the day's details list each decision with the approver's name, designation (Trade/Designation, else the role), time in the employee's zone and comment; comments name their author the same way (`api/attendance.py`, `_people`).
- **Who may approve** follows the crew chain (DEC-10). Visibility through a worksite is read-only (DEC-57, `rules/scope.py`, `scheduling/scope.py`). Admin-only actions: DEC-61.
- A short day is deducted only once approved (DEC-85). Approved overtime is paid.
- **The inbox:** `/approvals` and `/approvals/counts` (leave, reassignments, attendance), with the top bar's badge.

### 2.8 Payroll: draft, change, re-run, approve
- **Generate:** the web calls `POST /payroll/runs/jobs`, which starts a **background job** (`tasks`, `background_jobs`, with progress, `GET /background-jobs/{id}`) running `PayrollService.generate_draft_run`. `POST /payroll/runs` does the same synchronously. It covers one country and one whole calendar month (DEC-79, `rules/payroll/period.py`). It writes `payroll_runs` and one `payroll_records` row per worker (with a snapshot), plus `job_cost_allocations`.
- **Rules:**
  - `rules/payroll/formulas.py`: OT rates, provisions, gross and net, staff cost (DEC-01, DEC-29, DEC-30, DEC-39);
  - `shortfall.py`: deductions (DEC-75, DEC-80, DEC-85, DEC-88, DEC-89);
  - `leave.py`: leave pay (DEC-78, DEC-80);
  - `employment.py`: joiners and leavers prorated by calendar days (DEC-90);
  - `allocation.py`: supervision cost to worksites (DEC-77);
  - `payroll/breakdown.py`: the salary components;
  - the pay period: DEC-07.
- **Issues** (`/payroll/runs/{id}/issues`): pending attendance, missing salary, missing standard hours, no scheduled work, joiners and leavers, inactive workers without a last working day.
- **Re-run:** generating a month that has a draft replaces it (`run_no` goes up). A draft is **refused at approval** when anything it used changed after it was run (PAY-3, `PAYROLL_DRAFT_STALE`).
- **Approve** (`/payroll/runs/{id}/approve`, Admin): the month is final. Its days are locked (`payroll/locks.py`), and `PayrollRunApproved` makes reports store the month-end reports after commit (`generated_reports`). Workers see their payslip at `GET /mobile/me/payroll`. A draft can be cancelled (DEC-79).
- **Month-end reminder:** the dashboard's amber banner from the 1st (DEC-45).

### 2.9 Reports and exports
- **Code:** `reports/registry.py` lists **15 reports**:
  - attendance: `daily-attendance`, `monthly-attendance`, `late-early-departure`, `project-attendance-summary`;
  - movement and visits: `employee-movement`, `site-visits`, `transportation-time`, `pending-visits`;
  - workforce: `employee-utilization`, `staffing-gaps`, `weekly-roster`, `document-expiry`;
  - pay and cost: `payroll`, `provisions-staff-cost`, `job-costing`.
- **Each report** has a handler in `reports/handlers/` and its formats in its spec. The formatters are in `reports/formatters/` (Excel, CSV, PDF).
- **API:**
  - `GET /reports/{key}` returns data on screen;
  - `POST /reports/{key}/export` creates a `report_exports` row (202), then `/exports/{id}/download`;
  - stored month-end reports are under `/generated-reports`.
- **Filters are checked first** (`reports/checks.py`, both routes): an unreadable date, From after To, over 366 days, attendance history starting after today, or a bad month is a 422 `INVALID_REPORT_FILTERS`, before any export row. Only `weekly-roster` and `staffing-gaps` may look ahead (`FUTURE_DATE_REPORT_KEYS`).
- **Visibility:** salary and cost reports are Admin only (DEC-47). The others are scoped (DEC-57). Reports history: DEC-46.

### 2.10 Archive and retention
- **`yearly_archive`** (daily; acts once a year is over): it encrypts the previous year's events into an archive (`archive_records`, `archive/crypto.py`, key `ARCHIVE_ENCRYPTION_KEY`) **without purging**, streamed in chunks of 5,000 rows and encrypted in a thread (`archive/package.py`, PERF-2). Purging a year is a separate, confirmed Admin action, allowed from 1 Feb of the year after next (`purge_allowed_from`). The year's rows (`archive/repository.py`, `_year_event_ids`): visits and gaps by `work_date`, events by their date in the worker's country, less any event a visit or gap of another year points at; the purge also deletes last positions copied from purged events (PRIV-5). The five foreign keys to `mobile_event_logs` are indexed (migration 0047, PERF-1).
- **`retention_purge`** (daily): `sync_changes` older than 60 days, expired alerts after 6 months, old stream tickets (DEC-38).
- **The data export for a worker** (DSAR): `archive/dsar.py`. Anonymising expired employees: `ArchiveService.anonymise_expired_employees`.
- **Open before 1 Feb 2027:** PERF-1 and PRIV-5 (PROJECT-STATUS §0.2).

### 2.11 Supporting jobs and checks
| Job (`fw/worker.py`) | When | What |
|---|---|---|
| `profile_changes` | daily, at each country's day change | applies future-dated changes, including country moves (DEC-68, DEC-86) |
| `document_expiry` | daily | document expiry alerts |
| `backup` | 02:30, written by `infra/backup/backup.sh` | recorded in `scheduled_job_runs` so the dashboard shows it (v1.82.0) |
| one-off jobs | once after the deploy that brings them | `recalc_paid_days_off_dec89`, `shift_end_dates_dec90`; they retry after 6 h if they fail |

- **All jobs** keep their state in `scheduled_job_runs`.
- **The scheduler:**
  - takes one advisory lock, so only one runner works at a time;
  - catches up day jobs for up to 31 days;
  - on failure, raises one deduplicated `JOB_FAILURE` alert per job and retries after 15 minutes;
  - records each pass's end as `scheduler_pass`.
- **The Admin dashboard's red banner** comes from `job_health.py`. Settings › System lists the jobs and has *Run due jobs now*.

## 3. The country model
- **One server, every country** (DEC-74, DEC-84). The countries are rows of the **`countries` table** (DEC-96, migration 0045; before v1.108.0 a fixed list in code, DEC-73): code, name, short name, currency code and symbol, time zone, weekly off, map area, active.
  - **Where the list is read:** `rules/countries.py` holds the copy each process uses (`active_countries()`, `country_codes()`, `get_country()`; never copied into a module constant). `settings/countries.py` `load_countries` refreshes it: the API at startup and after each change, the worker at the start of every pass. Its seed (`SEED_COUNTRIES`, AE and SA) is used until the table is read.
  - **Database:** `employees`, `worksites` and `public_holidays` have foreign keys to `countries.code` (they replaced the `country IN (...)` checks).
  - **Web:** the Shell loads `GET /countries` after sign-in, before any page (`features/countries`); `countries.generated.ts` (`tools/export_countries.py`) is the seed it starts from.
  - **Adding a country** (`POST /countries`, Admin): it copies every company setting and the company and drivers time rules of a chosen country; its own currency and weekly off replace the copied ones. **Editing:** the code never changes; the currency code and time zone only while no employee, worksite or payroll run uses it. **Deactivating:** refused for AE (the default) and while active employees or worksites use it. Settings › Reset database puts the list back to the seed.
- **Every record carries its country** (DEC-34):
  - `employees.country`;
  - `worksites.country`;
  - `public_holidays.country`;
  - company settings are per country (`company_setting_values`, effective-dated, DEC-35; doc 16);
  - **payroll runs are per country and month** (DEC-79).
- **Time:** timestamps are UTC. The **work date is the site's local date** in its country's time zone (`core/clock.py`: `site_today`, `get_country_timezone`). Day jobs run per country (`day_close_AE`, `day_close_SA`…).
- **Money is in the worker's country's currency.** Salaries carry no currency of their own (DEC-86).
- **History:** `org/country_history.py` (`CountryTimeline`) answers "which country was this worker in on that day". Past days keep their country after a move (DEC-86) or a correction (DEC-87).
- **A worker whose country differs from the worksite's** gets a warning, never a block (DEC-73).
- **`DEPLOYMENT_COUNTRY`** (setting, default `AE`) is only a default: `/health`, a report filter default, the import default, lockout's home country, and the scheduled jobs view.
- **Payroll rules per country:** every payroll money rule is a company setting read with the run's (or the worker's) country: overtime divisor and multipliers, HR overhead, provisions, gratuity days (`gratuity_days_per_year`), leave salary divisor (`leave_salary_divisor`), shortfall rules, paid leave types, currency. Checked 3 Jan 2027: gratuity, leave salary and the salary list's HR overhead were fixed numbers until v1.107.0.
- **Settings › Countries** (`web/src/features/countries/CountriesPanel.tsx`, Admin) edits the list; every amount on the web is labelled with its currency's symbol (`features/format/money.ts` `formatMoney` → `symbolForCurrency`).

## 4. Where to change what
| To change… | Start in |
|---|---|
| a calculation (hours, pay, cost) | `backend/src/fw/rules/` (pure, unit-tested), then the module that calls it |
| who can see or approve what | `rules/scope.py`, `scheduling/scope.py`, `rules/hierarchy.py`; doc 02 |
| a setting's default or visibility | `settings/defaults.py`, `rules/settings_visibility.py`; doc 16 |
| what a phone receives | `sync/` and `docs/mobile/` (a contract change needs the owner's approval) |
| a timed job | `fw/worker.py` and `job_summary.py`; runbook 11 §3 for the deploy summary |
| a report | `reports/registry.py`, `reports/handlers/`, `reports/formatters/`; doc 12 |
| a screen | `web/src/features/<area>/` and `web/src/routes/`; doc 10; its Playwright test in `web/e2e/` |
| the database | a migration (`.agents/skills/db-migration`), doc 07 |
