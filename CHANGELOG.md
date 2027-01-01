# Changelog
All notable changes. Format: Keep a Changelog. Mobile-contract changes are also logged in `docs/mobile/sync-contract.md` §14 and `docs/mobile/README.md`.

## [1.114.3] - 2027-01-02

### Fixed
- **The web no longer signs people out about every hour (FE-4):** it renews the 60-minute access token through the httpOnly refresh cookie 2 minutes before it expires, and when a call is answered 401, then sends that call once more, so the page and unsaved forms stay. One renewal at a time, across tabs (Web Locks), because the server rotates the refresh token; the renewal is a `keepalive` request, so leaving the page can't cancel it after the server rotated the cookie, and a refused renewal is tried once more after 1.5 s, when the next page's renewal raced the previous page's (within the server's 60 s reuse grace, so the retry never ends the sign-in; both seen in CI). When the session can't be renewed, the sign-in page gets `?next=` and signing in returns to the page. New `web/src/api/sessionRefresh.ts` with unit tests; Playwright `session-refresh.spec.ts` (shots 75, 76).

## [1.113.0] - 2027-01-02

### Fixed
- **The yearly archive no longer builds the year in memory (PERF-2):** rows are streamed from the database in chunks of 5,000 and encoded, gzipped and encrypted into the file in a thread, off the event loop (`modules/archive/package.py`, `crypto.StreamEncryptor`, `decrypt_file_chunks`). Peak memory stays about 115 MB above the baseline at 200 k and 600 k events; the whole-year build took 1.2 GB more at 200 k. The self-check, *Verify* and `tools/decrypt_archive.py` read in chunks. The package format is unchanged (`metadata` is now the last key), so older archives still verify. File names get a random suffix, so two archives in the same second no longer overwrite each other. New `test_archive_streaming.py`.

## [1.112.0] - 2027-01-02

### Fixed
- **The yearly purge can finish (PERF-1):** migration `0047_purge_indexes` adds indexes, concurrently, on the five foreign keys to `mobile_event_logs` (`site_visits` entry and exit, `tracking_gaps` disabled and enabled, `employee_last_position.last_event_id`). 100 k events purge in about 4 s on a test database; the audit measured 61 k in 702 s.
- **The yearly purge no longer aborts (PRIV-5):** it deletes the last known positions copied from the purged events; events belong to the year of their date in the worker's country, the rule visits and gaps use; an event a visit or gap of another year still points at stays. The archive holds the same events. New `test_yearly_purge.py`.

## [1.111.0] - 2027-01-02

### Added
- **Client release notes `docs/releases/v1.111.0.md`** (releases 1 and 2, everything since v1.90.0: PRs #110–#129, migrations 0042–0046), and its row in `docs/releases/README.md`. v1.90.0's row now says released (30 Dec).

## [1.110.0] - 2027-01-03

### Added
- **A testing option for locations outside the UAE and Saudi Arabia** (release 2; client feedback 22 Dec 2026; owner 3 Jan 2027, DEC-97). New global company setting `allow_outside_locations_for_testing`, **off** by default (migration 0046). Turned on in Settings › Company Settings:
  - **My Location** on the boundary editor works anywhere (a position rougher than 2 km is still refused);
  - a boundary outside the country gets **no `OUTSIDE_COUNTRY` warning** in the boundary import and the master import;
  - the boundary editor shows an amber **Testing mode** banner so nobody draws real boundaries by mistake.
  - Swapped longitude/latitude is still refused. The phones aren't changed.

### Tests
- `test_testing_locations.py`: the setting is seeded off; an outside boundary warns when off and not when on.
- Playwright `testing-locations.spec.ts` (shot 74): the banner appears while the setting is on. Web unit tests for My Location and the setting.

## [1.109.0] - 2027-01-03

### Added
- **Settings › Countries** (Admin; release 2, Settings › Countries step 3, DEC-96). The list of countries (name and code, currency code and symbol, time zone, weekly off, status), *Add country* with **Copy settings from**, *Edit*, and *Deactivate* / *Reactivate* with a confirmation. The server's reason is shown when it refuses (currency code or time zone of a country in use; a country with active employees or worksites; the UAE). Every country picker reads the new list after a change.
- **The currency symbol wherever money is shown:** every amount on the web (`formatMoney`) is labelled with its currency's symbol from Settings › Countries. Until a symbol is set it is the currency code (AED, SAR), so nothing changes by itself.

### Tests
- Playwright `countries.spec.ts` (shots 71–73): add a country, see it in the holiday picker, a symbol on a UAE salary, deactivate. `settings.spec.ts` lists the new menu item.
- Web unit test: amounts use the symbol once one is set.

## [1.108.0] - 2027-01-03

### Added
- **Countries in the database** (release 2, Settings › Countries step 2; DEC-96). The owner's brief: "Admin can add/edit/deactivate a country (name, code, currency code and symbol, time zone, weekly off). A new country copies all settings from a chosen existing one."
  - New `countries` table (migration 0045) with AE and SA as they were; the currency symbol starts as the currency code, so nothing shown changes.
  - `GET /api/v1/countries` (any signed-in user), `POST /api/v1/countries` and `PATCH /api/v1/countries/{code}` (Admin).
  - **A new country** copies every company setting and the company and drivers time rules of the chosen country; its own currency and weekly off replace the copied ones.
  - **Editing:** the code never changes; the currency code and time zone change only while no employee, worksite or payroll run uses the country (`409 COUNTRY_IN_USE`).
  - **Deactivating** is refused for AE and while active employees or worksites use the country. An inactive country leaves the pickers, the daily jobs and the allowed values; its records keep it.
  - Every change is audited.

### Changed
- The country list is read from the table: the API loads it at startup and after every change, the worker at the start of every pass, the web after sign-in (before any page shows). `fw.rules.countries` keeps that copy; the old constants `COUNTRIES` and `COUNTRY_CODES` are gone, so nothing holds a stale copy. Import templates read the allowed country values when used.
- `employees`, `worksites` and `public_holidays` have foreign keys to `countries` instead of the `country IN ('AE', 'SA')` checks.
- Settings › Reset database also puts the country list back to AE and SA.
- `tools/export_countries.py` writes the seed list the web starts from (`SEED_COUNTRIES`, now with the symbol and the active flag).

### Tests
- New `test_settings_countries.py`: anyone signed in reads the list; adding a country (Admin only) copies the settings and time rules and the country is used at once (validation, time zone, daily jobs, symbol, map area); the currency and time zone lock once used; deactivation waits for active employees; AE can't be deactivated; bad fields and sources are refused.
- `test_countries_and_accommodations.py`: checks the foreign keys instead of the old check constraints.

## [1.107.0] - 2027-01-03

### Fixed
- **Payroll rules per country** (release 2, Settings › Countries step 1; the owner's brief: "First check no payroll rule is hard-coded per country; make any that are into settings").
  - Gratuity (basic / 365 × 30) and leave salary (basic / 12) used fixed numbers, although the settings `gratuity_days_per_year` and `leave_salary_divisor` exist. Payroll drafts, the salary list, salary revision lines and the job budget now read the country's values. A missing one stops the calculation with `SETTING_MISSING`, like the other money settings (DEC-58).
  - The salary list's HR overhead used a fixed 5%; it now reads `hr_overhead_rate` for the worker's country.
  - With the seeded values (30, 12, 5%) every amount is the same as before.

### Added
- Tests: `test_provision_bases.py`.

## [1.106.2] - 2027-01-03

### Added
- **Mandatory explanation beyond the permitted limits** (release 2; client feedback of 22 Dec, "Require supervisors to provide explanations whenever planned and actual working hours, start time, end time or break duration vary beyond permitted limits"; owner, 2 Jan 2027, DEC-95).
  - Four per-country settings, 15 minutes each way: `explanation_limit_worked_minutes`, `_start_`, `_end_`, `_break_` (migration `0044_explanation_limits`).
  - A day beyond one can't be approved until the crew supervisor, or anyone above them, adds an **Explanation** comment: 409 `EXPLANATION_REQUIRED` with the reasons. Rejecting stays possible.
  - The day's drawer says what is beyond its limit ("started 25 min late (limit 15 min)") and disables Approve; the comment form starts at *Explanation*.
  - `GET /attendance` and `/attendance/{id}` carry `explanation_needed` and `explanation_given`.
- Tests: `test_explanation_limits.py`, the Playwright `explanation.spec.ts` (the admin enters times 40 minutes late on one of the supervisor's days; the supervisor explains it); `attendance.spec.ts` explains a day when needed before approving.
- The demo activity generator explains a day beyond a limit (as engineer 2901) before approving it.

## [1.105.0] - 2027-01-03

### Changed
- **Role and designation combinations** (release 2; client feedback of 22 Dec, "Restrict incompatible role and designation combinations by automatically disabling irrelevant options"; owner, 2 Jan 2027, DEC-94).
  - **Designated Driver** only for Workers, Supervisors and Superintendents. On the new-employee form it is disabled for an Engineer; in the profile's details *Yes* is disabled. The API and the import refuse it (`DRIVER_NOT_FOR_ROLE`).
  - **Designations by role:** Settings › Managed Lists has a *Roles* column; the new-employee *Trade / Designation* dropdown lists only the designations for the chosen role, and changing the role clears one that no longer fits. The API and the import refuse other pairs (`DESIGNATION_NOT_FOR_ROLE`). A designation with no roles fits every role.
  - Existing employees are checked only when their role, designation or driver flag changes.
- Migration `0043_designation_roles`: `lookup_values.roles`, with the owner's defaults for the seed designations.

### Added
- `PUT /lookups/staff_grade_description/{id}/roles` (Admin, audited `LOOKUP_VALUE_ROLES`).
- Tests: `test_role_fit.py`, the Playwright `role-designation.spec.ts`, unit tests for the web rules.

## [1.104.0] - 2027-01-03

### Changed
- **Accommodation: required for a new Worker, optional for the other roles** (release 2; client feedback of 22 Dec, "Make accommodation selection optional for Engineers and other roles that do not require location tracking"; owner, 2 Jan 2027).
  - Before, every role had the same field, defaulting to "None / Self Accommodation", so a worker could be saved with no camp by leaving it.
  - Now a new Worker needs an answer: a camp, or *Self accommodation*. This applies on the form, in the API (`self_accommodation: true`, else 422 `ACCOMMODATION_CHOICE_REQUIRED`) and in the import (`SELF`, else `ACCOMMODATION_CHOICE_REQUIRED`).
  - Supervisors, Superintendents and Engineers: the field is marked *(optional)* and blank by default.
  - Self accommodation is stored as no accommodation, as before.
- **Import:** an existing employee's camp change (a new code, or `SELF`) is now an UPDATED row and is applied. Before, it was left out unless another column changed too.

### Added
- Tests: `test_accommodation_answer.py` (rule, API, import), the Playwright `accommodation-optional.spec.ts`; the Employees Playwright test checks the required field.

## [1.103.1] - 2027-01-02

### Added
- **Grade codes filtered by designation** (release 2; client feedback of 22 Dec, "Grade code mapping": "if Team Leader is mapped to G3, the dropdown should display only G2, G3 and G4").
  - The Admin maps a designation to a grade level in Settings › Managed Lists (*Grade level*).
  - The Grade Code dropdowns (new employee, the employee's profile details, a job item's planned grade) then offer that level and the adjacent ones, with a line saying so. Adjacent means the next existing level below and above (G14 → G11, G14, G16).
  - A designation with no level offers every grade, as before, and a record's current grade stays selectable.
  - API: `GET /lookups/grade_code/for-designation`, `PUT /lookups/staff_grade_description/{id}/grade-level` (Admin, 422 `UNKNOWN_GRADE_LEVEL`), `grade_level` on staff type rows. Migration `0042_designation_grade_level` (a nullable column).
  - **Default levels** (owner, 2 Jan 2027; DEC-92): the migration and Reset database give the seed designations their levels: G1 Gardener Helper and Gardener - Hand Watering; G2 Gardener Expert, Irrigation Technician and Palm Tree Technician; G3 Team Leader; G5 Foreman Without DL and Supervisor; G6 Foreman With DL; G7 Superintendent; G11 Admin; G16 Irrigation, Landscaping and HSE Engineer and Commercial - QS; G20 Project Manager. A designation that already has a level keeps it.
- Tests: `test_designation_grades.py` (the rule and the API), lookup unit tests, the Playwright `grade-by-designation.spec.ts`.

## [1.102.0] - 2027-01-02

### Changed
- **The join date is required and never guessed** (owner answer, 22 Dec 2026; release 1). Payroll pays from it, and a missing one silently paid the whole month.
  - New employees: required on the form, by `POST /employees` (422 without it) and by the import (`JOIN_DATE_REQUIRED` error for a new Tally ID; a blank cell keeps an existing employee's date).
  - It can be changed but not cleared (`PATCH /employees/{id}` with `join_date: null`: 422 `JOIN_DATE_REQUIRED`). The Admin now has a *Join date* field on the Profile tab.
  - Existing employees without one: the payroll draft still pays the whole month and lists them (`NO_JOIN_DATE`, "No join date: set it, then re-run"; `no_join_date_count`), shown in the draft's issues panel.
- **Demo workbook:** the 32 mock employees have join dates (2021 to 2025), so it still imports with no errors.

### Added
- Tests: `test_join_date_required.py` (API and import), the `NO_JOIN_DATE` draft issue and its re-run, and the Employees Playwright test fills the required date.

## [1.101.1] - 2027-01-01

### Changed
- **Deactivated accommodations** (release 1; client feedback of 22 Dec, "Deactivated accommodations should remain visible, with an option to reactivate them"). On the Accommodations tab the Admin gets an **Active / Deactivated / All** switch with counts, a line saying how many deactivated ones are hidden (*Show deactivated*), greyed rows with a *Deactivated* badge, and a **Reactivate** button (was "Activate"), with a confirmation that says what each action does. Before, "Status: All" showed only the active ones, because the page didn't ask for the others. The API already allowed reactivation (Admin, DEC-61).
- **An accommodation can't be deactivated while active employees live there** (owner, 1 Jan 2027). Deactivating used to move no one, so they kept a closed camp. `PATCH /accommodations/{id}` with `is_active: false` now returns 409 `ACCOMMODATION_HAS_RESIDENTS` naming up to 5 Tally IDs; `GET /accommodations` rows carry `resident_count`, shown in a new Employees column, and Deactivate is off with a tooltip while it isn't 0.

### Added
- Tests: the Playwright `accommodation-status.spec.ts`; `test_an_accommodation_with_residents_cannot_be_deactivated`.

## [1.100.2] - 2026-12-31

### Changed
- **Employees search** (release 1; client feedback of 22 Dec, "Improve the search bar width, appearance and clear-search functionality"). The search was squeezed between four filters and had no way to clear it. It now has its own full-width line above the filters, a clearer 40px box, and a *Clear search* (x) button once there is text; Esc clears it too. A new `SearchField` in the ui layer (shown in /dev/ui) so other lists can use the same box.

### Added
- Tests: `SearchField` component tests and the Playwright `employee-search.spec.ts`.

## [1.99.3] - 2026-12-31

### Changed
- **Long tables keep their header row and first column in view** (release 1; client feedback of 22 Dec, "Horizontal scrolling across pages"). The sideways scrollbar was only at the bottom of a long table, so on a long list you had to scroll to the end of the page to move sideways. A long list now scrolls inside a box that fits the window, so its sideways scrollbar is always on screen (and always shown, not only on hover); the header row stays at the top and the first column (the worker) at the left. Employees keeps the checkbox and the name; Attendance keeps both header rows. Used on Employees, Attendance, Reports results, Payroll, Pending Visits, Approvals, Documents, Users, Devices and Audit Logs (`tokens.css`, `.fw-table-scroll`).

### Added
- Tests: the Playwright `sticky-tables.spec.ts` (Employees and Attendance at 1000×700: the box ends on screen, the header row stays at the top, the first column at the left).

## [1.98.0] - 2026-12-31

### Changed
- **Settings has a side menu** (release 1; client feedback of 22 Dec, "Horizontal scrolling in Settings" and "Default password management"). The 12-tab strip scrolled sideways, so Passwords and the Admin's sections were out of sight. Every section is now listed on the left in four groups (Company & rules, Lists & pay, Access & privacy, System), and stays in view while the section scrolls. In a narrow window the menu sits above the content. Opening a section keeps `?tab=` in the address.

### Fixed
- `backend/uv.lock` named the backend 1.96.0 in v1.97.0; it follows the version again.

### Added
- Tests: the Playwright `settings.spec.ts` (every section in view without sideways scrolling, Passwords opens from the menu, the menu fits a narrow window).

## [1.97.0] - 2026-12-31

### Added
- **Attendance approver details** (release 1; client feedback of 22 Dec: "Display the name, designation, approval date and time of the user who approved the attendance"). The day's *Review & Comments* tab lists every decision: Approved or Rejected, the approver's name and designation (the employee's Trade/Designation, else the role's name; the standalone Admin is "Administrator"), the date and time in the employee's time zone, and the decision comment. Before, decisions weren't shown anywhere and the API named every reviewer "Reviewer".
- Comments name their author with a designation; the API said "User" for every author.
- API (additive, web only): `reviewer_role` and `reviewer_designation` on a record's approvals, `author_role` and `author_designation` on its comments.
- Tests: `test_approver_details.py` (an engineer with a Trade/Designation and the standalone Admin, through the decision, comment and day responses); the Playwright `attendance.spec.ts` checks the decision with its approver and comment after approving.

## [1.96.0] - 2026-12-31

### Fixed
- **Attendance could be approved before the day was over** (release 1; client feedback of 22 Dec, "Premature attendance approval"). A day can now be approved or rejected only from its scheduled end (the planned return to accommodation, else the last site end) plus its grace minutes, in the employee's country time. An overnight shift opens the next morning; a day with no scheduled times when its date is over. Earlier decisions get 409 `DAY_NOT_OVER` with the time it opens (`attendance/decision_window.py`).
- **Screens:** the attendance day's Review panel and the Approvals page say "Can be decided from 17:10 Dubai time on …" and keep Approve and Reject disabled until then.

### Added
- `decision_opens_at` on attendance records and the Approvals inbox's attendance rows (also `time_zone`); additive, web only.
- Tests: `test_decision_window.py` (day shift in Dubai and Riyadh, overnight, last-site end, no times; the API refuses at 17:09 and accepts at 17:10, approve and reject, the record and the inbox carry the time). The Playwright `attendance.spec.ts` skips days still running and checks their message.

## [1.95.0] - 2026-12-31

### Fixed
- **Report downloads with a bad date answered "An unexpected error occurred"** (release 1; client feedback of 22 Dec, "Invalid report generation date", Daily Attendance in Excel). The export read its filters inside the job, so a date it couldn't read failed as a 500, on every date report and every format. Now every report run and export checks its filters first (`reports/checks.py`) and answers **422** `INVALID_REPORT_FILTERS` with a clear message: a date it can't read, From after To, more than 366 days, attendance history starting after today, a month outside 1–12. A refused export leaves no FAILED job. Valid dates with no data (before any data, today before day close) still give a file.
- **Reports page:** Run Preview and the exports wait for a valid range ("The From date is after the To date."); a 422 shows the server's message, or each field's reason. The year list was fixed at 2026 and 2025; it now shows the last three years (2027 starts tomorrow).

### Added
- Tests: `test_report_dates.py` (every date report, every format: unreadable, reversed, over 366 days, future; Daily Attendance before any data, today, and today to next week in xlsx, csv and pdf) and the Playwright `report-dates.spec.ts`.

## [1.94.0] - 2026-12-31

### Fixed
- **Pending visits: "3+ Days Escalated Only" showed visits under 3 days** (release 1; client feedback of 22 Dec). The web sent `escalated_only=true` and the API ignored it. `GET /pending-visits` now takes `escalated_only` and filters in SQL.
- **Visits pending 3 to 6 days weren't marked escalated in some places:** the list, the dashboard count and the Pending Visits report each had their own rule. The report used more than a fixed 3 days, the list the UTC date, the dashboard the server's date. One rule, `VisitEscalation` (`attendance/pending_visits.py`), is now used by all of them: OPEN and at least `pending_visit_escalation_days` (3) past due, counted in the worksite's country date.
- **The Company_Settings import template's example row** gave `pending_visit_escalation_days` 7, against the documented 3 (doc 16). It now says 3.

### Added
- `GET /pending-visits` returns `escalation_days` (additive; web only). The filter's label shows it: *N+ Days Escalated Only*.
- Tests: `test_pending_visit_escalation.py` (visits 0 to 11 days old through the list, the filter, the dashboard and the report; with the old code the filter returned the 0 and 2 day ones) and the Playwright `pending-visits.spec.ts`.

## [1.93.0] - 2026-12-31

### Fixed
- **Daily Attendance report: the worked-time variation** (release 1; client feedback of 22 Dec, "−9 h for an 8 h plan"). The report worked it out again, as worked minutes minus the time rule's planned site hours. It now shows the attendance engine's variation (worked − required), the number behind grace, the review flags and approvals, and the one on the web's day details and Approvals. A driver measured camp to camp (DEC-76) no longer shows overtime as variation, and a worked holiday (DEC-89) shows its +8 h.
- **The golden-month test** no longer ends xfailed: every day's report row must match the hand-worked table. A new test in `test_reports_api.py` covers the client's case (an absent day on an 8 h job with 9 h of site hours: −8 h).

## [1.92.0] - 2026-12-31

### Changed
- **GitHub Actions on Node 24** (audit TEST-9; the Node 20 deprecation warning on every run). Each action is at its newest major, pinned by commit SHA with the version in a comment: `actions/checkout` v7.0.1, `actions/setup-node` v7.2.0, `actions/upload-artifact` v7.0.2, `astral-sh/setup-uv` v10.4.2, `pnpm/action-setup` v6.1.1. The inputs we use are unchanged in those versions; setup-uv keeps its cache because we set `enable-cache: true`.
- **CI:** a read-only token (`permissions: contents: read`), a timeout on each job, and concurrency: a newer push to the same branch or pull request cancels the older run, never on main (Render waits for main's checks).

## [1.91.0] - 2026-12-31

### Added
- **Workflow *Refresh Render demo*** (manual; owner, 31 Dec; runbook 09 §9.1). It fills the Render demo with the E2E run's demo data: reset, the demo workbook, activity from the first day of last month, no payroll.
  - **How:** built on the runner, then copied to the demo's Neon database in one transaction (`tools/render_demo/wipe_public.sql`, then a dump of the public schema without owners, grants or PostGIS's rows). Sign-in sessions are cleared.
  - **Refuses:** unless the input is `REFRESH`, the demo API answers `staging` with the same migration head, and the database secret is a Neon host (`tools/render_demo/target_url.py`).
  - **Passwords:** from the `render-demo` environment's secrets. `RENDER_DEMO_ADMIN_PASSWORD` covers ADMIN001 and the three role users; `RENDER_DEMO_DEFAULT_PASSWORD` is the company default and the workers' phone password.
- **`.github/actions/demo-stack`:** E2E's demo-stack steps, now shared by both workflows.
- **`prepare_demo.py`** takes the company default from `FW_E2E_DEFAULT_PASSWORD`.

## [1.90.0] - 2026-12-31

A client release on its own (owner, 31 Dec): notes `docs/releases/v1.90.0.md`. The same code as 1.89.1. The release workflow tags only main's latest commit, and the notes' commit is that commit, so it carries the next version.

## [1.89.1] - 2026-12-31

### Fixed
- **Every endpoint answered before its database commit.** FastAPI ends a dependency with `yield` *after* the response is sent unless it is declared `scope="function"`, and `get_db` commits after its `yield`.
  - **Effects:** a request straight after a save could read the old data, and a commit that failed couldn't reach a client already told 200. The *E2E* run on #107's merge signed in a role user a second after the import, missed the account and failed. Render then skipped the commit, so the demo never got 1.88.0.
  - **Fix:** all 255 uses are `Depends(get_db, scope="function")`. `test_db_session_scope.py` walks every route and fails on any other form, and proves the behaviour through a real server. Rule added to the conventions and the add-endpoint skill.
- **The Render demo never migrated its database.** It ran the image's own start (uvicorn only), so the database stayed on 0035 from 10 Dec while the code needed 0041, and every sign-in answered 500. The runbook's `sh -c "alembic upgrade head && uvicorn ..."` failed on Render, which ran it without a shell.
  - **Fix:** `render.yaml` starts `python tools/render_start.py`, which migrates, then becomes uvicorn. Runbook 09 §2 has the one Render setting.

### Added
- **`/health/ready` reports the database's migration (`migration`) and the code's newest (`migration_head`).** The status code is unchanged, because the client server's container health check reads it.
- **The *Render demo check* fails when those two differ.** When the demo is behind main, it names any failed check on main's latest commit, because Render skips such a commit (runbook 09 §6 step 6).

## [1.88.0] - 2026-12-22

Release 1.0 for the client (`docs/releases/v1.88.0.md`).

### Fixed
- **Report exports answered 500 in the docker image** (since 2 Dec 2026, 8c6a685). This is the client's "An unexpected error occurred", and it affected the Render demo too.
  - **Cause:** the local storage adapter created a second "fallback" folder next to the code (`/app/src/storage`) and copied every file there. The image's unprivileged API user can't create that folder.
  - **Fix:** the old folder is now only read, for files saved there before 16 Nov 2026 (`LEGACY_DIR`), and never created or written.
  - **Also fixed by this:** the month-end reports stored at payroll approval, which failed the same way.
- **The Reports page saved the web page instead of the file** (since 16 Nov 2026). A finished export answered `download_url` without `/api/v1`.
  - **Fix:** both links the server builds now come from one helper, `export_download_url` / `generated_report_download_url`. I checked: every other link the web builds already has `/api/v1`.

### Tests
- **New tests:** `test_local_storage.py` checks that saving never creates or writes the old folder, even where creating it would be refused, and that old files are still found.
- **The export tests and the golden month now follow `download_url` as the page does,** instead of building the URL themselves. That is how the wrong link went unnoticed.
- **The reports e2e test no longer allows the known failures:** all 32 files must be the format asked for.

## [1.87.2] - 2026-12-22

### Tests
- **Web end-to-end tests with Playwright** (plan item 0.4; `web/e2e/README.md`; new workflow *E2E*, on every pull request and merge to main). The docker stack is filled with the demo data: reset, the demo workbook imported through the API (`tools/e2e/prepare_demo.py`), then the activity generator from the first day of last month. The tests cover:
  - sign-in and the main screen, with the menu each role must and must not see, for Admin, engineer, superintendent and supervisor;
  - Add Employee;
  - approving an attendance day;
  - drafting and approving last month's payroll;
  - every report downloaded in every format.

  A console error, page error or API 5xx fails a test. Screenshots of each main screen, the HTML report and failure traces are kept as the *e2e-results* artifact. From now on every screen change adds or updates a test, with before/after screenshots in the PR (conventions, PR template).
- `@playwright/test` 1.66.1 (dev dependency, Apache-2.0). The web's `/api` proxy target can be set with `FW_API_PROXY`. `pnpm lint` also type-checks `web/e2e`.

### Found, left for release 1
- **Report exports are broken on the client's server, in two ways.** The test is an expected failure on exactly these until release 1:
  - **In the docker image every export answers 500,** since 2 Dec 2026. The storage adapter always creates a fallback folder inside the code directory, which the unprivileged API user can't write to. This is very likely the client's "An unexpected error occurred".
  - **Where an export works,** its `download_url` misses `/api/v1`, so the page saves the web page instead of the file. This dates from 16 Nov 2026.
- The attendance decision comment isn't shown in the day's drawer after the decision.
- Add Employee accepts no join date, and that person is then paid in full for earlier months. To confirm with the owner.

## [1.86.2] - 2026-12-22

### Tests
- **The golden-month test** (`backend/tests/test_golden_month.py`, plan item 0.3; `docs/testing/golden-month.md`). One payroll month (Saudi Arabia, August 2026) driven through the real API: Admin setup, the phones' sign-in, password change, consent and daily uploads, day close, approvals, a leaver's deactivation, the payroll draft and its issues, a change that makes the draft out of date (refused), re-run, approval, the worker's payslip, and every report in every format it offers, with the stored month-end reports. Hours and money are checked against a hand-worked table (joiner and leaver prorated, an approved absence and short day deducted, holiday OT2 paid, unapproved OT1 not paid). Runs in CI with the backend tests, in about 25 seconds.
### Fixed
- **The Render demo stopped updating** after Render's auto-deploy was set to *After CI Checks Pass* (22 Dec): the Render demo check (v1.84.0) ran as a check on the merge commit and waited up to 25 minutes for the deploy, while Render waited for that check. The demo stayed on 1.84.0 after #104. The check now never waits. It runs after each merge and every 20 minutes, probes once, reports "deploy pending" for the first 60 minutes after main's latest commit, and fails only after that (runbook 09).

### Tests (continued)
- **It found a bug, left for release 1:** the Daily Attendance report computes the variation again from the time rule's site hours instead of showing the engine's. A driver's normal day shows +120 (engine 0), and a worked holiday shows 0 (engine +480). The test ends as xfailed on exactly these rows until release 1 fixes it; any other mismatch fails it.

## [1.85.0] - 2026-12-22

### Documentation
- **`docs/SYSTEM-MAP.md`** (plan item 0.2): how the system fits together. It covers the modules and their tables, the import layers and the event bus (who publishes and who listens), and the main flows: employee setup, sites, schedules and day plans, phone events, attendance calculation, day close and the daily jobs, approvals, payroll draft/re-run/approve, reports and exports, archive and retention. For each flow it names the code, tables, jobs and rules, with the DECs. It also describes the country model and has a "where to change what" table. It notes one known issue for release 1: the pending visit escalation is worked out in three places.
- **Read it every session:** `CLAUDE.md`, `AGENTS.md`, `.agents/rules/documentation.md` and the finish skill now say to read SYSTEM-MAP.md and PROJECT-STATUS §0 at the start of every session, and to update SYSTEM-MAP.md in the same PR as any change to a flow. `docs/README.md` lists it.
- **DEC-91**, releases to the client's server (the process from v1.84.0), supersedes DEC-82's automatic deploy to staging.

## [1.84.0] - 2026-12-22

### Changed
- **Release process** (owner, 22 Dec 2026; runbook 13). **Merges to `main` no longer deploy to the client's server.**
  - Merges go to the **Render demo** (demo data only), our internal test environment. Render deploys main by itself; the new **Render demo check** workflow (`demo-check.yml`) confirms, after CI, that the API runs the new version, the database answers, and the site and its `/api` rewrite work. It warns when the demo's `APP_ENV` isn't `staging`.
  - **The client's server gets tagged releases, by hand:** the new **Release to the client server** workflow (`release-client.yml`, `workflow_dispatch`, version `vX.Y.Z`). It checks the version, the tag (or makes it on main's latest commit when that is the version), that the commit is on main, its client release notes `docs/releases/vX.Y.Z.md`, and that CI passed on it; then deploys through the server's gate as before (backup, build, migrate, smoke test, deploy summary) and publishes the GitHub Release with the notes. An existing tag can be deployed again, which is also the way back.
  - The deploy steps (SSH, gate, deploy summary) moved, unchanged, into the reusable `deploy-server.yml`.
  - **Deploy staging (automatic)** is off, ready for a future staging subdomain: it needs the repository variables `FWT_STAGING_AUTO_DEPLOY=on` and `FWT_STAGING_AUTO_STACK`, and its own GitHub environment `staging-subdomain`.
- **Docs:** new runbook 13 (the release checklist: CI, the Render demo, release notes, backup, deploy, smoke test, deploy summary), `docs/releases/` (README and the client release notes template); runbooks 09 and 11, PROJECT-STATUS (§0.5, §3 with the 22 Dec plan, §5), the pilot plan, AGENTS.md and CLAUDE.md updated.

## [1.83.0] - 2026-12-17

### Documentation
- **The docs match the real server** (pre-pilot audit REL-1, PRIV-11). Doc 14 §5, §7, §9 and §11, runbooks 01 (superseded), 02 (rewritten), 03 and 10, doc 13, DEC-55 (superseded), ADR-009 and the legal docs now say what is true: the client's Contabo server for every country, one encrypted backup a day **on the same server** (up to 24 hours of entries lost on a restore, everything if the server is lost), a monthly restore drill. The Azure plan with point-in-time recovery was never built. Open items: an off-server copy, more frequent backups, the server's country and the Saudi transfer basis.
- **Monitoring:** UptimeRobot checks `/health`; the owner set it up, it is not in the code.
- **User guides for the pilot** (`docs/user-guide/`): Admin; Engineer, Superintendent and Supervisor; a one-page guide for workers' phones; and the pilot plan (who, daily and weekly checks, how to report a problem, when the pilot is done).
- **Mobile:** `handover-v2.md` §11 includes the joining and leaving month payslip note (no contract change).
- **Handover:** `PROJECT-STATUS.md` §0 for a developer carrying on alone (state, the open High findings in order, open items, monitoring, deploy and rollback, tests, working rules), and `docs/status/open-audit-findings.md` with every open finding and its suggested fix.

## [1.82.0] - 2026-12-17

### Fixed
- **Failed jobs and backups show on the Admin dashboard; a failing job no longer blocks later day closes** (owner, 16 Dec 2026; pre-pilot audit REL-2, REL-3; PROJECT-STATUS item 15).
  - **Day close works worker by worker:** each worker-day is calculated in its own savepoint. One that fails is rolled back and skipped; the others are closed and the day counts as closed. Before, one bad record failed the whole country's day close and every later day stayed open. One Admin alert per country and day (`DAY_CLOSE_INCOMPLETE`) lists the skipped Tally IDs; the errors are in the worker log.
  - **One alert per failing job:** a repeat failure updates the job's open `JOB_FAILURE` alert (count, last error) instead of adding one a minute. The alert resolves itself when the job succeeds.
  - **A failed job waits 15 minutes** before it is retried, instead of running again every minute. *Run due jobs now* (Settings › System) retries at once.
  - **Backups record themselves:** `infra/backup/backup.sh` writes each run to `scheduled_job_runs` as the job `backup` (the step that failed, or the sizes and the remote copy's result). Settings › System and the deploy summary list it.
  - **Dashboard:** Admin sees a **System needs attention** banner when the job runner has stopped (no pass for 30 minutes), a job failed or hasn't succeeded for 26 hours, the last backup failed, no backup has succeeded for 26 hours, the remote copy failed, no backup is recorded yet (on a server), or a day close left worker-days open. The API computes it on every load (`system_problems` in `GET /dashboard/summary`), so it shows even when the job runner itself has stopped.

## [1.81.2] - 2026-12-16

### Fixed
- **Joiners and leavers are paid their calendar days** (DEC-90, owner answer O11; pre-pilot audit PAY-2). Before, the payroll draft took the workers active when it ran and paid each a whole month: a worker who joined on the 10th got a full month, and one deactivated before the draft got nothing for the days worked.
  - **Who is in the draft:** everyone employed for at least one day of the month in the run's country, from the join date up to the last working day. A worker deactivated before the draft is in it; an inactive worker with no end date is not.
  - **Pay:** the fixed monthly pay (basic and every fixed allowance) and the employer's gratuity, leave salary and provisions are prorated, `amount / days in the month x days employed`. Overtime and deduction rates stay on the full basic; the unpaid leave cap is prorated. Days before the join date or after the last working day are neither paid nor deducted.
  - **The draft** lists each joiner (`JOINED_IN_MONTH`) and leaver (`LEFT_IN_MONTH`) as an information line, the record breakdown shows the proration, and the snapshot keeps the days (`employment`). The totals count `joiners_count` and `leavers_count`.
  - **Inactive with no last working day** (owner, 16 Dec): when they left is unknown, so they are not in the draft, but its issues list them (`INACTIVE_NO_LAST_WORKING_DAY`, "Inactive with no last working day: set it, then re-run"). A deactivated employee's page shows the **Last working day** with a date picker (Admin), and an end date before the join date is refused.
  - **Out of date:** a change to anyone's days employed after the draft (a deactivation, reactivation, or a join or end date edited) refuses approval with 409 `PAYROLL_DRAFT_STALE` (`changed_employment`).
  - Worked examples, September (30 days), 3,100.00 a month: joined 10 Sep: 2,170.00; last working day 12 Sep: 1,240.00; 8 to 21 Sep: 1,446.67.

### Changed
- **Deactivating an employee asks for the last working day** (DEC-90). It is saved as the employment end date and schedules **after** it are cancelled; before, the dialog asked for an "Effective date", the first day not worked, and saved that. The API takes `last_working_day` (default today; 400 before the join date); the old `effective_date` still works and means the day after. The import column `employment_end_date` says the same.
- **One-off after the deploy** (`shift_end_dates_dec90`, approved by the owner): end dates saved by deactivations before this change move back one day, to the last working day, with an audit entry each (`EMPLOYMENT_END_DATE_SHIFTED`) and the counts in `DEACTIVATION_END_DATES_SHIFTED` and the deploy summary. An end date set another way is left alone; approved months stay frozen.
- **Docs:** DEC-90; 03 BR-PY-12; 06 §3 and §4 (joiners and leavers are no longer "handled outside the system"); 07; 08; 10; 19; the import template. A mobile note: a joining or leaving month's payslip has a prorated `salary_portion` (no contract change).

## [1.80.0] - 2026-12-16

### Fixed
- **A phone's access token lasts 15 minutes** (mobile contract rev 1.5.2, approved by the owner on 16 Dec 2026). The contract and the login and refresh replies (`expires_in: 900`) always said 15 minutes, but phone tokens lasted `ACCESS_TOKEN_MINUTES` (60 by default), like web tokens.
  - One constant, `MOBILE_ACCESS_TOKEN_SECONDS`, now sets both the token's expiry and `expires_in`.
  - Phone sign-ins and refreshes of a phone sign-in use it. Web tokens keep `ACCESS_TOKEN_MINUTES`.
  - A revoked phone's window on payslips (MOB-8, still queued) is now at most 15 minutes.

### Changed
- **The mobile contract text, rev 1.5.2** (no endpoint, field or code change; `openapi-mobile.json` unchanged):
  - §11 lists `401 TOKEN_EXPIRED` (refresh), `403 ACCOUNT_INACTIVE` (refresh, payslips) and `403 FORBIDDEN` (an account with no worker profile), with when each is sent;
  - `426 APP_VERSION_UNSUPPORTED` is marked reserved, not sent yet;
  - §7.5 describes the time-rule levels (DEC-71) instead of the old team and outdoor/indoor rules;
  - §4.3 lists the refresh errors;
  - the lockout example names "UAE time".
- **Mobile docs:** a note for the team (`note-2026-12-16-contract-1.5.2.md`); `handover-v2.md` updated to 1.5.2.
- **Docs 08, 13 and 14** state the token lifetimes. Doc 08 said the web token lasts 15 minutes; it lasts `ACCESS_TOKEN_MINUTES`.

## [1.79.0] - 2026-12-16

### Added
- **Deploy summary of the scheduled jobs** (owner, 16 Dec 2026). After a successful deploy, the staging and production workflows ask the gate for `status` every 30 s until the worker's first scheduler pass after the deploy has finished, for up to 10 minutes. They then add "Scheduled jobs after the deploy" to the run's summary: each job's last status (`ok`, `FAILED` or `never run`, with times), and the counts of one-off jobs such as `recalc_paid_days_off_dec89`. Statuses, times and counts only, never names, IDs or error texts. It never fails a deploy.
  - **On the server:** `deploy.sh status` prints the same lines, read in the api container by the new `backend/tools/job_summary.py` (`fw.job_summary`), with the worker container's start time.
  - **In the scheduler:** each pass records its end in `scheduled_job_runs` as `scheduler_pass`. It isn't a job and isn't listed in Settings › System; if the write fails, the scheduler carries on.
  - Runbook 11 §3; doc 13.
- **`docs/mobile/handover-v2.md`:** one self-contained handover for the mobile team, with the current state at contract revision 1.5.1:
  - the API base URL, sign-in and passwords, device binding and revoke, the consent notice, sessions and the sync floor;
  - day plans and time rules, holidays and weekly offs, country move and correction, events, payslips;
  - every error code the app must handle (including `403 DEVICE_NOT_ACTIVE` on refresh);
  - boundaries and the Google Maps key setup;
  - a list of checks with test cases, and open questions.

  `handover-v1.md` and every dated note are marked superseded. The mobile README now lists three files to send: the handover, the contract and the OpenAPI file. No contract or API change.

## [1.78.1] - 2026-12-16
### Changed
- **Public holidays and weekly offs are paid days off** (owner answer O10, 15 Dec; DEC-89; pre-pilot audit PAY-1). Never deducted, worked or not; hours worked on them are OT2, paid once approved like other overtime (DEC-01).
  - **Attendance:** on these days the plan is not required hours: no shortfall and no "Short hours" review. A day scheduled but not worked is REST, not ABSENT, and needs no review. Before, a holiday scheduled for 8 h and not worked was ABSENT with 480 min short, in review.
  - **Day close** skips public holidays as it skips weekly offs. Before, it marked every scheduled worker ABSENT on a holiday (work stays scheduled on holidays, ADR-032).
  - **Payroll** deducts nothing for a holiday or weekly off, including days calculated before this change (before: a holiday not worked was deducted in full once approved, 80.00 on a basic of 2,080). Such old days in review are not listed as `PENDING_ABSENCE`. Their fingerprint now carries the rule, so recalculating one gives it a new version; other days keep theirs.
  - Worked examples in doc 06 and in `tests/test_holidays_paid_days_off.py`.
- **Days calculated before the rule are recalculated once** (owner, 16 Dec). They kept their old calculation, so holidays closed by day close before this change (1–3 Dec 2026 in the UAE) stayed ABSENT and "Short hours" in Approvals and on the attendance screens.
  - A one-off scheduler job, `recalc_paid_days_off_dec89`, runs on the first pass after the deploy (the worker, or the API on Render, restarts with each deploy). It recalculates every holiday and weekly-off day whose calculation still has required hours, except locked days and days in a month whose payroll is approved for the day's country.
  - A day left with nothing to review becomes AUTO; a day still to review (overtime) keeps an earlier approval or rejection when its hours and overtime are unchanged, so no decision is re-opened.
  - Idempotent: a recalculated day has no required hours and isn't picked again, and the job is recorded as done in `scheduled_job_runs`. A failure is tried again after 6 hours, not every minute.
  - The counts (found, recalculated, absent now rest, left review, left in approved months) go to the log, the job's record and one audit entry, `PAID_DAYS_OFF_RECALCULATED` (Settings › Audit Logs).
  - A paid day off with no phone events is no longer flagged "No attendance data" (it kept a recalculated REST day in review).
### Tests
- The day-close tests use a fixed working day (Tue 17 Nov 2026) as "yesterday". With holidays skipped they would fail the day after one (the test data has AE holidays on 1–3 Dec and 1 Jan).

## [1.77.0] - 2026-12-15
### Fixed
- **A day is never paid overtime and deducted for the same hours** (pre-pilot audit PAY-1, the part that is a bug whatever the holiday rules; DEC-88, owner 15 Dec). Before, payroll deducted a day's whole measured shortfall (plan minus worked), including hours that would have been overtime:
  - 3 h worked on a weekly-off cover scheduled for 8 h gave 3 h OT2 **and** 5 h deducted;
  - with a plan longer than the standard day (a 10 h plan on an 8 h standard, or a driver's camp-to-camp plan, DEC-76), 9 h worked gave 1 h OT1 and 1 h deducted, and an absent day deducted 10 h instead of one standard day.
  - Now payroll deducts only the shortfall in regular hours: the plan counts up to the standard day, and a holiday or weekly off worked in part deducts nothing. DEC-75's grace and rounding apply to that. The issues list follows: a short day in review whose shortfall is all overtime hours is not listed as `PENDING_SHORTFALL`, and the absent and short day messages give the minutes that would be deducted.
  - Attendance still shows the measured shortfall. The payroll record's snapshot adds `shortfall_minutes_in_overtime_hours`, and the record's breakdown shows those hours as not deducted.
  - Not in it: a scheduled holiday or weekly off with no work at all is still deducted until the holiday rules (O10, queue 20.5a), the next PR.

## [1.76.1] - 2026-12-15
### Fixed
- **Out-of-date payroll drafts can't be approved** (pre-pilot audit PAY-3). Before, a decision made after the draft was run (overtime approved, an absence decided, a recalculation, manual time, leave approved) was ignored, and approval locked the month on the old figures.
  - Approval now returns 409 `PAYROLL_DRAFT_STALE` when, after the draft was run, any of the month's attendance changed (a new calculation, a review decision, manual times or an edit of the day), leave overlapping the month was approved or changed, a salary row effective by the month's end was added or edited (or removed by an import rollback, whose audit entry now counts the salaries removed), or a country move taking effect in the month or a country correction involved the run's country (owner, 15 Dec). The message gives the number of days with examples (Tally ID and date) and says to re-run; the body also carries the run's month and country.
  - The Payroll page closes the approve dialog and offers *Re-run draft* in one click.
### Added
- Settings › Consent Policies › Publish: a warning that phones stop tracking until each worker accepts the new notice, so publish outside working hours (owner, 15 Dec).
- PROJECT-STATUS: MOB-8 queued as a small PR after fix 7.
### Tests
- **No more tests that fail in the evening** (owner, 15 Dec). Two tests failed in CI at 20:01 UTC: they took "today" from the UTC date while the app, rightly, uses the Dubai date, which is already tomorrow from 20:00 UTC. The app code was correct in both (the document expiry list and alert job both count from the Dubai date; a NO_ACTIVITY alert is rightly not raised before the day's alarm time).
  - The whole suite was run at faked clock times: 06:00, 20:30 and 22:00 UTC on 15 Dec, 22:00 on Thursday 17 Dec (Friday in Dubai) and 22:00 on 31 Dec (1 Jan in Dubai). Two more tests failed only there: the salary default "1st of next month" (UTC vs Dubai date on a month's last evening) and the budget missing-grade test (its tolerance held only when its window was short, so it would fail all of 2027).
  - All four now pin the app clock (new `tests/clock_helpers.py`) and take today from `site_today()`. The rule is in `.agents/rules/time-and-money.md`.

## [1.75.0] - 2026-12-15
### Fixed
- **A revoked phone stays revoked** (pre-pilot audit MOB-2). Before, once a worker's new phone was bound, the old phone's tokens and refresh token worked again, and its uploads were stored under the new phone.
  - Phone access tokens name their device (`device_id`); a token for any phone other than the bound one gets `403 DEVICE_NOT_ACTIVE`. Tokens from before this release (no `device_id`) are accepted only if issued after the bound phone was registered.
  - `POST /mobile/auth/refresh` refuses (`403 DEVICE_NOT_ACTIVE`) a sign-in that started before the bound phone was registered.
  - An Admin device reset or revoke ends the worker's phone sign-ins (`AuthService.revoke_user_sessions`); the audit entry counts them.
- **Consent notice versions** (MOB-3, MOB-4). Before, a second published notice made `GET /mobile/policy/location` fail (500), and phones were never asked to accept a new one.
  - The notice in force is the highest published version, in the requested language or else English.
  - `SETTINGS.location_policy_version` (and the entity's version) is that real version; publishing a notice sends bound phones a `SETTINGS` change (`ConsentPolicyPublished` event).
  - Consent to a version that was never published is refused (`422 VALIDATION_ERROR`); a withdrawal records the current version.
### Changed
- Mobile contract rev 1.5.1 (behaviour only, no endpoint or field change); note `docs/mobile/note-2026-12-15-device-revoke-and-consent.md`.

## [1.74.2] - 2026-12-15
### Fixed
- **Pay and stored reports only for those allowed to see them** (pre-pilot audit PRIV-1 + SEC-1).
  - **Data export (DSAR):** the *Payroll Slips* sheet has pay only when an Admin makes the export, or when a person exports their own record (DEC-47, with the owner's exception of 15 Dec recorded in the register). For an Engineer, Superintendent or Supervisor exporting someone else in their scope, the sheet holds a note instead. Before, they could download their crew's gross and net pay.
  - **Stored month-end reports:** the stored file holds every worker in the country. Only an Admin now downloads it as stored; other roles get the same report rebuilt at download time with their own scope (DEC-57), the same workers as the live report page. Before, any Supervisor could download every worker's attendance, movements and travel in both countries.
### Added
- **Every data export is audited** (`DATA_EXPORTED`: who, which export, its filters or report, rows where known, when): the employee directory, DSAR, hierarchy violations, worksites, boundaries, weekly roster, planner assignments, import error report, salary revision template, report exports (when made and on each download), stored month-end reports and yearly archive downloads. New `AuditService.log_export`.
- PROJECT-STATUS: owner answers O10 and O11 queued as 20.5a and 20.5b; PRIV-5 and PERF-1 queued before 1 Feb 2027 (item 21).
- CI checked: the test steps run without pipes and both deploy steps set `pipefail`; no change needed.
- Mobile: no change.

## [1.73.0] - 2026-12-15
### Fixed
- **Yearly archive purge guard** (pre-pilot audit DOC-1). Before, the archive dialog had "purge" ticked by default, with no confirmation, and could delete data still inside the 13 months kept live, including tracking gaps and event fields that were in no archive.
  - **Default:** the archive deletes nothing. `purge_live_events` now defaults to false in the API, and the box is unticked.
  - **Confirmation:** a purge needs the typed text `PURGE <year>` (400 `PURGE_CONFIRMATION_REQUIRED`).
  - **13 months live (DEC-38):** a year can be purged only from 1 February two years later (409 `PURGE_TOO_RECENT`); the dialog disables the box and says from when.
  - **Only what is archived:** the archive now holds every column of the year's events (except the derived `geom`), site visits and tracking gaps, read with the same filters the purge uses. The purge runs in the same transaction and its row counts must equal the archive's; on any difference (409 `ARCHIVE_PURGE_MISMATCH`) or failure (409 `ARCHIVE_PURGE_FAILED`) nothing is deleted and the new archive file is removed.
  - **Docs:** runbooks 05 §2 and 10 §1 describe the real flow; `docs/08-api-spec.md` updated.
  - Mobile: no change.

## [1.72.0] - 2026-12-14
### Added
- **Pre-pilot audit** `docs/audit/2026-12-pre-pilot-audit.md` (review only, on `main` @ `abe023a`). No code change.
  - **Method:** eleven areas (security, data integrity, payroll, mobile contract, reliability, performance, privacy, frontend, tests and CI, code health, docs), each on its own copy of the demo data. Every High and Critical finding was re-checked by a second reviewer; none was a false positive.
  - **Results:** 1 Critical, 15 High, 73 Medium, 34 Low, with a pilot GO / NO-GO list, the top 10 risks, the endpoint and role table (268 routes) and the payroll rule and test table (43 rules, 12 without a test).
  - **Checks:** the full backend suite (594 passed, 88.4 % line coverage), gitleaks over the full history, `pip-audit` and `pnpm audit --prod`: clean.
  - **Owner questions O10–O16** added to PROJECT-STATUS. The owner chooses the fixes; each is a small PR from main.

## [1.71.0] - 2026-12-11
### Added
- **Correct a country entered by mistake** (owner, 11 Dec 2026, DEC-87). A move is for a real transfer; a worker entered with the wrong country is now corrected instead.
  - The country changes in place, with no dated history, so every day, past and future, reads the corrected country.
  - Allowed only while nothing depends on the current country: no attendance days, no phone events, no record in an approved payroll run, no move done or pending. Otherwise it is refused (409 `COUNTRY_CORRECTION_NOT_ALLOWED`, naming what blocks it).
  - **Employee › Profile › Correct the country…** (Admin): the dialog lists the salary rows with their amounts in the new currency and asks to confirm them (*These amounts are in SAR*), lists the draft payroll runs to re-run, and needs a reason. The button is off, with the reason in its tooltip, when a correction isn't possible.
  - **The import corrects too**, under the same checks, checked again at the commit. The preview marks the row `COUNTRY_CORRECTED`; the commit result lists each correction by Tally ID and name with "Salary now read in SAR, check it" and the drafts to re-run (`country_corrections`).
  - Audited as `CORRECT_EMPLOYEE_COUNTRY`. `GET` and `POST /api/v1/employees/{id}/country-correction`.

### Changed
- The import's `COUNTRY_MOVE_NOT_IMPORTED` warning now says what is on record (e.g. "12 attendance days"), and applies only to workers with something on record.
- The plain-edit refusal (`COUNTRY_MOVE_REQUIRED`) also points to the correction.

### Fixed
- Employee › Profile loads a pending country move with the page. Before, "Moves to … on …" and the Move button's off state appeared only after the edit dialog had been opened.

### Mobile
- No contract change. A correction sends the profile and the window's day plans again, as an applied move does (`docs/mobile/note-2026-12-11-country-correction.md`).

## [1.70.0] - 2026-12-11
### Added
- **Move a worker to another country** (owner, 11 Dec 2026, DEC-86). Employee › Profile now shows the **Country**, and an Admin can use **Move to another country…**.
  - The move starts on the **1st of a month**. The current month is allowed only on the 1st itself, and never a past month, so a payroll month is never split between two countries.
  - The same dialog takes the **salary in the new currency**. It is saved as a salary revision from the move date (`change_source` `COUNTRY_MOVE`).
  - Dated today, the move applies now. A later date waits as a pending change for the daily job; the Profile shows it with *Cancel the move*, which also removes its salary row.
  - Refused when a salary is already dated on or after the move, when an approved payroll month from that date includes the worker, or while another move is pending.
  - `POST /api/v1/employees/{id}/country-move`; migration 0041 (`COUNTRY` in pending changes, an index on the attribute history).

### Changed
- **Past days keep their country** (DEC-86). A move writes a `COUNTRY` row to the attribute history, and every day before the move reads the old country. This covers:
  - recalculating a past day (holidays, time rules), a phone event that arrives late, and day close;
  - payroll: which country's run pays a month, the worker's attendance, leave and scheduled work in the draft, and the attendance lock when a month is approved;
  - attendance times on the web, and the daily attendance, site visits and employee movement reports (country filter and time zone).
- **A plain employee edit no longer changes the country** (422 `COUNTRY_MOVE_REQUIRED`). The import keeps an existing worker's country: the row gets a `COUNTRY_MOVE_NOT_IMPORTED` warning and the rest of it is imported.
- **Payslips** show the run's currency, not the worker's current country's.
- Mobile: no contract change. When a move applies, the phone gets its profile and the window's day plans again (`docs/mobile/note-2026-12-11-country-move.md`).

## [1.69.0] - 2026-12-11
### Changed
- **Day close waits `day_close_delay_minutes` after each country's midnight** (owner, 11 Dec 2026). The setting was stored and documented but nothing read it.
  - With the default of 120, yesterday is closed at 02:00 local time, in Dubai for the UAE and in Riyadh for Saudi Arabia, instead of at midnight. A country can have its own value.
  - Until then the day stays open, so a phone that recorded the evening (a night shift running past midnight, a late return to camp) can upload it first. The day is then calculated from its events instead of being marked ABSENT and sent to review.
  - Pending visits still run at midnight: they don't need day close, and a visit uploaded later closes them.
- **The value is checked:** whole minutes from 0 to 720. Otherwise Settings and the import refuse it with `INVALID_SETTING_VALUE`.
- The setting's description in the import template no longer says it "auto-locks" attendance. Nothing is locked until a payroll month is approved.

## [1.68.0] - 2026-12-11
### Fixed
- **Backups owner-only.** Run through `docker compose exec` (a backup by hand, or the deploy script's backup first), `backup.sh` didn't get the entrypoint's umask. On the client's server the copies came out 666 in 777 folders, which any user there could delete or replace; they were encrypted, so none could read them.
  - It now sets `umask 077` itself: folders 700, files 600.
  - The smoke test fails when anything in the backups folder is writable by every user.
  - The server's existing copies were fixed by hand (runbook 11 §5.3).

### Changed
- **The client's server is changed only by the deploy pipeline** (AGENTS.md rule 8, CLAUDE.md, `.agents/rules/safety.md`). The one-time SSH exception for its first setup ended on 11 Dec 2026.
- **Runbook 11 §6.1:** the deploy gate without sudo, as a copy outside the checkout that deploys never update; and `ssh-keyscan` from Git Bash on Windows.
- **`test-smoke.sh`:** one full smoke test run with a stand-in docker (containers, worker, backups), including the new permissions check.

## [1.67.0] - 2026-12-11
### Fixed (the client's server, first setup)
- **Backups never succeeded once the database passed 64 KB.** `backup.sh` checked each copy by piping it into `pg_restore --list`, which reads only the table of contents and stops. gpg then wrote into a closed pipe, and with `pipefail` the check failed: "database copy unreadable". It now reads the whole copy back (`pg_restore --file=/dev/null`), which also proves every table's data decrypts and decompresses. A truncated copy or a wrong passphrase still fails. Local tests had used small databases. On the server, the nightly backup and the deploy script's "backup first" step both failed.
- **Storage owned by another user went unnoticed.** On the server the storage volume still belonged to root from the older setup, while the API and worker run as uid 10001. Every upload and export failed while both containers reported healthy.
  - The `api` and `worker` health checks (`python -m fw.healthcheck api|worker`) now also check that the uploads and archives folders are writable, so `compose ps`, the smoke test and the deploy script show it.
  - The production compose file's worker gets a health check too.
  - Runbook 11 §2.8 has the fix, a `chown` to the containers' uid and gid.

### Added
- **`SMOKE_HOST_NGINX_PENDING=1`** (in `.env`, or the environment): until the host nginx site is applied (runbook 11 §2.7, which needs sudo), the smoke test shows its 7 checks as WARN instead of FAIL. These are the security headers, the CSP for Google Maps and 12 MB uploads. Without it, every deploy to the client's server ends "FAILED: the smoke test".
  - Every other check still fails the run.
  - Once the nginx checks pass, the summary reminds you to remove the setting.
  - `infra/deploy/test-smoke.sh` tests it against a stand-in site; `check.sh` runs it.

## [1.66.0] - 2026-12-11
### Fixed (client feedback, 11 Dec 2026)
- **Times in the employee's own local time everywhere.** The database keeps instants. The screens and three exports printed the UTC hour (a Dubai 07:04 entry showed 03:04, next to a planned 07:00); the Live Map trail and the drawer's comment and version times used the viewing computer's zone.
  - **Attendance:** the list, the day's detail, timeline, comments, versions and the manual times dialog now use the employee's country zone. The attendance API sends `employee_country` and `time_zone` with each record, and `time_zone` with the timeline.
  - **Zone labels where countries mix:** the list names the zone under each date ("Riyadh time"), the drawer names it once, and the Live Map trail replay shows "07:04:09 Riyadh".
  - **Exports:** the daily attendance, site visits and employee movement reports print each row in its employee's local time, with a new Time Zone column.
- **Employee movement report:** a tracking gap shows its own start, end and minutes, instead of the time its row was saved. The report, and the site visits report, now honour the country filter.
- **Payroll and provisions reports:** with a month chosen, they use the chosen country's run (before, any country's run for that month).
- **Reports page: Export works.** The xlsx, csv and pdf buttons sent the filters in the query string with no request body, so the server refused every export (422) since the page was built (16 Nov). They now send `{ format, params }` as the route expects.

### Changed
- **Reports: "All countries" is the default**, each row in its employee's own time. The money reports (payroll, provisions, job costing) keep one country, for their currency; with none chosen, the server uses the default country.
- **DEC-85 (owner, pending client confirmation with C5):** a short day's shortfall beyond the grace is deducted only once that day's review is approved, like absent days and overtime.
  - Until it is approved, the payroll draft lists the day under pending review (`PENDING_SHORTFALL`, `pending_shortfall_count`) and keeps the minutes in the record (`snapshot.shortfall_minutes_pending`, shown in the breakdown).
  - A rejected day is not deducted.
  - **Open drafts:** re-run them after the deploy; their deductions can go down.

## [1.65.0] - 2026-12-11
### Changed (client feedback, 10 Dec 2026)
- **Top bar:** the "Deployment: AE (UAE North)" label is gone. It read like a cloud region, and one server serves both countries (DEC-74).
- **System page:** shows the countries with their time zones ("UAE (Asia/Dubai), Saudi Arabia (Asia/Riyadh)") and the server's default country with its currency, read from the server. It replaces the hard-coded "UAE (Asia/Dubai • UTC+4)" and "UAE North (AED Currency)".
- **Payroll, workers with no scheduled work:** the rule is unchanged (the monthly salary, less the planned hours missed and approved unpaid leave, plus approved overtime) and is now visible:
  - "No scheduled work: monthly salary" under Gross Pay, with the full explanation on hover and in the record's breakdown;
  - the `NO_SCHEDULED_WORK` draft issue and the issues panel state the rule.

## [1.64.0] - 2026-12-10
### Changed (ADR-035)
- **Vite 5.4.21 → 6.4.6, with `@vitejs/plugin-react` 4.7.0 → 5.2.0**, both pinned exactly.
  - **Advisories:** `pnpm audit` goes from 9 (1 high, all in the development server) to none. esbuild goes from 0.21.5 to 0.25.12.
  - **Why now:** Vite 5 had no release since 20 Oct 2025, past the 12-month rule.
  - **Why Vite 6, not 8:** Vite 8, the current major, changes the bundler, so it waits.
- **No configuration change.** The build has the same 70 chunks; the main bundle grows by 1 KB gzipped. The dev server and its `/api` proxy work as before.
- **`.node-version` (22) at the repository root**, so Render's static-site build uses Node 22 like CI and the web Dockerfile. The new React plugin needs Node 20.19+ or 22.12+.

## [1.63.0] - 2026-12-10
### Added (the client's server, owner, 10 Dec 2026, DEC-84, ADR-034)
- **`docker-compose.vps.yml`, for the server as it is.** `https://fieldtracker.italianplanters.com`: the host's own nginx (Certbot) in front of rootless Docker as `fielddev`.
  - **Same names as today:** project `field-worker-tracker`; services `db`, `api`, `worker` and `web`; ports `127.0.0.1:18100` (web) and `127.0.0.1:18101` (API).
  - **Existing volumes reused:** `fieldtracker_dev_db` and `fieldtracker_dev_storage` are declared `external`, so Compose never creates or deletes them.
  - **New `migrator`:** `alembic upgrade head`, then `tools/grant_app_roles.py`. `api` and `worker` start only after it succeeds.
  - **Timed jobs** run in `worker` only (`RUN_SCHEDULER_IN_API=false`).
  - **New `backup` service:** daily encrypted dumps to `/opt/landscape-sme/modules/field-tracker/backups`, files owned by `fielddev`. The off-server copy is optional.
  - **Health checks** on every service. No CPU or memory limits: rootless Docker can't apply them without cgroup delegation.
  - **`.env.vps.example`** lists every variable.
- **`infra/host-nginx/fieldtracker.conf`:** the suggested site file for the host's nginx, applied by someone with sudo. It changes nothing for the other sites. It adds:
  - 12 MB uploads (today a workbook over 1 MB gets `413`);
  - the live stream unbuffered, with a 1 h read timeout;
  - the security headers, one copy each, with the edge proxy's CSP (Google Maps allowed);
  - `noindex`, and no nginx version in the `Server` header.

  It keeps the Certbot lines and is tested with `nginx -t` before any reload.
- **`tools/grant_app_roles.py`:** gives `fw_app` (and `fw_readonly`, when it exists) their rights on every table and sequence, and the default privileges for new ones. The server's roles weren't made by `infra/db/init-roles.sh`, so a new migration's tables could otherwise be invisible to the API. Granting again is harmless.
- **`infra/db/init-roles.sh`** also creates `fw_readonly` when `FWT_DB_READONLY_PASSWORD` is set.
- **The worker writes a heartbeat** (`/tmp/fw-worker-heartbeat`, every 30 s). Its container's health check fails when the heartbeat is more than 5 minutes old.
- **Smoke test, `--http-only <URL>`:** the HTTPS checks from any PC.
  - Each security header must appear exactly once, and the CSP must allow Google Maps.
  - An 11 MB upload must reach the API: `401` without a token, or the API's own `413 FILE_TOO_LARGE` (v1.62.0); a proxy's `413` fails.
  - It warns when the `Server` header shows a version.
  - It uses the rootless Docker socket by itself.
- **The phone app's base URL:** `https://fieldtracker.italianplanters.com/api` (`docs/mobile/note-2026-12-10-api-base-url.md`). No contract change.
### Changed
- **Runbook 11 is rewritten for this server.** Every Docker command uses the `sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock` form. It covers:
  - the one-time switch from the teammate's `docker-compose.dev.yml`: read-only checks, a backup, their edits saved on a branch, `main`, migrations from `0034`, the host nginx and a way back;
  - updates, rollback, backups and restore;
  - automatic deploys, rootless notes, and what was tested.

  DEC-82's two-stack layout behind the Caddy edge proxy is kept as **runbook 12** (not in use). Its files now point there.
- **Deploys** (DEC-82 adapted):
  - **Staging is this server.** The gate runs `deploy.sh` as `fielddev`: directly when the key is on `fielddev`, otherwise through one sudo rule.
  - **A backup first** on staging too, with `FWT_PREDEPLOY_BACKUP=1`, named after the version and commit.
  - **Deploy production is off** until the repository variable `FWT_PRODUCTION_DEPLOYS` is `on`: it stops before tagging anything.
- **`web/nginx.conf`:** gzip for text responses, and `/api` without a trailing slash goes to the API too.
- **`web/pnpm-workspace.yaml`** also lists `onlyBuiltDependencies: [esbuild]`, from the teammate's edits.
- **The CI job "Deploy files"** (`infra/deploy/check.sh`) now also checks:
  - `docker-compose.vps.yml` with `.env.vps.example`: names, ports, external volumes, migrator order, health checks, no limits;
  - the host site with `nginx -t` (stand-in Certbot files), its limits, headers only at server level, and the edge proxy's CSP;
  - the web container's `nginx -t`.

  There are 24 gate checks and 27 deploy-script checks.
### Fixed
- **`deploy.sh` looked for migrations in `backend/alembic/versions`.** They live in `backend/migrations/versions`, so "adds N migrations" and the refusal to go back past a migration never triggered.

## [1.62.0] - 2026-12-10
### Fixed (the 1 Dec audit's leftovers: H4, M5, M6, M7)
- **H4, phones offline past the purge get a full resync.** The daily retention purge now raises `sync_cursor_floor` to the last sync change it deleted, in the same transaction. A phone whose cursor is below it gets `resync_required: true`, as contract §7 always said; before, the floor never moved and such a phone silently missed the deleted changes. The floor is kept by the server: Settings doesn't list it, and `PUT /settings/sync_cursor_floor` is `422 SETTING_INTERNAL`. It never goes down.
- **M5, upload limits** (`fw/core/uploads.py`) on the master import, the leave and assignment imports and the salary-revision preview:
  - the body is refused past `UPLOAD_MAX_MB` (10) with `413 FILE_TOO_LARGE`, by `Content-Length` and while reading;
  - the file must be a workbook by its content (`422 FILE_NOT_A_WORKBOOK`; CSV allowed for the salary preview), without macros (`FILE_HAS_MACROS`) or links to other workbooks (`FILE_HAS_EXTERNAL_LINKS`);
  - at most 50 sheets (`FILE_TOO_MANY_SHEETS`), 100,000 rows a sheet (`FILE_TOO_MANY_ROWS`), and an unpacked size of 100 MB (`413`, against zip bombs).
  - The leave import and the salary-revision reader use openpyxl's read-only mode. The largest real client file (6.5 MB, 714 rows) passes.
- **M6, the Live Map trail** selects the local day's events in SQL (the UTC bounds of the worker's own country's day) instead of loading every event and filtering in Python.
### Added (M7)
- **Sign-in limits and reused refresh tokens** (DEC-83, proposed; migration 0040): each login starts a session *family*. It ends after `SESSION_MAX_DAYS_WEB` (30) days on the web and `SESSION_MAX_DAYS_MOBILE` (90) on a phone, however often it is refreshed. A rotated refresh token used again more than 60 s after its rotation revokes the whole family and writes `SESSION_TOKEN_REUSED` to the audit log; within 60 s it is only refused. All refusals stay `401 TOKEN_EXPIRED`. Existing sessions become families of their own; their limit counts from the migration.
- **`audit_logs` is append-only in the database**: a trigger refuses UPDATE, DELETE and TRUNCATE (also for the table owner). Clear Database and the clean-up tool use the administrative bypass `fwt.bypass_immutability`, like `mobile_event_logs`.
- **Statement timeout**: every app connection stops a statement after `DB_STATEMENT_TIMEOUT_SECONDS` (30; 0 turns it off). Set when the connection opens, so it works through a pooler (Neon). The yearly archive and the retention purge lift it to 15 minutes for their own transaction.
- **Security headers on every API response** (`fw/core/security_headers.py`): `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, a strict CSP (`default-src 'none'`; none on `/docs` and `/redoc`) and HSTS over HTTPS. Render has no proxy in front of the API, so this covers it.
- **Render static site headers** in `render.yaml` (`headers:` on `/*`): the same six headers and CSP as the VPS edge proxy. The existing site is set by hand: runbook 09 §2 step 4.
- **CI job "Security scans"**: `pip-audit` (pinned 2.10.1) on the locked Python runtime set and `pnpm audit --prod` must be clean; advisories in web development tools are a warning; `gitleaks` (v8.30.1, image pinned by digest) scans the whole git history. The eight harmless findings (made-up test passwords, a truncated example token) are listed by fingerprint in `.gitleaksignore`, so a new finding still fails.
### Changed
- **Edge proxy** (`infra/edge/Caddyfile`, `sites/fwt-app.conf`): the security headers and the CSP are deferred, so they replace the API's own copies instead of adding a second one. Copy both files on the server and reload Caddy (runbook 11 §5).
- Docs: 08 (upload codes, security headers, refresh behaviour, `SETTING_INTERNAL`), 13, 14 (the "not implemented yet (audit)" notes replaced with what is done), runbooks 09 and 11, `.env.example`.
### Mobile
- Note [`note-2026-12-10-sessions-and-sync-floor.md`](docs/mobile/note-2026-12-10-sessions-and-sync-floor.md): no contract change (revision stays 1.5.0). A phone sign-in ends after 90 days (`401 TOKEN_EXPIRED`, sign in again); a reused refresh token now revokes the sign-in and `resync_required` can now happen, both as the contract already said.

## [1.61.0] - 2026-12-10
### Added (deploy pipeline, owner, 10 Dec 2026, DEC-82)
- **Staging and production on the VPS, from one repository.** `docker-compose.prod.yml` now serves both stacks. Production stays `fwt`; staging is `fwt-staging` (`.env.staging.example`, `staging.<domain>`, `APP_ENV=staging`, its own database with demo data only, smaller memory limits). Every name comes from `COMPOSE_PROJECT_NAME`: images, the internal network and the edge alias. Production's rendered configuration is unchanged except one new backup setting.
- **Edge proxy:** a staging site (`sites/fwt-staging.caddy`, `FWT_STAGING_DOMAIN`, `X-Robots-Tag: noindex`). Both sites share `sites/fwt-app.conf` (CSP, compression, proxy). Production's adapted Caddy route is identical to before. **On the server:** add `FWT_STAGING_DOMAIN` to `/srv/edge/.env`, copy the three site files and the edge `docker-compose.yml`, then `docker compose up -d` in `/srv/edge` (runbook 11 §17.2).
- **Deploys by GitHub Actions.**
  - **Deploy staging** runs on every merge to main once CI has passed.
  - **Deploy production** runs by hand with a version. It tags `vX.Y.Z` on the commit staging runs, when that commit's `version.json` matches.
  - Both connect over SSH with a dedicated key that the server limits to `infra/deploy/fwt-deploy-gate`. The gate accepts only `deploy staging <commit>`, `deploy production vX.Y.Z` and `status`.
  - On the server, `infra/deploy/deploy.sh` does the deploy:
    - one deploy at a time, checking the target is on main;
    - for production, a backup first;
    - build, health checks, the smoke test, and a record in `.deploy/`.
  - It never rolls back by itself and refuses to go back past a database migration. The way back is documented (runbook 11 §17.7).
- **Pre-deploy backups:** `backup.sh predeploy <release>` writes to `/var/backups/fwt/predeploy/` (5 kept, `BACKUP_KEEP_PREDEPLOY`) without touching the daily copies; `restore.sh` finds them by name.
- **Smoke test:** expects the stack's own `APP_ENV` (staging or production) and checks staging's `noindex` header.
- **Demo data on a staging database:** `tools/seed_demo_activity.py --remote-staging <host>` runs on the VPS staging stack or on Render's Neon database, only with `APP_ENV=staging`; production stays refused.
- **CI job "Deploy files"** (`infra/deploy/check.sh`) checks:
  - script syntax;
  - the SSH gate (24 requests);
  - the deploy script against a stand-in GitHub and a fake docker (22 checks);
  - both stacks' Compose configuration;
  - the edge proxy configuration, with Caddy.
### Changed
- **Render + Neon is the staging / demo site, demo data only** (runbook 09; `APP_ENV=staging`, so Clear Database stays on there). Runbook 09 §9: how to refresh the demo data on Neon, and never import real client data there.
- Runbook 11 §17: the two stacks, the server set-up (folders, the deploy key and the gate), the GitHub secrets, demo data on staging, releases, rollback.

## [1.60.0] - 2026-12-10
### Fixed (audit 2026-12-09: H2, the Mediums, the Lows; owner answers O7 and O8, 9 Dec 2026)
- **No-activity alerts follow doc 05 §10** (H2). An alert is raised only after the day's alarm time (from the worker's day plan) plus `no_activity_alert_after_minutes`, and only events of that site day count: before, any event ever received kept a worker quiet, and the alert could fire before the alarm. One alert per worker and day; the day's first event resolves it (event listener, or the next run). Workers on leave, or on a holiday without work, get none. Each country is checked on its own site day and with its own setting.
- **Unpaid leave counts working days only, and never deducts more than the basic** (M2, O7, DEC-80, **pending client confirmation**, C7). A leave day that is the employee's weekly off (their own, else the country's) or a public holiday of their country is not deducted; leave hours are capped at the OT divisor (208). The snapshot shows the counted hours and whether the cap applied.
- **Clear Database is off in production** (M3, O8, DEC-81). The API refuses it (403 `RESET_DISABLED`) and Settings hides the tab when `APP_ENV=production`; the new `GET /settings/reset-database` says whether it is allowed. Local and staging keep it.
- **The phone honours the default password's expiry setting** (M1). Phone login used a fixed 7 days; it now reads `default_password_max_days`, as the web does.
- **Re-importing the same data changes nothing** (M4). Numbers compare as numbers (`8.000` = `8`), dates as dates, settings by value, and boundaries as shapes (the same polygon from another corner is unchanged). An unchanged boundary is no longer rewritten, so phones aren't sent it again. Commit locks the batch, so two commits of the same preview can't run together.
- **Scope on three reads** (L1): a Base Planner template, a job item's validation and the cover-availability list now follow the caller's scope (DEC-57): 404 `JOB_ITEM_NOT_FOUND` outside it.
- **Each worker's own country's day** (L2). The Live Map's "today", a worker's trail and its day list, and the device-mismatch alert use the worker's country's site day, not the default country's. Live Map items carry the worker's `time_zone`, and exact times show in it.
- **Web dates are local dates** (L3). About 50 places took "today" from the UTC clock (yesterday before 04:00 in Dubai); they use the date helpers now, and a new ui rule (`no-utc-date-string`) stops new ones.
- **Wording and test-only code** (L4). The retired default-password setting and the expired-default lockout say what to do; `get_or_create_system_admin` moved from the identity service to the tests (ADR-023 amended).
- **Country lists** (L5): the Payroll budget filter and the report country lists no longer add Qatar and Oman by hand; they list the countries in the central list.

## [1.59.0] - 2026-12-10
### Fixed (audit 2026-12-09 H1; owner, 9 Dec 2026, DEC-79)
- **A payroll run is always one calendar month of one country.** The Generate Draft dialog asked for a start and an end date and prefilled them from UTC, so east of UTC it offered 31 Oct to 29 Nov, and the server accepted any period, including two drafts that shared days. Now the dialog asks only for the month (a month and a year field, opening on the previous month) and the country, from the country list (the extra Qatar option is gone). The server refuses any other period (`422 PAYROLL_PERIOD_NOT_MONTH`), a month that is approved (`409 PAYROLL_ALREADY_APPROVED`) and a period that shares days with another run of the country (`409 PAYROLL_PERIOD_OVERLAP`), also before a background draft job starts. Generating a month that has a draft re-runs it, as before.
- **Approval checks the period.** A cancelled run, a run that isn't one calendar month (a draft saved before this change: cancel it and generate the month) or a run overlapping an approved one can't be approved, so no day is paid twice.
### Added
- **Cancel Draft** (Admin, `POST /payroll/runs/{id}/cancel`, optional reason, audited `PAYROLL_CANCELLED`). The draft keeps its records with status CANCELLED, struck through in the run list; reports, the dashboard reminder and the one-run-per-month check ignore it, so the month can be generated again (the run number continues). An approved run can't be cancelled.
- The dialog says what the month already has: a draft (generating re-runs it), an approved run, or another run covering part of the month (Generate is disabled). `MonthPicker` joins the `web/src/ui` kit and the `/dev/ui` gallery.

## [1.58.0] - 2026-12-09
### Added
- **Full audit** `docs/reviews/audit-2026-12-09.md` (findings only, on `main` @ `4276029`). No code change.
  - **2 High:**
    - a payroll run can cover the wrong period: the Generate dialog prefills 31 Oct – 29 Nov east of UTC, and the server accepts any period, overlapping ones included;
    - the no-activity alert never fires for anyone who has ever sent an event.
  - **4 Medium:**
    - phone sign-in ignores `default_password_max_days`;
    - unpaid leave counts calendar days (owner question);
    - Reset database works in production (owner question);
    - the master import marks unchanged rows as updated and re-sends boundaries.
  - **5 Low.**
  - **Also:** the status of the 1 Dec leftovers, three owner questions and the proposed fix order.
  - **Checks:** `pnpm audit` and `pip-audit` are clean.

## [1.57.1] - 2026-12-09
### Changed (demo data, owner, 9 Dec 2026)
- **Demo workbook: mock salaries for engineers 2901 and 2902** (grade G16A, *G16 - Engineer Level*, from revision R2-2026: basic 4,000, special allowance 4,000, 8 h). Every mock person now has a salary structure, so the demo payroll draft has no *missing salary structure* issue and the engineers' cost is allocated by responsibility (DEC-77). Runbook 07 says so, and how to pick the rows up on a database imported earlier: import only the Employee_Salary sheet (2 new rows, 30 unchanged), then re-run the drafts. A full re-import would mark every worksite, job item and accommodation as updated and re-send the boundaries to the phones. The import template is unchanged (no column or setting changed).

## [1.56.0] - 2026-12-08
### Changed (owner, 8 Dec 2026)
- **A driver's scheduled hours are their camp-to-camp plan** (DEC-76). Payroll's Sched for a driver is the planned camp-to-camp day minus the break on each day with assigned work, resolved as attendance resolves the day's plan, not the hours of the site jobs they drive to (for example 312 h instead of 208 h in October). The Payroll screen now shows Sched in the Std / Sched / Worked column, marked *camp to camp* for drivers; the record's snapshot says `scheduled_hours_basis`.
- **Leave pay is a setting per leave type** (DEC-78, pending client confirmation, C6). The new company setting `paid_leave_types` lists the paid types; the defaults keep today's behaviour (annual and sick paid; emergency, unpaid and other leave deducted as missed hours). Admin changes it in the new Settings › Leave Types tab (Admin only), effective from a date and per country if needed. Unknown leave types are refused (`422 INVALID_SETTING_VALUE`), in the API and in the settings import. Migration 0039 seeds it.

## [1.55.0] - 2026-12-08
### Added (supervision cost, owner, 7 Dec 2026, DEC-77)
- **Supervision cost goes to worksites.** A supervisor, superintendent or engineer with no hours of their own was "cost not allocated". Now a supervisor's cost goes to their assigned worksites, weighted by their crew's approved attended minutes (equal split if none), and a superintendent's or engineer's to the worksites of the supervisors reporting to them. Anyone with no worksites goes to the overhead pool, by each site's share of the run's worker cost, and is listed as `COST_BY_POOL` in the run issues. Job cost allocations now carry `kind` (DIRECT or SUPERVISION) and `staff_type` (migration 0038).
- **Counted once in budget vs actual.** Real supervision cost replaces actual = planned on the worksite's budget-only lines of the same staff type in that month; with no matching line it shows as *Supervision, unbudgeted* (still in the actual). Budget-only lines with no real cost keep actual = planned. New fields: `supervision_cost` and `unbudgeted_supervision_cost` (worksite and month), item `actual_source` (PLANNED, SUPERVISION, MIXED).
- **Job Costing report:** two columns, *of which Supervision* and *Supervision, unbudgeted*. The Payroll budget tab and the worksite planned-vs-actual view show the same split.

## [1.54.0] - 2026-12-07
### Changed (October demo draft review, owner, 7 Dec 2026)
- **A driver's plan is camp to camp** (DEC-76). On a day with assigned work, a driver's plan is the planned camp-to-camp day minus the break (the Drivers rule), not the hours of the site job they drive to. Before, an 8 h site job was compared with a ~11 h camp-to-camp day, so a driver was never short (and P11 2024 showed 0 missed with 279 h worked against 312 h).
- **Shortfall deduction settings** (DEC-75, pending client confirmation). Per day, payroll no longer deducts a shortfall within the grace (`shortfall_grace_applies`, default true), and deducts only whole blocks of `shortfall_rounding_minutes` (default 15), rounded down. Before, workers a few minutes short each day inside the grace lost about 2.8 h a month. Migration 0037 seeds both settings; the payroll record's snapshot keeps the measured and deducted minutes and the settings used. Attendance still shows the measured shortfall.
- **Demo generator:** the driver (P11) now follows the Drivers rule (camp about 05:32 to 18:26), inside the grace every day.

## [1.53.3] - 2026-12-07
### Changed (Payroll screen, owner, 7 Dec 2026)
- **Not tracked.** A supervisor, superintendent, engineer or other non-worker with no scheduled work and no attendance in the month shows **Not tracked** in Std / Worked, not "Worked 0.0h". No shortfall is ever counted for them; approved unpaid leave is still deducted. DEC-49 is unchanged: someone who does get a plan is measured like a worker.
- **Missing salary structure.** The draft no longer gives these records a cost made of provisions only (for example AED 884.10). Gross, net and staff cost show "—" with a *Missing salary structure* flag. The record's costs are zero, it gets no job cost allocation, and it is left out of the run's totals until a salary exists and the draft is recalculated. The issues panel and the Employer Cost card say how many are left out.
- **New draft issue `NO_SCHEDULED_WORK`:** "N workers had no scheduled work this month", with their Tally IDs, so a month with no plan is noticed before approval.
- Records carry `not_tracked` and `missing_salary_structure`; the issues reply has `no_scheduled_work_count`; the run totals have `not_tracked_count` and `missing_salary_structure_count`. Drafts made before this read `not_tracked` from the record (non-worker, no scheduled hours, no attendance).
- The role filter on the records table now has Superintendents.

## [1.52.0] - 2026-12-07
### Changed (owner's review, 7 Dec 2026; DEC-74)
- **The company default password is back** and replaces the per-account temporary passwords (DEC-72).
  - The Admin sets it in **Settings › Passwords**. Only its hash is stored (new table `company_default_password`, migration 0036), and no API, log or audit entry shows it.
  - New employees, imported accounts and Admin resets sign in with it, on the web and the phone. They must change it at the first sign-in, can't keep it, and it expires after `default_password_max_days`.
  - Setting a new default moves everyone still on it to the new one. No more printed slips: the first-password downloads (`POST /imports/{id}/first-passwords`, `POST /employees/first-passwords`) are removed.
  - Reset password and Add employee return no password; `GET/PUT /settings/default-password` are new.
  - Mobile contract rev 1.5.0 (behaviour only; the app needs no change).
- **One server for every country** (replaces DEC-54's separate Saudi server).
  - Day close and pending-visit detection now run for every country, each after its own midnight. Before this, Saudi workers never got their day closed (audit L3).
  - Accommodation boundaries are checked against every country's area, so a Saudi camp no longer gets an "outside UAE" warning.
  - The lockout message names its time zone.
- **New worksite wizard:** the *Contract renewal no.* and *Manual labour budget* fields are gone. The budget is always calculated. The stored fields and import columns stay.
- **New / Edit accommodation:** code, name and address only; the location comes from the boundary drawn next. The code is pre-filled with the next free one (`GET /accommodations/next-code`). This also fixes Search in that form submitting the page.
- **Live Map:** a place search box, like the boundary editor's.
- **My Location** (boundary editor): moves the map only to a precise position inside a covered country. A computer's internet-based guess (for example London) gets a warning instead.
- **Demo generator:** P6's pending visits now cover every status (open, escalated, explained, rescheduled to a coming day, closed), through the real services.
- Country hints on Add employee and the wizard now say what the country decides, time rules included.
### Fixed
- **Pending visits: Reschedule** failed with a server error when the worker already had work on the new day (every follow-up was saved as the day's first visit). It now goes after that day's visits. Found by the new demo data.
- **Add employee** started with *Landscape Gardener*, which isn't in the managed list, so saving failed. The trade now starts empty and offers only the managed list, for every role.

## [1.51.0] - 2026-12-07
### Added (owner, 7 Dec 2026; DEC-73)
- **New accommodation** on the Accommodations tab, for Admin and Engineer. The form takes the code, name and address, and a location you click on the map (with place search) or type. A point outside every country's area gets a warning, and the form says when latitude and longitude look swapped. **Create and draw boundary** opens the boundary editor next. **Edit** uses the same form and can now change the location. Deactivating stays Admin only (DEC-61).
  - `POST /accommodations` checks the input. Code and name are trimmed and required. The code is unique ignoring case (`409 DUPLICATE_CODE`; this was a `500` before). Latitude and longitude must be in range and come both or neither (`422`).
- **One central country list**, `backend/src/fw/rules/countries.py`: code, name, time zone, currency, default weekly off and map area. Everything reads it:
  - on the server: the clock, payroll currency, the boundary checks, the seeded settings, the planner's holiday lists and the payroll auto-run loop;
  - `DEPLOYMENT_COUNTRY`, which is now refused at start-up if it isn't in the list;
  - the import template's `country` columns;
  - the database check constraints;
  - on the web: every country picker, label, currency and map area, through `web/src/features/countries/countries.generated.ts` (written by `tools/export_countries.py`). A test fails when that file is stale.
  - Adding a country is one entry plus a migration for the constraints (doc 16 §5).
- **Unknown country codes are refused** with `422` naming the allowed codes. This covers employees, worksites, time rules, public holidays, settings, salary revisions, payroll runs, and the budget and job-item checks. Before this, any text was accepted, and the database refused only some of it, as a `500`.
- **Country differs: a warning, never a block.**
  - **Both planners:** workers from another country are now offered, after the site's own country (before this, they weren't listed at all). They're marked *Country differs*, and adding one shows a warning toast.
  - The **reassignment preview** and the **planner assignments import** warn the same way.
  - The **worksite wizard** marks a supervisor from another country, and repeats it on the review step.
  - The **master import** gives a `Worksite_Supervisors` row a `COUNTRY_MISMATCH` warning.
  - Recommendations gain `country` and `country_mismatch`.
### Removed
- The unused `CountryRulePack` classes (`backend/src/fw/rules/country/`) and their test. No engine ever used them.
### Fixed
- Changing an accommodation's location returned a `500`: the audit entry couldn't store decimal coordinates.
- Docs 03 and 13 said attendance follows the worksite's country. It follows the employee's country, and they now say so.

## [1.50.0] - 2026-12-02
### Changed (owner, 2 Dec: per-account one-time temporary passwords, DEC-72)
- **No company default password.** Every account gets its own random temporary password (12 characters in 3 groups, no look-alike characters). It is never stored in plain text, logged or audited. It must be changed at first sign-in, on the web and on the phone, and it expires after `default_password_max_days` (7): the existing lock rule.
  - **Reset password** (`POST /employees/{id}/reset-password`, `POST /users/{id}/reset-password`) returns the new temporary password **once** (`Cache-Control: no-store`), signs out every session and clears any lock. The web shows it in a dialog with **Copy**. The Admin account is refused here: it is reset on the server (`tools/admin_account.py`).
  - **Add employee** (`POST /employees`) returns the account's temporary password once; the web shows the same dialog.
  - **Imports** make an account for **every** new employee, workers included, **awaiting its first password**. Nobody can sign in to it yet. The commit response counts these accounts (`accounts_awaiting_first_password`). **Download first passwords** (`POST /imports/{id}/first-passwords`) works **once**. It returns a ZIP with a printable PDF (one page group per supervisor, one slip per person, cut lines) and the same list as CSV. The passwords are generated by that request; a second request gets `409 NO_ACCOUNTS_AWAITING`.
  - **Crew first passwords** (`POST /employees/first-passwords {manager_id}`, button on a supervisor's or manager's profile): the same ZIP, for direct reports without a password yet. Also once.
  - **Phones no longer create accounts** at first sign-in. A Tally ID without an account gets `401 INVALID_CREDENTIALS`. Mobile contract rev 1.4.0 changes behaviour only; the app needs no change (`docs/mobile/note-2026-12-02-contract-1.4.0-temporary-passwords.md`).
- **The `default_password` and `mobile_default_password` settings are removed.**
  - Migration `0035_temporary_passwords` deletes every version (the audit records counts only) and adds `users.awaiting_first_password`.
  - `PUT /settings/<key>` returns `422 SETTING_RETIRED`, and the settings list never shows the keys. An import row for them is skipped with a `SETTING_RETIRED` warning, and its value is never stored.
  - Accounts still on the old default keep it until they change it or it expires. No password is touched.
- A new password that is too short or equals the temporary one now gets `400 PASSWORD_TOO_SHORT` / `400 CANNOT_REUSE_DEFAULT_PASSWORD`, on the web and the phone. Before this, it returned a `500`.
- The web change-password no longer accepts *any* current password from an account whose password was the old default.
- **Settings > Reset database:** `ADMIN001` keeps the password of the Admin who reset, instead of the known `ChangeMe123!`. `tools/reset_database.py`, which is local only, keeps the development password.
- **Demo generator:** demo workers without a password of their own get `Demo-Worker-2026` (or `FW_DEMO_WORKER_PASSWORD`), set through the same service Admin uses (runbook 07).
- **Docs:** 02, 03, 07, 08, 10, 11, 14 and 16; doc 19 §4 is the Admin guide to passwords. Also runbooks 07 and 11, sync contract 1.4.0, the mobile integration guide and DEC-72 (supersedes DEC-53's shared password).

## [1.49.1] - 2026-12-02
### Changed
- Merged `main` after the correctness PR (#67, v1.48.x) was merged; API types regenerated (dashboard reminders and `/health` version together).

## [1.49.0] - 2026-12-02
### Added (VPS deployment batch, owner 2 Dec)
- **Shared edge proxy** `infra/edge/` (its own Compose project, run from `/srv/edge`): Caddy owns ports 80/443 for the whole server, gets certificates automatically, and routes each hostname to its module over the external Docker network `edge`. The tracker's site `sites/fwt.caddy` takes its hostname from `FWT_DOMAIN`; security headers are kept (HSTS without `preload`, nosniff, frame DENY, referrer policy, permissions policy). The CSP allows Google Maps (scripts, `wasm-unsafe-eval` for its WebAssembly, tiles, fonts, `blob:` workers) and the API on the same origin, with no inline scripts. `EDGE_TLS=local` uses Caddy's local CA for tests.
- **`docker-compose.prod.yml` rewritten** for the client's VPS. It is one project, `fwt`, and publishes no host ports. Services:
  - **db:** `postgis/postgis:16-3.5`, data on a named volume. `infra/db/init-roles.sh` creates PostGIS and the `fw_migrator` / `fw_app` roles from passwords in `.env`; the migrator is no longer a superuser.
  - **migrator:** runs first; api and worker start only after it succeeds.
  - **api:** 3 uvicorn workers (`API_WORKERS`), not replicas.
  - **worker:** the scheduler, with `RUN_SCHEDULER_IN_API=false`.
  - **web:** Node build stage, then nginx serving the app and proxying `/api` and `/health` on the same origin, with no buffering for the live stream.
  - **backup:** see the next item.

  Every service has a healthcheck where one applies, restart policies, 20 MB × 5 log rotation and resource limits (about 7 GB in all, leaving room for other modules). Database pools are configurable (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`; 10 + 10 per process on the VPS) and stay under `max_connections=150`.
- **Backups** (`infra/backup/`): a daily `pg_dump` (custom format, compressed) and a tar of the uploaded files, each encrypted with gpg (AES-256, `BACKUP_PASSPHRASE`) and read back before it is kept. 14 daily and 8 weekly copies are kept. When `BACKUP_REMOTE` is set, rclone mirrors them off the server. `status.json` records each run for the smoke test.
  - `restore.sh` offers `list`, `drill` (restore into a scratch database, compare row counts, drop it), `database` (empty databases only), `files` and `fetch`.
- **`.env.production.example`:** every variable, with how to generate each secret (`openssl rand -hex 32` for database passwords, `-base64 48` for `JWT_SECRET`, `ARCHIVE_ENCRYPTION_KEY` and `BACKUP_PASSPHRASE`). It sets `COMPOSE_FILE`, so plain `docker compose` uses the production file.
- **Runbook 11** (`docs/runbooks/11-vps-deployment.md`):
  - starts with the checklist of information needed from the client;
  - server hardening: deploy user, SSH keys only, ufw 22/80/443, rules so Docker can't bypass ufw (`infra/server/`), unattended upgrades, fail2ban;
  - DNS check, clone with a read-only deploy key, first deploy, first Admin, data import;
  - Maps key restrictions for the new hostname;
  - update, rollback, backups with a restore drill and full restores, logs, secret rotation;
  - adding another module behind the edge proxy.
- **`infra/smoke-test.sh`:** run after each deploy. Checks HTTPS health and database, the API version against `version.json`, the sign-in page and its headers, same-origin API, HTTP → HTTPS, containers, the worker's last job and the last backup.
- **`backend/tools/admin_account.py`:**
  - `create` makes the first Admin (ADMIN001). It is refused if an Admin already exists.
  - `reset` is the emergency reset of a locked-out Admin: new password, unlock, re-activate, every session signed out, a password change at the next sign-in, and an `ADMIN_EMERGENCY_RESET` audit entry (never the password).
  - Run it with `docker compose exec api python tools/admin_account.py …`.
- **Mobile:** `docs/mobile/note-2026-12-02-production-base-url.md`. The production base URL is `https://<FWT_DOMAIN>/api`, set as the `FWT_API_BASE_URL` build setting. HTTPS only, no certificate pinning. No contract change.
### Changed
- `GET /health` also returns `version`, the running release.
- **Backend image:** installs the locked dependencies (`uv.lock`, `--frozen`), runs as an unprivileged user, and puts the virtualenv on `PATH`. `uv run`, Render's start command, keeps working without syncing.
- New `.dockerignore` files keep local files, `node_modules` and `.env*` out of the images. The Maps key reaches the web build only as a build argument.
- The production sign-in page no longer hints at the development blank-password shortcut.
### Removed
- `infra/caddy/` and `infra/nginx/`, the old single-stack proxies with `example.com` placeholders. Runbook 01 now points to runbook 11.

## [1.48.1] - 2026-12-02
### Changed
- Merged `main` after the audit report (#65, v1.47.0) was merged; no code change.

## [1.48.0] - 2026-12-02
### Fixed (audit 2026-12-01 correctness must-fix, owner 2 Dec)
- **M1:** a review decision (approve or reject) on a day covered by an approved payroll run is refused with `409 PAYROLL_LOCKED`, like recalculation and hand-entered times.
- **M2:** `GET /leave-requests/{id}` and `GET /reassignment-requests/{id}` return 404 unless the worker (for a reassignment, the original or the new worker) is in the caller's request scope (DEC-57). `GET /standing-assignments` lists, for non-Admins, only rows whose worker is in the caller's directory or whose site is in scope.
- **M3:** `POST /alerts/{id}/resolve` works only on an alert the caller can see (the open-alerts rule: target user, target role, or an employee in scope; Admin sees all), else 404. Each resolve writes an `ALERT_RESOLVED` audit entry; the optional `note` is its reason.
- **M4:** the draft-time month-end reports run inside a savepoint. A failing report no longer aborts the payroll transaction: the draft is saved, and Admin gets a `MONTH_END_REPORTS_FAILED` alert (re-run the draft or generate the reports from Reports).
### Changed
- **H6, owner decision: the payroll draft stays manual.** Admin creates it from the Payroll page. `GET /dashboard/summary` gains `payroll_draft_reminders` (Admin only): each country whose previous-month draft doesn't exist yet. From the 1st of each month the Dashboard shows Admin a "Payroll draft not created yet" banner with a link to Payroll until the draft exists. Docs that said the draft is created automatically (03 BR-PY-10, 06, 08, 10, 12, 16, DEC-45, D4, the payroll module page) are corrected; `POST /payroll/auto-run-check` stays as a manual Admin shortcut.
### Added
- **F1, new worksites join matching Worksites time rules.** `GET /worksites/time-rule-options?job_number=&country=` (Admin) lists the active, not-ended Worksites time rules a new site can join, same job kind (A/B/C) first. The Add Worksite wizard's Review step shows one checkbox per rule, ticked for same-kind rules; `POST /worksites` takes `time_rule_ids` and adds the site to them in the same transaction (audited `UPDATE_TIME_RULE`; a rule that isn't eligible is `422 INVALID_TIME_RULE`). An import gives each new worksite a `TIME_RULES_NOT_JOINED` warning listing the same-kind rules it won't be in, unless the file's Time_Rules sheet adds it.
### Not in this PR
- M5 (upload limits), M6 (Live Map trail query) and M7 (doc-14 NFR gaps) don't touch pay, attendance, permissions or data loss; they stay queued for after the pilot with H4 and the Lows.
- No mobile contract change: `docs/mobile/openapi-mobile.json` is unchanged.

## [1.47.0] - 2026-12-02
### Added
- **Full audit** `docs/reviews/audit-2026-12-01.md` (findings only, on `main` @ `ff4c046`): 1 Critical (the company default password is readable by every signed-in user, on screen and through the API, and accounts still on it can use the web API), 6 High (workers' phone tokens accepted on the web API; cost settings visible to every role; roster and its export unscoped; sync cursor floor never raised after the 60-day purge; public default `JWT_SECRET` not refused in production; automatic payroll draft never runs), 7 Medium, 5 Low, owner checks and the proposed must-fix order. No code change.
- Already fixed on `main` when this merged: C1, H1, H2, H3, H5 (v1.46.x, #66), plus the owner's scrub of stored default passwords. The rest is queued in `docs/status/PROJECT-STATUS.md` §3.

## [1.46.1] - 2026-12-02
### Security (owner, 2 Dec: scrub stored copies; confirm the web flow)
- **Migration `0034_scrub_default_password`** (data only, idempotent; prints and audits counts only, action `SECRET_SCRUBBED`): masks the default password in `audit_logs` (setting-change entries for `default_password` / `mobile_default_password`, and any diff holding a default password as a string), in Company_Settings `import_rows` (normalized value, raw cell, diff) of every batch, and in earlier `company_setting_values` versions that a later version has replaced. The version in force and future-dated ones keep their value. Defaults compared: every stored version plus the built-in one. Downgrade does nothing.
- **Imports:** after a commit, the stored Company_Settings row for the default password keeps only the mask; committing a preview whose value was scrubbed fails with `409 IMPORT_PREVIEW_EXPIRED` (upload the workbook again).
- **Web sign-in on a default password:** after sign-in the page stays on the **Password Change Required** screen ("Your account still uses the company default password. Choose a new password to continue: nothing else in the app is available until you do."), with the password just typed as the current one; no reload, and the hard-coded `ChangeMe123!` fallback and placeholder are gone. A `403 PASSWORD_CHANGE_REQUIRED` mid-session (for example after an Admin reset) switches to the same screen. A worker's web sign-in shows "Workers sign in on the phone app, not on the web."
- The "Dev Shortcut" hint on the sign-in page shows only in development builds (the server already allowed the blank sign-in only with `APP_ENV=local`). The voluntary password page no longer names the built-in default.

## [1.46.0] - 2026-12-02
### Security (audit 2026-12-01 must-fix, owner 2 Dec)
- **C1, default password.** Never returned by any API: `GET /settings` and `/settings/{key}/history` leave it out for non-Admins (history `403`) and show `********` to Admin; the `PUT` response, new audit entries, existing audit entries (masked when read, not rewritten) and import previews mask it too. `PUT /settings/default_password` needs text of 8+ characters and refuses the mask. Settings > Company shows it masked with a **Change** button (password field).
- **C1, forced change on the server.** Every web route refuses an account with `must_change_password` (`403 PASSWORD_CHANGE_REQUIRED`) except `/auth/me`, `/auth/change-password` and `/auth/logout`; the flag is read from the account on each request.
- **C1, check.** `tools/default_password_accounts.py`: read-only list of the accounts whose password is a current, earlier or built-in default, by Tally ID (no names, no passwords).
- **H1.** Worker tokens are refused on every non-mobile route (`403 WEB_ACCESS_NOT_ALLOWED`), and a worker's web login or refresh is refused and its session closed. `GET /mobile/me/payroll` is unchanged (mobile contract unchanged); `GET /payroll/my-records` (no caller) now refuses workers.
- **H2.** Pay and cost settings (doc 16 §2.1, all but `currency` and `default_salary_revision_code`) are Admin-only to read: left out of `GET /settings` and `403` on their history for other roles. The list is `fw/rules/settings_visibility.py`.
- **H3.** `GET /roster` and its `?format=xlsx` export are scoped by DEC-57 (directory scope: crew plus workers on my worksites), like the Operational Planner roster.
- **H5.** With `APP_ENV=staging` or `production` the settings refuse to load (API, worker, Alembic) when `JWT_SECRET` or `ARCHIVE_ENCRYPTION_KEY` is empty, shorter than 32 characters or a development value, naming the variable. `docker-compose.prod.yml` requires both.
### Added
- `ARCHIVE_ENCRYPTION_PREVIOUS_KEYS` (JSON list): archive verify/restore tries the current key, then these, so the key can be rotated without losing old archives (runbook 10).
### Fixed
- `tools/decrypt_archive.py` used a fallback key that didn't match the app's, didn't gunzip the payload and printed fields the archive doesn't have; it now reads the same keys as the API.
### Tests
- `tests/test_security_must_fix.py` (12 tests). Test users are created with `must_change_password=False` (the model default is `True`, which the server now refuses); tests that used worker tokens on web routes use the phone route.

## [1.45.2] - 2026-12-02
### Removed
- **The old `/planner` page** (`web/src/routes/Planner.tsx`) and its route: nothing linked to it (the route rendered the Operational Planner). Its two backend endpoints, used by nothing else, are gone too: `GET /schedule/coverage` (`SchedulingService.get_coverage_view`) and `GET /workers/{id}/allocation` (`get_worker_allocation`), with their schemas (`Coverage*`, `WorkerAllocationResponse`, `AssignedWorkerSummary`) and the unused `get_public_holidays_map`. The Operational Planner (`/operational-planner/coverage`, `/operational-planner/roster`) and the Base Planner are unchanged; the planner scenario tests (default target day, excess marking) now run against `get_operational_coverage`. Not in the mobile contract.

## [1.45.0] - 2026-12-02
### Changed
- **Time rule levels (DEC-71, owner 2 Dec 2026).** Five levels, most specific first: Employee > Drivers > Worksites > Company season > Company default. The company default (a Company rule with no end date) sets all five times; a season (an end date) sets only what changes; every rule inherits blank times from the level below. New **Worksites** rules list their sites (`time_rule_worksites`). The TEAM scope and outdoor-only/indoor-only rules are removed: migration 0033 turns each TEAM rule into one Employee rule per crew member and each outdoor-only (indoor-only) Company rule into a Worksites rule over the A and C (B) sites, audited as `TIME_RULE_MIGRATED`; new TEAM rules are refused (`TEAM_RULES_REMOVED`).
- **Mixed days and the crew break.** Start times come from the day's first scheduled site, end times from the last; the break is the longest among the day's site rules. The crew break (salary structure) is the break unless a season or Worksites rule that day is longer; an Employee or Drivers rule's break wins. One resolver (`resolve_day_schedule`) for attendance, the phone's day plan (snapshot and change log), the planners and the Settings check tool.
- **Permissions and dates.** Everyone sees the rules for their scope. Company default, season and Drivers rules: Admin; Worksites and Employee rules: Admin, Engineers and Superintendents within their scope (DEC-57). An edit can clear a time or the end date and takes effect from a chosen date (a later date splits the rule); a change reaching into an approved payroll period is refused (`PAYROLL_APPROVED`). Every change is audited and re-sends the affected day plans. Routes moved to `fw.api.time_rules`.
- **Settings > Time Rules** rewritten: filters by level and worksite, level badges, what each rule applies to, In effect / Upcoming / Ended, one **New rule** form (level, worksites multi-select with job kind, group, zone and search, or an employee search; dates; the five times with clear buttons; notes), Edit / End / Remove. **Worksite** and **Employee** pages get a Time rules section with "Add rule for this site / person". The attendance **Planned Times** table shows the winning rule, level and site of each time.
- **Import:** `Time_Rules` gets `level`, `worksites` (job numbers, comma-separated) and `employee` (Tally ID) at the end; older files still import; TEAM and outdoor/indoor-only rows are errors. The demo workbook's summer rule is now a Worksites rule over its A sites.
- **Salary Structures table:** no Currency column; the currency is said once above the table ("All amounts in AED"; each currency and the row's country when both countries are shown). Hours / Break is the third column.
### Fixed
- The database reset now clears `time_rule_worksites` before worksites.
- Mobile note `docs/mobile/note-2026-12-02-time-rule-levels.md` (no contract change).

## [1.44.1] - 2026-12-02
### Changed
- **Managed lists: filters show what's in the data.** Staff type and grade filters (Employees, a worksite's Job Items) list the distinct values present, retired ones marked "(retired)" (`GET /lookups/{list}/filter-options`). Create and edit dropdowns keep the active list. The Employees page gains a grade filter.
- **Deactivating a staff type:** the last active one is refused (`LAST_ACTIVE_VALUE`); the confirm shows how many active employees and job items use it and whether it is a budget-only role (`GET /lookups/{list}/{id}/usage`). Settings > Managed Lists explains "retired".
- **Document expiry alerts at once:** the check also runs after an import commit or rollback and after a document is added or edited; it includes documents already expired, refreshes alerts that have since expired and resolves renewed ones.
- **Dashboard and Documents page agree:** the dashboard's Document expiry section and count read the Documents list (`due_only=true`), expired first in red; the Documents page opens on "Expired and expiring" with the company lead days.

## [1.44.0] - 2026-12-01
### Changed
- **Planner header, compact and sticky** (Operational and Base Planner): no in-page title, and the description is in an info tooltip. One toolbar row (week, Coverage / Worker Roster, crew, search, sort, Undo/Redo icons); one row of actions that collapses into **More** on narrow screens; the legend is in a **Legend** popover. 91 px instead of 266 px (Operational, 1440×900) and 639 px (phone).
- **Time rules: the company default rule is complete, narrower rules inherit.** A company default rule (COMPANY, ALL, no end date) must set all five planned times: on create, edit and import (`DEFAULT_RULE_INCOMPLETE`). Settings warns about an active default rule that is missing one. Points no rule sets come from the company default settings point by point (before, only when a site time was missing).
- **Attendance shows where each planned time came from** (Planned Times in the detail drawer; `inputs_snapshot.planned_sources`). The Settings resolver check shows the same filled times as attendance.
### Fixed
- A time rule's 0-minute break (e.g. Ramadan) was replaced by the default 30 minutes in attendance and the phone's day plan. Mobile note `docs/mobile/note-2026-12-01-zero-minute-break.md` (no contract change).

## [1.43.0] - 2026-12-01
### Fixed
- **Imported time rules lost their times.** The master import's `Time_Rules` commit saved the rule with only its break and hours change: `accommodation_start`, `first_site_start`, `last_site_end`, `accommodation_end` and `notes` were read and shown in the preview but never stored. The day then fell back to the company default times field by field, so an imported Drivers Day (05:30–18:30) planned drivers on the normal day. Rules imported before this fix keep their empty times: re-import after a reset, or fill them in Settings > Time Rules.

## [1.42.0] - 2026-12-01
### Added
- **Live Map:** "Zoom to all boundaries" fits every loaded polygon. The trail date picker shades the days with recorded positions for the selected worker (`GET /live/trail/{employee_id}/days?month=YYYY-MM`, scoped like the trail).
- **Ages as people say them:** one helper (`dates.formatRelativeAge`) for the Live Map card, list and marker tooltip: "just now", "5 min ago", "3 h ago", "2 days ago", "3 weeks ago". Hover shows the exact site-local time (`time_zone` on `/live/positions`).
- **Swapped coordinates are refused.** Boundary import, the import preview (`Worksites`/`Accommodations` `boundary_polygon`) and the boundary editor's save refuse polygons whose latitude and longitude look swapped (`SWAPPED_AXES`); points outside the country are saved with a warning (`OUTSIDE_COUNTRY`).
### Changed
- **Scrollbars blend in:** thin, no track, no arrows, theme colour (light and dark), invisible until the area is hovered, focused or scrolling. Horizontal tab strips (Settings, Reports, `Tabs`) show no scrollbar: a soft edge fade, and wheel, drag and arrow-key scrolling (`<HScroll>`).
### Fixed
- **Live Map boundaries missing.** The map loaded polygons from `/boundary-queue`, whose default became "no boundary yet" on 4 Nov, so it received only entities without boundaries; Supervisors and Viewers got a 403 and saw none. It now reads the scoped `GET /live/boundaries`.
- The Boundaries page's "All Statuses" filter showed only entities without a boundary (it sent no status; the server default is UNSET).
- The Live Map summary chips always showed 0 (they read a `summary` key the API doesn't send).
- When Google refused the map key, the Live Map crashed the page while removing markers instead of showing "Map unavailable".

## [1.41.0] - 2026-11-30
### Added
- **Scheduler on single-process hosting.** New setting `RUN_SCHEDULER_IN_API` (default false; `true` in `render.yaml`): the API process runs the same timed jobs as the worker container. A PostgreSQL advisory lock keeps one runner active anywhere (worker, API instances, the Admin button).
- **Catch-up after a gap.** Each job's last run is stored in the new table `scheduled_job_runs` (migration 0032), and what is due is read from it: day close and pending visits run for every missed site day (oldest first, at most 31), the other daily jobs once, the alerts when 15 minutes have passed. A failed day is retried from that day on the next pass. A free Render instance catches up when it wakes.
- **Settings → System → Scheduled jobs** (Admin): each job's last success, last day done, failures and what is due, with **Run due jobs now**. API: `GET /scheduled-jobs`, `POST /scheduled-jobs/run-due` (`409 SCHEDULER_BUSY` while a pass runs).
- Runbook 09 §8: scheduled jobs on Render.
### Changed
- **Standing assignments schedule public holidays as normal** (worked as OT2), like Base Planner templates (ADR-032, DEC-01). Weekly off days are still skipped.
- **Time-rule changes reach phones.** Create, edit (the old and the new range), deactivate and import publish `TimeRuleChanged`; the working `DAY_PLAN`s of the workers in the rule's scope (person, team, drivers or company), for its dates in the sync window, are written to the change log through the shared resolver. Mobile note `docs/mobile/note-2026-11-30-time-rules-and-standing-holidays.md` (no contract change).
### Fixed
- The time-rule listener (never called before) wrote fixed 05:00–17:00 `WORKING` plans for every day; it now resolves each day like the snapshot.
- Editing a time rule's dates failed with a 500: the audit diff held `date` objects that JSON can't store.
- Docs 07, 13, 14 and the v1.1 documents said nothing deletes old `sync_changes` rows. `retention_purge` deletes rows older than 60 days; what is missing is raising `sync_cursor_floor` (audit).

## [1.40.0] - 2026-11-30
### Added
- **v1.1 client documents** in `docs/v1.1/`, each with version, date and "changes since v1.0", written for PDF export: `srs-v1.1.md` (assembled from the numbered docs and PROJECT-STATUS §1; plain tables, no repo jargon), `architecture-v1.1.md` (rewritten from the code: worker loop and its jobs, on-demand jobs, Render and `render.yaml`, Google Maps, storage, sync and the change log, caching, security), `database-schema-v1.1.md` (doc 07 with an overview per area).
### Changed
- Numbered docs checked against the code and the owner confirmations; mismatches fixed in 01, 02, 03, 04, 05, 06, 07, 12, 13 and 14 (listed in the PR).
- `13-architecture.md`: real worker jobs, no job queue, local storage only, Render pilot, real health endpoints and database roles.
### Removed
- **Procrastinate** (never used) and its transitive packages (asgiref, attrs, croniter, psycopg, psycopg-pool, python-dateutil). `tzdata` is now pinned directly, because `zoneinfo` needs it on Windows and slim images.

## [1.39.0] - 2026-11-30
### Changed
- **Mobile contract 1.3.0 (DEC-70).** `DAY_PLAN` gains `is_public_holiday` (default false) and `holiday_name` (optional, additive). A worker with scheduled work on a public holiday now gets `WORKING` with the normal planned times and alarm, flagged as a holiday, instead of `SKIPPED`. A holiday without scheduled work stays `SKIPPED` / `PUBLIC_HOLIDAY`. A holiday rename now re-sends the day plans of its dates. `docs/mobile/openapi-mobile.json` regenerated; note `docs/mobile/note-2026-11-30-contract-1.3.0.md`.
- **Phone planned times use attendance's resolution.** The snapshot and the change log no longer take the first active time rule covering the date. They use the ADR-012 resolver with the worker's context (driver, accommodation, team links), fill missing points from the company default times, and take the break from the crew break (salary row), then the time rule, then the company default (DEC-03, DEC-41). `standard_hours` is the salary row's standard hours plus the rule's change (for example Ramadan).
- The snapshot's DAY_PLAN section now calls the same batched `resolve_day_plans` as the change log, so the two can't differ.
- Attendance and the phone share the completion steps (`fill_default_times`, `break_source` in `fw.rules.time_rules`; `load_default_times`, `time_rule_definitions` in settings). Attendance results are unchanged.
### Notes
- No migration.

## [1.38.0] - 2026-11-30
### Added
- **Holiday changes reach phones on the next incremental sync** (owner, O6; DEC-69). Adding, moving or removing a public holiday (web or import) writes a `DAY_PLAN` change for every active worker of the country, for each date whose holiday status changed, inside the sync window (today to today + 30). No push.
  - The payload is what the snapshot sends for that date (`fw.modules.sync.day_plans`, now shared by the snapshot and the change log): approved leave, then the holiday (`SKIPPED` / `PUBLIC_HOLIDAY`), then scheduled work (`WORKING` with the time rule's planned times and alarm), then the weekly off (`OFF`), else `FREE`.
  - Removing a holiday, or moving it by a day for moon sighting, gives the old date back as a normal day; nobody is marked off. Renaming or changing only the moon-sighting flag sends nothing.
### Fixed
- The old holiday listener (never wired) would have sent `SKIPPED` to every worker even when a holiday was removed. It now re-resolves the day.
- `DAY_PLAN` changes written when a worker's schedule changes (including the daily roster job) always said `WORKING` with fixed times, even on a holiday, a leave day or under a time rule. They now carry the snapshot's day plan.
### Notes
- No contract revision: the payload shape is unchanged and `openapi-mobile.json` is unchanged. Note for the mobile team: `docs/mobile/note-2026-11-30-holiday-day-plans.md`.
- No migration.

## [1.37.0] - 2026-11-30
### Added
- **Worksite Schedule calendar** (Batch 10 C, mockup `docs/design/mockups/10c-worksite-calendar.png`). One "Schedule" tab replaces the Occurrences and Schedule views.
  - Month / Week toggle, a month picker, four cards (Required hours, Planned hours, Gaps in days, Done = approved attended hours), a Mon–Sun grid with other months greyed, the legend and a Job Items filter that recomputes statuses and cards in the browser.
  - Day statuses: Not applicable, Gap, Partly covered, Covered, Done (`fw.rules.scheduling.day_status`, mirrored in `web/src/features/schedule/calendar.ts`). Weekly-off and leave covers count as planned; people on approved leave do not.
  - A past day with approved attendance is judged by it alone (owner, on review): Done when attended ≥ required, Partly covered when 0 < attended < required, Gap when attended = 0 (for example an approved ABSENT). Past days without approved attendance yet stay Covered. `has_approved_attendance` on each day and item lets the Job Items filter apply the same rule; the legend explains each status in a tooltip.
  - Monthly and longer windows: scheduled days carry the window's requirement; an unscheduled window shows a "due this week" marker in the week it is due, and is a Gap on its last day once it has ended.
  - Clicking a day opens a side panel: each job item with required vs planned staff and hours, who is planned (covers marked), attended hours, and "Open Operational Planner" on that date for the roles that can open it.
  - Backend: `GET /api/v1/worksites/{id}/calendar?from_date=&to_date=` (at most 42 days, scoped like worksite detail, DEC-57). A fixed number of queries whatever the worksite's size; no money.
- **Public holidays page** (mockup `10c-public-holidays.png`) under Settings: country and year selects, Year | Month toggle, 12 mini calendars or one large month, the list with consecutive days grouped ("20–22 Mar"), a moon icon for "subject to moon sighting", the total of holiday days, and an empty state. Admin adds, edits and removes (DEC-67); others read.
  - `public_holidays.is_tentative` (migration `0031_holiday_tentative`, default false); `is_tentative` import column at the end of the Public_Holidays sheet (blank keeps the value).
  - `POST /public-holidays` accepts `to_date` (one row per day, at most 14) and now returns the list of rows it created (it returned one object); new `PUT /public-holidays/group` and `DELETE /public-holidays?ids=` edit or remove one holiday's days in one step.
  - A holiday date that has attendance inside an approved payroll can't be added, moved or removed (`409 HOLIDAY_PAYROLL_LOCKED`; an import row is an error with the same code). Renaming or flagging in place is allowed.
- **UI layer** (mockup `10c-dialogs-and-notifications.png`): `dialogs.success` and `dialogs.error` (StatusDialog: icon, title, text, the field errors of a 422 and "Try again"); the confirm dialog in the same centred style; `SidePanel`; `DialogIcon`.
### Changed
- **Toasts** leave after 5 s (success, info, warning); errors stay until closed.
- **Type-to-confirm** on irreversible actions: time rule and reporting-line deactivation (DEACTIVATE), payroll approval (APPROVE), Tally ID change (CHANGE), archive retention purge (PURGE). Employee, worksite and job-item deactivation (DEACTIVATE) and the database reset (RESET) already asked for it.
- **App-wide sweep:** inline success text replaced by toasts (Archive, Employee detail, Imports, Settings, Users, Worksite detail); "Loading..." text replaced by skeletons; plain "No ... found" text replaced by the EmptyState component on every list, table and report that can be empty.
- **Status colours** follow the mockups: `--fw-success` #267947, `--fw-warning` #F58014, `--fw-danger` #E02D33, new `--fw-success-muted` for "Covered".
### Notes
- Migration 0031 is additive. No mobile contract change (`docs/mobile/openapi-mobile.json` unchanged).
- Holiday changes still reach phones only at their next full sync (open question O6).

## [1.36.0] - 2026-11-30
### Changed
- **Imports find columns by header name** (row 4) instead of by position (queue item). Columns may be moved and a file may carry extra columns of its own. Names match ignoring case, surrounding spaces, spaces/dashes versus underscores and a trailing `*`. Pure rule `fw.rules.imports.map_headers`.
  - A missing **required** column is an error on every row of the sheet (`HEADER_MISSING`). A missing **optional** column reads as blank, which keeps existing values, so a file made from an older template still imports.
  - A column that appears twice is an error (`HEADER_DUPLICATE`). An unknown header is ignored, with a warning on the sheet's first row (`UNKNOWN_COLUMN`).
  - The template README's row-4 note says columns are matched by name.
### Notes
- No migration, no API or mobile change. Deferred (out-of-scope) sheets are still only listed as skipped.

## [1.35.0] - 2026-11-30
### Changed
- **Profile changes apply before the day's work** (owner follow-up on #51, DEC-68). The worker now runs `profile_changes` **first**, at the start of each site country's day (Asia/Dubai for AE, Asia/Riyadh for SA; before it ran once at the deployment country's day, after day close and pending visits). Attendance recalculation (`AttendanceService.recalculate_day`) and roster materialisation also apply due changes for their employees before reading the profile, so a change effective today is in force for today's calculations even between worker ticks or on hosting with no worker. Pending rows are locked with `FOR UPDATE SKIP LOCKED`, so a change is never applied twice.
- The worker loop body is now `WorkerScheduler.tick()` (testable); behaviour is otherwise unchanged.
### Fixed
- **`web/src/api/schema.d.ts` regenerated** from `backend/openapi.json`. It was about 845 lines behind. No web type errors came out of it: only `System.tsx` imports the generated types.
### Added
- **CI checks:**
  - **API schema unchanged:** the backend job regenerates `backend/openapi.json` and fails if it differs from the committed file.
  - **Web API types match:** the web job regenerates `src/api/schema.d.ts` from the committed `openapi.json` and fails if it differs.
  - Both print the command that fixes them, like the mobile contract check.
  - To make the schema check deterministic, the health routes (`/health`, `/health/liveness`, `/health/ready`, `/health/readiness`) register HEAD separately and out of the schema. A route with both GET and HEAD got its operationId from a set, so it changed between runs. GET and HEAD both still answer.
### Notes
- No migration, no mobile contract change.

## [1.34.0] - 2026-11-30
### Added
- **Future-dated profile changes** (DEC-68, queue item from 25 Nov 2026). Profile details (grade code, staff grade description, driver) accept a future `effective_from`. The change is stored as **pending** in the new `pending_profile_changes` table and the employee is unchanged until then; the daily job (`profile_changes`, after pending visits) applies it on that date (each employee's site date), writes the attribute history dated on that day and audits it (`APPLY_PROFILE_CHANGE`, role SYSTEM, on behalf of the requesting Admin).
  - Values are validated when asked for (same errors as an immediate change) and again on the day. A value that is no longer valid then (inactive grade code or staff type, staff type now locked by a new role) marks the change **FAILED** with the reason (`FAIL_PROFILE_CHANGE`) and the employee is left unchanged.
  - One pending change per employee, field and date; asking again for the same date replaces it.
  - New endpoints, Admin only: `GET /employees/{id}/pending-profile-changes` (`include_resolved`) and `DELETE /employees/{id}/pending-profile-changes/{change_id}` (cancel, audited).
  - Employee page: the Edit Role / Grade / Driver dialog has an **Effective from** date and lists scheduled changes with Cancel.
### Changed
- `FUTURE_PROFILE_CHANGE_NOT_SUPPORTED` is gone: a future date now schedules the change.
- The Edit Role / Grade / Driver button shows for Admin only; the endpoint was already Admin only, so Engineers got a 403.
### Notes
- **Migration `0030_pending_profile_changes`** (additive: one new table). No existing data changes. Database reset clears the new table.
- **No mobile contract change.**

## [1.33.0] - 2026-11-30
### Changed
- **Payroll job cost allocation by attended hours** (owner, 25 Nov 2026). A draft splits each worker's final staff cost over the worksites by **approved attended minutes** (site visits on approved days, including days calculated from manual times), instead of scheduled hours. The parts now add up to the final cost exactly (the rounding remainder goes to the largest share).
  - **Fallback:** a worker with no approved attended minutes in the month is allocated by scheduled hours, recorded as `snapshot.cost_allocation_basis = SCHEDULED` and listed in the run issues as `COST_BY_SCHEDULE`. A worker with neither is listed as `COST_NOT_ALLOCATED`. The issues response has `cost_by_schedule_count` and `cost_not_allocated_count`, and the Payroll page shows both.
  - **One definition:** `fw.modules.attendance.approved_attended_minutes` is used by both payroll and planned vs actual (and so job costing). Planned vs actual now also counts days calculated from manual times, which keep no `site_visits` rows and were missed before.
  - **Budget-only lines** stay actual = planned.
- **Existing runs:** approved runs are never recalculated and keep their allocations. **Draft runs change when they are recalculated** (Re-run draft), because their allocation weights move from scheduled to attended hours.
### Notes
- **No migration, no mobile contract change.** Docs 06, 07 and `modules/payroll.md` are updated; 06 no longer says Engineers review payroll drafts (DEC-47).

## [1.32.0] - 2026-11-30
### Changed
- **DEC-67: company settings, public holidays and consent notices are Admin only to change** (owner, 30 Nov). `PUT /settings/{key}`, `POST`/`DELETE /public-holidays` and `POST /consent-policies` now return 403 for Engineers (they were Admin and Engineer); every role still reads them. The Budget-Only Roles editor (a company setting) is read only for Engineers. Time rules are unchanged. Docs 02, 08, 16 and the register updated.
### Added
- **CI: mobile contract check.** CI regenerates `docs/mobile/openapi-mobile.json` and fails if it differs from the committed file: "mobile contract changed: bump the contract revision and update docs/mobile".
- **`docs/mobile/google-maps-key.md`:** the Android Maps key for the mobile team (why, cost, who does what, restrictions, `MAPS_API_KEY`, rules, what to send us, release checklist), linked from `docs/mobile/README.md`, runbook 08 and handover-v1.
- Tests: `tests/test_dec67_admin_only_settings.py` (403 for non-Admin writes, 200 for Engineer reads, Admin writes still work).
### Notes
- **Mobile:** `push_token` is now described as "unused in v1, always null" in the sync contract; no shape change, no new revision. The integration guide's example sends `null`.
- **No migration.**

## [1.31.0] - 2026-11-25
### Changed (docs clean-up, v1.1 structure; docs and file moves only)
- **One index:** `docs/README.md` rewritten (folders, precedence rule, start here for developers, the client and the mobile team). Root `README.md`: summary, quick start, links.
- **`docs/status/PROJECT-STATUS.md`** replaces the two handover docs: owner confirmations, what's built (PR/DEC references), the queue, open questions, environments, how to run things. Updated in every batch PR from now on; `CLAUDE.md` points to it.
- **`docs/mobile/`:** `sync-contract.md`, `integration-guide.md`, `handover-v1.md` and `openapi-mobile.json` (moved from the repo root; CI exports to the new path), plus `README.md` (files to send, rev 1.2.0, the proxy, the revisions table). One-line pointers stay at `docs/09-mobile-sync-contract.md` and `docs/18-mobile-integration-guide.md`.
- **Renamed** `18-company-settings.md` → `16-company-settings.md`; `archive-backup-retention-lifecycle.md` → `runbooks/10-archive-and-retention.md`; load test and restore drill results → `docs/reviews/results/` (the two tools write there).
- **`docs/archive/`** (with a README and "Superseded by" lines): both handover docs, the 19 Nov mobile notes, `KICKOFF_PROMPT`, D5 transport, PHASE-10 transport, the old D1 planner (its still-valid parts merged into the rebuilt D1 §13), the PR 22–23 review and the root `reports-briefing.md`.
- **Split** the manual testing guide: `docs/testing/manual-testing-guide.md` (a full checklist on the mock demo people) and `tools/mobile-proxy/README.md` (the proxy parts). The dev blank-login note moved into `backend/README.md`.
- **Deleted** `infra/docker-compose.yml` and `infra/docker-compose.prod.yml`: the repo-root files are the ones used (the infra copy used an older PostGIS image). `infra/init-db.sql`, Caddy and nginx configs stay.
### Fixed (spec now matches the code)
- **07 data model:** every table and column checked against migrations 0001–0029; payroll hour columns, `attendance_manual_times`, `archive_records` added; transport tables and `notification_logs` removed.
- **08 API:** Appendix A lists every endpoint with methods and roles from the generated OpenAPI; pagination, idempotency and error codes corrected; stale and transport rows removed; `backend/openapi.json` regenerated.
- **16 company settings:** nine seeded settings added; keys the code reads but doesn't seed marked "Not seeded" with the code's real defaults.
- **11 import / import-templates README:** a sheet reference for every column, generated from the import registry (the committed template matches it).
- **02 roles:** the matrix follows the role checks, DEC-47, DEC-57, DEC-61 and the owner's role confirmations.
- **12 reports:** provisions report is Admin only; transportation time is client report #7 (not the dropped transport feature); alert list matches the code.
- **Decisions:** ADR index complete with statuses (ADR-006 superseded by 033); the register notes supersessions and the unused numbers DEC-02, DEC-08, DEC-20.
- **Dropped features removed** from current docs: transport (one scope line in 01, DEC-44), push/FCM, email/SMTP, MapLibre/MapTiler/Nominatim, the weekly scorecard; the process in 15 is now Claude Code with batch PRs merged by the owner; a role description replaces a person's name in D3.
### Added
- `docs/demo/demo-flow.md`: the 75-minute client demo run sheet.
### Notes
- **No app code change** (only the CI and tool output paths), **no migration, no mobile contract change.**

## [1.30.0] - 2026-11-25
### Fixed (19 Nov meeting items)
- **Item 7, locked again after an Admin reset.** The default-password expiry counted from the account's creation, so an account older than the limit was locked again at the first login after a reset. It now counts from when the default was issued: a reset sets `password_changed_at` to now, and the check uses it (web and mobile login).
- **Item 11, scheduled workers shown as "Not Scheduled".** The Live Map and the dashboard's live counts read only scheduled work. Workers planned today only by a Base Planner template had none: the template roll-out starts tomorrow, and older plans predate it. Today's template slots now count as scheduled when a worker has no scheduled work that day, the same rule the phone uses.
- **Live Map stream.** The page listened for unnamed stream messages while the server sends named `position` events, so the list never updated while connected. It now refreshes (debounced) on each event.
- **Item 5:**
  - **Leave label on extra staff.** Extra staff on approved leave show the TO_BE_COVERED leave label, tagged "Extra Staff", until covered, and appear in Staffing Gaps.
  - **Staffing Gaps template matching.** It also now follows the planner's own template rules: monthly masks, template dates, and the worker's weekly off.
  - **Off-Day Mismatch warning** only when the leave includes the cover's weekly off day, on the server and in the leave forms.
  - **Cover choices.** The leave screens' cover dropdowns leave out workers on leave, already covering an overlapping leave, or on a PERMANENT job in the dates (new `GET /leave-requests/cover-availability`). The planner's cover picker no longer offers workers on approved leave (the flag was always false) or workers blocked by another job that day.
### Added
- **Item 6, assignments export and import** (Operational Planner; Admin, Engineer, Superintendent; scope DEC-57):
  - `GET /operational-planner/assignments.xlsx` exports the week in view;
  - `POST /operational-planner/assignments/import` takes the same file;
  - **Check file** first, then **Import** adds only assignments that don't exist yet, validated like planner edits. Nothing existing is changed or removed;
  - this replaces the "Import Schedule" link, which pointed at the Master Data Import (no assignments sheet).
- **Item 7:** the Users page shows each person's name (`employee_name` in `GET /users`), and it now asks for up to 1,000 users instead of the first 50.
- **Item 1:** what the country selection does (docs/03 §8.1), and a one-line hint under the country pickers (worksite wizard, new employee, public holiday).
### Notes
- **No mobile contract change.** The phone already merged template slots into its schedule.
- **No migration.**

## [1.29.0] - 2026-11-25
### Added (chore: Render setup)
- **`render.yaml` (Render Blueprint), for new environments.** The owner sets up the existing services by hand.
  - **Static site `field-worker-tracker-1`:**
    - the CI build (pnpm, frozen lockfile), published from `web/dist`;
    - rewrites in order: `/api/*` → `https://field-worker-tracker-2.onrender.com/api/*`, then `/*` → `/index.html`;
    - `VITE_GOOGLE_MAPS_API_KEY` and `VITE_GOOGLE_MAPS_MAP_ID` as `sync: false`;
    - no `VITE_API_URL`.
  - **Docker backend `field-worker-tracker-2`** (free plan):
    - the start command runs `alembic upgrade head` before uvicorn, because the free plan has no pre-deploy command; the paid-plan `preDeployCommand` is kept as a comment;
    - a health check;
    - every variable `sync: false`, with no values.
  - Nothing for push, email, MapTiler or Nominatim.
- **Runbook 09:**
  - the current services;
  - the hand settings for the existing backend (Docker Command with the migration) and static site (the two rewrites, env vars, leftovers to delete);
  - creating a new environment from the Blueprint;
  - why the rewrite order matters;
  - `VITE_` values need a rebuild;
  - what to do when a deploy fails (`alembic current` / `heads`).
- **Runbooks 01 and 08** point to it. Runbook 01 no longer lists a push key.
### Removed
- **`web/vercel.json`:** Vercel isn't used (owner, 25 Nov 2026). The Render static site's rewrites replace it.

## [1.28.0] - 2026-11-25
### Added (docs: mobile handover)
- **`docs/mobile-handover-v1.md`:** one standalone document for the mobile team. It covers:
  - every contract change since revision 1.1.1, with before/after bodies and what the app must do: lockout `403 ACCOUNT_LOCKED`, the error `detail` key, no push, no scorecard, gzip, template schedule items, the device-mismatch alert, value-only changes;
  - worksite and camp boundaries as the app receives them: GeoJSON `Polygon`, `[lng, lat]`, closed rings, holes, `geofence_circle` with named keys, and a worked example;
  - drawing a boundary with `PolygonOptions` / `LatLng` in the Google Maps SDK for Android;
  - setting up the Maps SDK key: its own Android key restricted by package name and SHA-1 to the Maps SDK for Android, no Map ID, and the key passed in from a build variable, never committed.
- **Runbook 08 §6:** the same Maps SDK for Android key setup.
- The 19 Nov mobile notes and the integration guide point to the new document.

## [1.27.0] - 2026-11-25
### Added (Batch 7: login lockout, push and email removal, decision records)
- **Login lockout (DEC-66), web and mobile:**
  - 5 wrong passwords in a row lock the account for 15 minutes (company settings `login_max_failed_attempts`, `login_lockout_minutes`).
  - While locked, every login, even with the right password, gets `403 ACCOUNT_LOCKED` with `reason`, `locked_until` and the unlock time in site time.
  - A successful login resets the count; once a lock has expired the count starts again.
  - An unknown user name gets the same reply and the same password-hashing work as a wrong password.
  - The count and the lock are committed even though the login fails.
  - Migration 0029 adds `users.last_failed_login_at` (the count reuses `users.failed_attempts`) and the two settings.
- **Admin "Unlock account"** on the Users page (`POST /users/{id}/unlock`), with a **Locked** badge. Every lock (`LOCK_ACCOUNT`, including the default-password-expiry lock), unlock (`UNLOCK_ACCOUNT`) and reset is audited. `GET /users` shows `locked_until` and `failed_attempts`.
- **Device mismatch alert:** a mobile login refused with `DEVICE_MISMATCH` raises the Admin alert `DEVICE_MISMATCH_ATTEMPT`. There is one open alert per worker per site-local day; later attempts add to its count. It appears with the device alerts on the dashboard.
- **Decision register:** DEC-62 (no email notifications), DEC-63 (no weekly scorecard), DEC-64 (no push in v1), DEC-65 (fixed import template only), DEC-66 (login lockout). "Superseded" notes were added in the requirements at §11, §16, §18 step 2 and §20; the client text is unchanged.
### Changed
- **Push is not used in v1:** `FcmPushProvider`, `PUSH_BACKEND` and `FCM_CREDENTIALS` are removed, and the null provider sends nothing and says so. The empty email adapter, `EMAIL_BACKEND`, `SMTP_*` and the Mailpit service in docker-compose are removed too. Existing `.env` files with these keys still load.
- **Mobile contract rev 1.2.0** (`docs/09`):
  - lockout is `403 ACCOUNT_LOCKED` (`429 RATE_LIMITED` and `Retry-After` are removed);
  - §7.4 push is "not used in v1";
  - the scorecard endpoint and the `SCORECARD` entity are removed;
  - gzip is documented;
  - the error example now shows `detail`, which the server has always sent, instead of `message`.
- **Import template:** Company_Settings rows are the real current defaults (from `DEFAULT_COMPANY_SETTINGS`), not EXAMPLE rows, so a fresh import sets them. `ot2_weekdays` is removed from the template, the defaults and the country rules (unused since OT2 became holidays plus the worker's own weekly off day).
### Fixed
- **Effective-dated settings:**
  - A back-dated value (for example the 2026-01-01 defaults imported after a later change) now ends the day before the next value instead of staying open beside it.
  - A value on a date that already has a closed row replaces it instead of failing on the unique key.
### For the mobile team
- See `docs/09` §14 (1.2.0) and the mobile handover document. The app should show the `ACCOUNT_LOCKED` `detail`, must not register for push, and must not call the scorecard.

## [1.26.0] - 2026-11-25
### Changed (Batch 8: Google Maps is the dashboard's only map provider)
- **ADR-033 (revised 25 Nov, owner):** Google Maps only. MapLibre, MapTiler, Nominatim, `maplibre-gl`, `react-map-gl`, `terra-draw-maplibre-gl-adapter` and `VITE_MAP_PROVIDER` are removed. ADR-006's renderer, basemap and geocoding parts are superseded.
  - New dependencies (owner-approved): `@googlemaps/js-api-loader` 2.1.3, `terra-draw-google-maps-adapter` 1.7.0, `@types/google.maps` 3.67.0 (dev).
  - Keys only from `VITE_GOOGLE_MAPS_API_KEY` and `VITE_GOOGLE_MAPS_MAP_ID` (read at build time). Without them: "Map not configured".
  - Runbook 08: billing, Maps JavaScript API plus Geocoding API, referrer restrictions (`localhost:5173`, the Render web URL), daily quotas of 300 map loads and 100 geocodes, a quota alert at 80 %, a budget alert, and a rebuild on Render after changing `VITE_` values.
- **One map interface** (`web/src/features/map/port.ts`), with the Google implementation in `features/map/google/`.
  - The script loads once, lazily, only on pages with a map.
  - One map per page, pooled and reused across tabs, dialogs and in-app navigation. Markers (`AdvancedMarkerElement`) and polygons are updated in place. The Live Map doesn't reload the map on refresh or stream reconnect.
  - Every map opens on the road map; satellite and hybrid come from Google's own control.
  - Worker clusters use a small grid clusterer (`gridCluster.ts`); clicking a cluster zooms into it.
- **Boundary editor:** Terra Draw with its Google adapter. The instant checks are in `geo.ts` (WKT to and from GeoJSON, holes, ring closing and orientation, 7 decimals, too few points, out of range, swapped longitude/latitude, self-crossing). The paste box also accepts `SRID=`, Z and single-polygon `MULTIPOLYGON` WKT.
- **Boundary thumbnails:** lists and previews (Boundaries queue, accommodations, the worksite header) show a small SVG outline. The worksite header's **Show on map** opens the Boundary tab.
- **Place search:** Google Geocoding, only when Search is pressed (or Enter). No autocomplete, no reverse geocoding, nothing stored. A refused search says so in the search box; the map stays.
- **Failure panel:** if Google refuses the key or a quota is used up, the map area shows "Map unavailable today (usage limit reached)" and the rest of the page works.
- **Usage counter:** the browser reports each map created and each search to `POST /api/v1/map-usage`. Settings > **System** (Admin) shows map loads and searches per month for this environment against soft limits (company settings, 7,200 and 2,400 a month), with a warning when one is reached. Migration 0028 adds `map_usage_counters` and the two settings.
- **Backend:** the unused `MAP_STYLE_STREETS_URL`, `MAP_STYLE_SATELLITE_URL` and `MAP_API_KEY` settings are removed. Existing `.env` files with them still load.
### Measured
- A normal session on the demo data (Dashboard, Live Map with a refresh, Worksites, a worksite's Boundary tab with a map type switch, drawing and editing a boundary, one search, Live Map again, Settings > System) costs **1 Google script load, 1 map load and 1 geocode**.

## [1.25.0] - 2026-11-25
### Changed (Batch 9 step 4: reports in SQL, payroll draft in the background)
- **Reports read only the columns they show.**
  - The five attendance reports (daily, monthly, utilization, transportation, late/early departure) use one shared query instead of ORM rows, calculations in chunks and every employee again.
  - Movement, site visits, project summary and job costing select columns. They no longer load each worksite's job items.
  - For October (AE, 580 employees): Daily Attendance 3.5 → 1.2 s, Late/Early 2.9 → 0.65 s, Monthly 1.9 → 0.65 s, Utilization 2.3 → 0.58 s, Project Summary 1.6 → 0.55 s; every report under 2 s.
  - Output is unchanged: all 15 reports were compared row for row before and after.
- **Payroll draft:**
  - Salaries and worksite minutes are loaded in two queries instead of two per employee (1,206 → 48 queries); the records are byte-identical.
  - Draft plus month-end reports: 28–30 s → 17–20 s, 1,501 → 98 queries.
- **Payroll draft as a background job:** `POST /api/v1/payroll/runs/jobs` returns 202 with the job; `GET /api/v1/background-jobs/{id}` gives its status and progress.
  - The Payroll page shows a progress bar, survives a reload, and disables Generate and Re-run while a draft runs.
  - One draft per country and month at a time (409 with the running job's id).
  - A job whose server stopped is marked INTERRUPTED within 2 minutes and can be started again.
  - `POST /payroll/runs` still works as before, for compatibility.
- **The API keeps answering during a draft:**
  - large results are read in parts of 1,000 rows;
  - long loops give other requests a turn;
  - the month-end Excel files are written in a thread;
  - the API freezes its start-up objects for the garbage collector (`gc.freeze()`).
  - Other requests now wait at most about 200 ms; before these changes, 1.25 s.
- **New module `tasks`** (`background_jobs` table, migration 0027, additive). It sits just above `fw.core` in the layers contract. See `docs/modules/tasks.md`.
- **Cold page check (owner):** measured twice. The step 3 increase is real and has two causes:
  - each page's own code file is one more round trip (+30–45 ms);
  - Batch 10 B's three extra Dashboard calls (+~70 ms).
  - The step 2 backend, run next to the current one on the same data, is not faster.
  - Details: `docs/reviews/performance-baseline-2026-11.md`, "After step 4".

### Fixed
- **`.gitignore`:** the Python packaging patterns (`lib/`, `build/`, `dist/`, `var/`, `parts/`, `eggs/`, `env/`…) matched folders of any name anywhere. `web/src/lib` or `web/src/data` would have been silently left out of commits. They are now anchored to the repo root and `backend/`. `data/` is anchored to `/data/`, the client spreadsheets folder, which stays ignored.
  - Checked with `git status --ignored`: nothing that should be tracked was hidden.
  - The ignored set is local secrets (`.env`, `web/.env.local`), caches, runtime storage (`storage/`, `backend/storage/`, `backend/src/storage/`), `web/dist/`, the client files (`data/`, `docs/reference/client-files/`) and an empty `transport` folder of `__pycache__` left by a parked branch.

## [1.24.0] - 2026-11-25
### Changed (Batch 9 step 3: client cache and code splitting)
- **Client cache:** page reads go through one React Query cache (`web/src/api/apiCache.ts`), keyed by URL.
  - Data younger than 30 s is used without a request; for groups, zones, salary revisions, the supervisor list and the reassignment destinations, 5 min.
  - Older data shows at once and refreshes in the background.
  - Any successful write marks every cached read stale, so a page never shows data older than its own last change. Signing in, signing out and a 401 clear the cache.
  - Pages: Dashboard, Worksites, Worksite detail and its Schedule tab, Base Planner, Operational Planner, Employees, Attendance and Approvals. Refresh buttons skip the cache.
  - The approvals badge is one shared, cached query, polled every 30 s.
- **Code splitting:** every page except the Dashboard and Login is its own chunk, preloaded when its menu link is hovered or focused. The first load is 366 KB of JavaScript (115 KB gzipped), was 2.4 MB (597 KB). The map library (about 1 MB) loads only when a map is shown, including on Worksites and Worksite detail.
- **Measured** (`fw_perf`, local): repeat visits draw from the cache in 0–125 ms, so the "repeat visit < 300 ms" target is met. Static files on first load are 126–169 KB on the pages without a map, were 607 KB. See `docs/reviews/performance-baseline-2026-11.md`, "After step 3".
- **Tools:** `tools/perf/run_api.py` takes `FW_PERF_API_PORT` when port 8000 is busy.

### Fixed
- A planner visit served from the cache stayed on "Loading…": the page's first loading state was only cleared on a non-silent load. Found while measuring, before release.

## [1.23.0] - 2026-11-25
### Changed (Batch 10 B: the UI uses the component layer everywhere)
- **No browser dialogs, native date inputs or hand-made overlays are left.** The ui-rules baseline is empty, so `pnpm run lint` now refuses every new one.
  - **Dialogs:** `alert/confirm/prompt` became toasts and `useDialogs()` confirmations. Each confirmation has a title and a clear button ("Delete holiday?", "Roll back"); destructive ones are red and focus Cancel.
  - **Errors:** they show the server's message. A 422 lists each field, through `ensureOk`/`toast.error(err)`, instead of a generic "failed".
  - **Modals:** all 44 hand-made overlays became `Modal`: one header, a footer for the buttons, only the body scrolls, and Escape and focus behave the same everywhere. That includes the job item, copy boundary, assign and approvals dialogs.
  - **Dates:** every date field is the DatePicker.
- **Menu grouped by area:** Overview · Planning · Workforce · Sites · Time & Pay · Reports · Admin.
  - Items and groups a role can't use are hidden.
  - New entries: Staffing Gaps (the Operational Planner's gap list) and Accommodations (the Worksites tab).
- **Sidebar:** the collapse button moved to the sidebar footer, so it no longer covers the logo, and the collapsed state is remembered.
- **Favicon and titles:** a favicon from the app logo (SVG, 32 px PNG, apple-touch-icon), and a page title per route in the browser tab.
- **Dashboard: pending actions and alerts grouped by type.** Each section has a count, the 5 most recent items and "View all". The sections are: document expiry, cover needed, leave, reassignment and attendance approvals, pending visits, boundary queue, unassigned worksites (Admin) and device/tracking alerts, each shown only to the roles that can act on it. "View all" opens the right Approvals tab (`?tab=`).
- **Scrolling:**
  - one thin, hover-only scrollbar style for every scroll area;
  - the Operational Planner roster scrolls once, inside the table, with a sticky header;
  - the job page boundary map no longer captures the page's scroll (cooperative gestures) and fits the window;
  - the Reports pages show an EmptyState instead of an empty scroll box.
- **API:** `GET /pending-visits` takes an optional `limit`, used by the dashboard preview. Without it, the response is unchanged.
### Fixed (screenshot review on the demo data, 1440×900 and 390×844)
- **Phones:**
  - the sidebar covered most of the screen; below 768 px it is now a drawer opened from a menu button in the top bar, and it closes when you pick a page;
  - page padding is smaller on small screens.
- **Operational Planner:**
  - on phones the controls squeezed the roster to nothing; below 1024 px the page now flows normally and the roster scrolls sideways;
  - on desktop the title no longer wraps into four lines.
- **Date fields:**
  - in forms they were shorter than the inputs beside them; they now match, using the new DatePicker size `lg` (36 px);
  - clicking in a date field now opens the calendar; before, only the small calendar icon did.
- **Worksite page:** the header no longer squeezes the job name and badges.
- **Worksites:** the header buttons and filters wrap instead of running off the screen, and the search box keeps a usable width.
- **Settings:** the "As of" date no longer overflows on phones.
- **Padding:** Documents, Pending Visits, System and Worksites no longer add their own padding on top of the page's.
- **Dashboard:** sections no longer stretch to the tallest one in their row.
- **Dialog descriptions** are now a `div`. A `p` could not hold the Add Worksite step list, which was invalid HTML and logged a React warning.
- **Small fixes:**
  - the attendance detail's input hash wraps;
  - the payroll breakdown shows "AED 0.00", not "AED -0.00".

## [1.22.0] - 2026-11-25
### Added (owner decisions of 25 Nov 2026)
- **Base Planner templates become scheduled work** (ADR-032). From tomorrow to `roster_materialise_weeks` ahead (new company setting, default 4), each template produces real `scheduled_work` rows with `source = TEMPLATE`.
  - **When:** a daily worker job, saving a template, and approving leave (including leave imported as approved).
  - **Idempotent:** one row per employee, job item and date. Running twice in a day changes nothing, and runs never interleave (advisory lock).
  - **Manual work is never overwritten.** Only untouched rows (`TEMPLATE`, `ACTIVE`, version 1) follow a template change; anything changed in the Operational Planner, a cover or a reassignment is kept.
  - **Same rules as the Operational Planner:** weekly off and approved leave skipped (leave keeps its cover), template, item and worksite dates, inactive employees and items, budget-only staff types, PERMANENT/REMOTE rules; over the standard day is logged, not blocked; public holidays are scheduled (worked hours become OT2).
  - **Operational Planner on template rows:** removing a base worker cancels the TEMPLATE row in place, a cover marks it REASSIGNED, and restore/undo put it back. Planner edits now reach the phones (they did not before).
- **ABSENT at day close.** A new daily job (before pending visits) calculates every employee with scheduled work and no attendance events: **ABSENT**, the planned hours as missed hours, flag `NO_ATTENDANCE_EVENTS`, **pending review**. It shows in the attendance review, the dashboard and the approvals count. Not for approved leave, the weekly off, or no scheduled work.
- **Manual attendance times** (`POST /attendance/manual-times`; Admin, and Engineers for their crew chain), from the attendance drawer ("Enter times"). For a dead phone: first site entry and last site exit, optional accommodation departure and return, and a required reason. The day gets a new calculation version (flag `MANUAL_TIMES`, back to review); earlier versions are kept; audited. Refused for a future day or a payroll-locked day.
- **Payroll:** approved ABSENT days are deducted at basic / 208 (DEC-30). Absences still pending review are not deducted and appear as `PENDING_ABSENCE` issues ("n absences pending review" on the payroll page).
- **The master import reads the Leave sheet.** New optional `status` column (APPROVED by default, or PENDING). Validated like the Admin leave import (worker, leave type, dates), plus to ≥ from and no overlap with open leave or another row; re-importing the same leave is UNCHANGED. Approved leave takes the worker off the materialised roster and raises the usual cover alert.
### Fixed
- **Payroll deducted approved leave days twice.** The engine records an approved leave day's planned hours as shortfall, and payroll counted that shortfall as well as the leave itself: unpaid leave was deducted twice, and paid leave once, unless the run treated leave as paid. Found by the demo re-run, where October's draft for worker 2023 had 24 h of unpaid leave plus 26.1 h of shortfall. Payroll now never counts shortfall on an approved leave day; the leave lines decide (DEC-30).
- **Restoring a removed base worker** left the cancellation in place; it now restores the worker.
- **Coverage and roster** skipped public holidays for template workers and did not skip their weekly off; they now match the materialised rows.
- **Reset database** (Settings) clears the new manual-times table.
- **A planner scenario test had a fixed week** (23–29 Nov 2026) that turned into the past; it now uses a week after next.

## [1.21.0] - 2026-11-25
### Added (Batch 10 A: UI component layer, ADR-031)
- **`web/src/ui`, the app's building blocks** with stable props, built only on what is already installed (no new dependency):
  - Button and IconButton, Modal, ConfirmDialog (default and destructive);
  - toasts (success, info, warning, error) and AlertBanner;
  - DatePicker, DateRangePicker (with presets), Calendar (holiday and leave markers);
  - ScrollArea, TextField and TextArea, NumberField, Select, LookupSelect;
  - Tabs, Menu, Tooltip, Badge and CountBadge, EmptyState, Skeleton, PageHeader.
  
  Keyboard behaviour throughout: focus stays inside dialogs and returns to the opener, and the destructive confirm focuses Cancel. Calendar arrows, Page Up/Down and Home/End work, Tabs and Menu use arrow keys, and Escape closes popovers.
- **Dialogs and toasts as hooks:** `useDialogs().confirm/prompt` returns a promise, so `window.confirm` becomes one `await`. `useToast().error(err)` shows the server's message, and for a 422 lists each field (`ui/errors.ts` reads every error body shape the API sends).
- **Tokens in one file** (`ui/tokens.css`): colour, spacing, radius, type, shadow and layer variables, mapped to `fw-*` Tailwind names. The light theme is defined now; dark can follow by redefining the variables. The thin `.fw-scroll` scrollbar shows on hover or keyboard focus.
- **Dates:** ISO values and UTC arithmetic (no time-zone day shifts), "25 Nov 2026" display, day-first typing ("25/11/2026", "25 Nov 2026" or ISO), with min/max and a readable error.
- **`/dev/ui` gallery** (development builds only, not in the production bundle): every component and state.
- **UI rules check** (`pnpm run check:ui`, also part of `pnpm run lint`). It fails on a new `window.alert/confirm/prompt`, `<input type="date">`, hand-made `fixed inset-0` overlay, or import of a library the ui layer wraps (`clsx` and `tailwind-merge` outside `ui/cn.ts`; `react-dom` portals outside `ui/overlay.tsx`). The 157 existing violations in 34 files are listed in `web/scripts/ui-rules-baseline.json` for Batch 10 B to remove.
- **Web tests in CI:** `pnpm run test` now runs in the frontend job. A small TypeScript loader (`web/scripts/register-ts.mjs`, using the installed `typescript`) lets `node --test` run `.tsx` component tests. 93 new tests: components, dates, errors, toasts, keyboard, popover placement, the rules and the gallery. The 33 existing web tests now run in CI too.
### Fixed
- **Reassignment notice tests failed after local midnight.** The tests built their dates from the machine's day, while the 3-day notice rule counts from the site's day (`site_today()`). Between local and Dubai midnight, a "2 days' notice" request was really 3 days and was accepted. The tests now use the site clock.

## [1.20.0] - 2026-11-25
### Added (demo activity generator)
- **`tools/seed_demo_activity.py`** fills the demo import with activity from 1 Oct 2026 to yesterday, through the real pipeline. It never writes attendance, site visit, pending visit or payroll rows itself. In order:
  - Base Planner templates, then Operational Planner shifts (each validated first, 30 days ahead);
  - one `DEMO-<tally>` phone per worker through the mobile login, and consent;
  - each worker-day's phone events uploaded through the batch upload service, with the app clock at that evening;
  - the day close (attendance for every planned worker, then pending visits and reminders);
  - engineer 2901's approvals for days older than 7 days;
  - the October payroll draft, not approved.
  
  The planted scenarios P1–P12 come from `tools/demo_data/demo-data-generator-prompt.md`. Options: `--from`, `--to`, `--seed` (deterministic), `--dry-run`, `--reset-generated`. Refused for production and for a database not on this machine. The demo's three leave rows go through the Admin leave import, because the master import doesn't read the Leave sheet yet.
- **Runbook** `docs/runbooks/07-demo-data.md`: reset → import → generate → passwords → simulator.
### Fixed
- **Late arrival / early departure report:** it compared the UTC clock time of the first entry and last exit with the planned site times. In Dubai that meant nobody was ever late and everyone left about four hours early. It now converts to the employee's country time zone first.
- **Pending visits closed by a late upload (DEC-32):** day-close detection only runs for the day just closed, so a phone batch uploaded later recalculated the day but left its pending visits OPEN (and escalating). After recalculating, the event listener now closes the worker's OPEN pending visits for that day whose site has a counted visit (`VISIT_CONFIRMED_LATE`) and resolves their reminder alerts. It never opens new ones.
- **`tools/reset_database.py`** failed on the current schema: since 0017 the Admin has no employee row. It now runs the same reset as Settings > Reset database (shared `reset_to_bootstrap_state`) and refuses production.
- **Phone event upload uses the app clock** (`get_system_clock()`) for the 5-minute and 7-day checks and for `server_received_at`, like the rest of the backend. In production that is the system clock, so nothing changes there; a frozen clock can now replay a past day.

## [1.19.0] - 2026-11-24
### Changed (Batch 9 step 2: quick wins)
Measured locally on the `fw_perf` dataset with the step 1 scripts: Operational Planner 80.8 s → 1.4 s, Base Planner 18.7 s → 0.69 s, Dashboard 12.2 s → 0.25 s, and no page over 1 s cold apart from the Operational Planner. The "After step 2" columns in `docs/reviews/performance-baseline-2026-11.md` have the details; the raw results are in `docs/reviews/perf-2026-11/after-step2/`.
- **Approvals badge from a count.** New `GET /approvals/counts` (Admin, Engineer, Superintendent): pending leave, reassignments and attendance rows from count queries, with the inbox's scope rules, and nothing written. The top-bar badge (still polled every 30 s) and the Dashboard use it; before, they loaded the whole inbox (9.8 MB in the measuring data) to read one number.
- **Approvals inbox paged.** `GET /approvals` takes `type` (`leave`, `reassignments`, `attendance`), `limit` (1–200, default 50) and `offset`, and returns `totals` per type for the selected status. Without `type` it returns the first page of each list (the old shape). The Approvals page fetches only the open tab, 50 rows at a time, with Prev/Next. The "All history" status now really asks for all statuses (it fell back to pending before). Attendance rows no longer load their calculation twice.
- **Pending reassignments whose start date has passed** are left out of the pending list, its total and the badge, so the three agree. They were already shown as expired when the list was read.
- **Occurrences are no longer loaded with job items** (`JobItem.occurrences` is loaded only where it's asked for). Every query that touched a worksite or job item used to load all their occurrences, 13 months ahead: the worksite list, destinations, both planners, the reports and the reassignment list. The worksite list also no longer loads items and supervisors it doesn't return.
- **New `GET /worksites/{id}/occurrences` and `GET /job-items/{id}/occurrences`** with a required `from_date`/`to_date` (at most 366 days). Each returns the occurrences whose window overlaps the range, plus a `summary` of the whole schedule (count, planned hours, first and last window, months, roles); 404 outside the user's scope. The worksite Schedule tab loads one month at a time, only when it's opened, and its month picker drives the calendar and the table. Its totals now cover the whole schedule; before, they counted only the first 500 occurrences.
- **`GET /occurrences` checks scope (DEC-57):** a worksite or job item outside the caller's scope is a 404, and without either filter only worksites in scope are listed. It had no scope check before.
- **Planners follow DEC-57.** Base Planner, Operational Planner coverage and `/schedule/coverage` show only the worksites in the user's scope; the Operational Planner roster shows the user's directory (own crew plus workers on their worksites). Admin sees everything, as before. Reassignment destinations still list all active worksites.
- **Planners read settings once per country** (budget-only roles and, in `/schedule/coverage`, public holidays) instead of once per worksite: 400 queries fewer per load. Coverage loads only the week's shifts of the items in view, and the month or quarter only for items that need it.
- **Staffing gaps run a fixed number of queries**, whatever the number of leave days or gaps (one query for existing covers instead of one per day and item).
- **Compressed responses:** gzip for responses of 1 KB or more when the client sends `Accept-Encoding: gzip` (level 6). Not for the live SSE stream, PDF or xlsx. The coverage response goes from 4.4 MB to 130 KB on the wire. Note for the mobile team in `docs/mobile-team-notes-2026-11-19.md` (no contract change).
- **The Dashboard makes its calls in parallel**; its previews ask for 4 pending leave and 4 pending reassignment requests, with the real counts in the headers.
- `tools/perf/measure_pages.py` also measures the worksite Schedule tab and the Approvals page.
### Removed
- `payroll/repository.get_worksites_and_items` (no callers).

## [1.18.0] - 2026-11-24
### Added (Batch 9 step 1: measuring, no speed fixes)
- **Request timing** (`fw/core/perf.py`, settings `PERF_TIMING_ENABLED`, `PERF_SLOW_QUERY_MS`): a `Server-Timing` header (app time, DB time and query count, most repeated statement) and a `request_timing` log line per request with the route template, status, duration, queries, DB time, repeats and slow statements (SQL text only, never values, never ids). Off by default; dev and staging only, ignored when `APP_ENV=production`. The live stream is not timed.
- **Scaled mock dataset** (`tools/perf/seed_perf_dataset.py`) in a separate local database `fw_perf`: 600 employees, 400 worksites, 1,500 job items, 339k occurrences, 238k scheduled work rows, about 41k attendance days, 426k phone events and an October payroll draft. Mock names and Tally IDs only; refuses any database not named `*_perf`, any non-local host and production.
- **Measuring scripts** (`tools/perf/measure_pages.py`, `measure_api.py`, `run_api.py`): Chromium page loads (cold and warm) with request counts, chain depth, bytes, slowest endpoint and time to usable; an endpoint replay with p50/p95 against docs/14. `--read-only` for deployed sites (only GETs and the login leave the client; refused without it for a non-local URL); host, region, network and start time recorded; credentials only from `FW_PERF_USER` / `FW_PERF_PASSWORD` and never written.
- **Baseline report** `docs/reviews/performance-baseline-2026-11.md` with the raw results in `docs/reviews/perf-2026-11/`, and runbook `docs/runbooks/06-performance-measurement.md`.
- Dev-only dependency: Python `playwright` 1.65.2 in a separate uv group `perf` (not installed by CI or the app).

## [1.17.0] - 2026-11-24
### Fixed
- **A payroll draft failed with a 500 when any employee had scheduled work in the month.** `generate_draft_run` built each record's job cost allocations while the record had no id yet, so `job_cost_allocations.payroll_record_id` was null. Every ACTIVE scheduled work row linked to an occurrence (all standing assignments) triggers it, so the demo's October payroll would have failed. The record gets its id up front. Present since phase 11; found while seeding the Batch 9 measuring dataset. Test: two worksites, 3 and 1 days of scheduled work, the cost is split 3:1 and adds up to the record's final staff cost.

## [1.16.0] - 2026-11-24
### Fixed
- **Payroll record breakdown showed Basic, Special Allowance, Fixed OT and Bonus as 0.00.** A run stored only `basic_salary` (nested under `snapshot.salary`) while the record read top-level keys, and the other components were not stored. A run now stores all six components (basic, special allowance, fixed OT, bonus, telephone, housing/transport) that add up to `salary_portion`, and the record returns them. Older runs fall back to the nested basic and then to the salary row the run used (`salary_id`), else the employee's row in effect at the end of the period. The record view shows all six (telephone and housing/transport are new) and no longer reads the snapshot itself.
- The payroll report read the same snapshot with wrong keys (`bonus_amount`, `housing_allowance`, basic falling back to `salary_portion`), and the provisions report read `provisions_breakdown` while runs store `settings.provisions`, so each provision was 0. Both now use the same reader.
- **Viewing a payroll run regenerated its 11 month-end reports** (files and DRAFT rows, even for an approved run): the run detail read published `PayrollRunCreated`. The event is now published once when a draft is created or re-run.
- The payroll run cards (Gross, Net, Employer Cost) read fields the API never returned and showed 0; they read the run's totals now.
- **Money shows the currency, never "$".** Payroll runs have `currency` (the country's `currency` setting, stored with the run; AED for AE, SAR for SA). One web formatter (`features/format/money.ts`) shows "AED 1,234.56" on the payroll screens (runs, records, record breakdown, revision lines, budget vs actual), salary structures, the employee salary cards and create form, worksite budgets (list, detail, planners) and the budget panels (job item checks, Add Worksite review, planned vs actual). The planner worksite rows carry `country` for this.
### Changed
- The worksite renewal reference is labelled **"Contract renewal no. (label only)"** with a tooltip that it does not select the salary revision (BR-JB-08), in the Add Worksite wizard, its review, the worksite page and the Worksites list.
- **Settings > Budget-Only Roles** takes its options from the staff type list (active values, `GET /lookups/staff_grade_description`) instead of the deprecated `/settings/staff-grades`, which mixed in values not in the list. A saved value not in the list (e.g. "QA/QC Engineer" from a settings import) is flagged "Not in the staff type list" with **Add to list** (Admin; near matches ask first) and **Remove**. Matching ignores case and spaces, like the list.
- `test_mobile_sync`'s base-planner test creates its own worksite and job item; it used the first active worksite left by other tests and failed when that one had no job item scheduled today.

## [1.15.0] - 2026-11-23
### Added
- **Batch 5.1 B: Add Worksite wizard** (handover 6.1 B; regression 5). Three steps: worksite, job items, review. Nothing is saved until "Create worksite", which sends one `POST /worksites` with `job_items[]` (0-50) and `supervisor_ids[]`; the worksite, its supervisors and its items (with occurrences and audit entries) are saved in one transaction or not at all.
  - Step 1: job number checked live (`GET /worksites/job-number-check`: format, duplicate, Outdoor/Indoor/Water feature), name, group and zone, customer type, country, contract dates, renewal reference, salary revision of that country, manual budget and an optional pick of active supervisors.
  - Step 2: one row per item with Add, Duplicate and Remove (codes A, B, … Z, AA), the same fields as the job item form and a checks panel per row: activities and hours per year, expected occurrences and eligible employees (red at 0) from `POST /job-items/validation-preview`, and man-hours and cost (Admin) from the budget preview. The break is shown as "from time rules".
  - Step 3: review with the contract labour budget (sum of the rows) next to the manual budget, and warnings (no boundary, no supervisor, 0 eligible employees, budget warnings).
  - A failed create returns to the step and row at fault: row errors carry `field: "job_items[N].<field>"` and `row`, schema errors `body.job_items.N.<field>`, a bad supervisor `field: "supervisor_ids"`.
  - After create the worksite page shows "Worksite created" with **Draw boundary now**.
- `JobItemFields` and `JobItemChecksPanel` are shared by the wizard rows and the job item modal, which now shows the server checks (eligible employees, expected occurrences) and suggests the next free sub-item code.
### Changed
- **Admin-only actions (DEC-61, owner decision 23 Nov 2026).** Only Admin creates worksites and employees, runs the Master Data Import (every `/imports` route, template included) and the boundary file import (`POST /boundaries/import`), adds groups and zones, and deactivates or reactivates anything: `is_active` on `PATCH /job-items/{id}` and `PATCH /accommodations/{id}` is now refused for other roles (403). The web hides the menu item, Import links (Worksites, Employees, Planner, Operational Planner), Add Worksite, Add Employee, the accommodation Activate/Deactivate button, the boundary file import button and group/zone "Other – add new…" from Engineers; the Imports page says "Admin only".
- Engineers edit and add job items, generate occurrences and assign or remove supervisors only on worksites in their DEC-57 scope (404 outside it); the role alone was checked before.
- `POST /worksites` with a malformed job number returns 422 `INVALID_JOB_NUMBER` instead of a 500.
### Removed
- The Engineer import paths: skipped salary sheets and money settings (`SHEET_ADMIN_ONLY`, `SETTING_ADMIN_ONLY`), the Engineer template, the preview filter and the commit/rollback role checks; `fw/rules/imports/access.py` is deleted. A test keeps the salary sheets Admin only by role.
- The Add Worksite form's inline job items, which were posted one by one after the worksite and whose failures were ignored.

## [1.14.0] - 2026-11-23
### Changed
- **Tests use their own database.** Tests ran against `fw_db`, the working database, which is how test rows got into local data and how the reset-database test wiped settings. `tests/conftest.py` now points the app and every test session at `fw_test` (or `FW_TEST_DATABASE`, which must end in `_test`), drops, recreates and migrates it at the start of every run, and refuses to run against any other database. CI's backend job now has a PostGIS service and runs the database tests it used to skip.
- **Managed lists, owner decision (DEC-60 and ADR-030 amended).**
  - Staff type and grade dropdowns are plain dropdowns: no "Other – add new…", no search. The record's current value stays selectable, marked "(not in list)" when it has left the list.
  - Staff types: only Admin adds, deactivates and reactivates them, in Settings > Managed Lists (`POST /lookups/staff_grade_description` is Admin-only).
  - Grade codes come only from salary revisions: the grade list is the base codes with a line in an active revision and follows the revisions (migration 0025, source `REVISION`). `POST`/`PATCH /lookups/grade_code` return `GRADE_FROM_REVISION_ONLY`. Screens refuse a grade with no line in an active revision (`UNKNOWN_GRADE_CODE`).
  - Imports: a grade on Employees or Job_Items with no line in an active revision, in the database or the same file, is an error with a hint. Grades are never added to a list by import (`GRADE_ADDED_TO_LIST` removed).
### Added
- **Groups and zones: "Other – add new…"** in the Add Worksite form and the worksite edit (Admin, Engineer). A group needs only its name and gets the next free 3-digit code; a zone needs code and name. Duplicate names and codes are refused, near names ask "Did you mean …?". New group codes in imports and the API must be 3 digits. The worksite edit can now change the group and zone.
### Removed
- The `NO_REVISION_LINE` warning, `GRADE_ADDED_TO_LIST`, and the Add Worksite group/zone fields that created the group or zone only when the worksite was saved.

## [1.13.0] - 2026-11-23
### Added
- **Batch 5.1 C: managed lists for staff types and grade codes (DEC-60, ADR-030).** Client meeting 19 Nov, item 2.
  - Table `lookup_values` (migration 0024), seeded from the former controlled list and the values already on employees, job items and revision lines.
  - `GET/POST /lookups/{list_key}` and `PATCH /lookups/{list_key}/{id}`: Admin and Engineer add values (duplicates refused ignoring case and spaces; near matches and aliases ask "Did you mean …?" and need "Add anyway"; grades must be base codes, with a warning when no active revision has a line); Admin deactivates; nothing is deleted; all audited.
  - `<LookupSelect>`: a searchable dropdown with "Other – add new…", used for staff type and grade in the job item form, Add Worksite rows, employee create and the employee profile edit. Settings has a Managed Lists tab; the budget-only checklist reads the staff type list.
### Changed
- Job items, employee create/update, grade change and profile details validate staff type and grade against the active lists (`INVALID_STAFF_GRADE_DESCRIPTION`, `UNKNOWN_GRADE_CODE`, `LOOKUP_VALUE_INACTIVE`, with hints). Employee create used to accept any staff type.
- Imports: an unknown staff type is now an **error** with a hint (Job_Items used to warn and save it); aliases now also resolve on the Employees sheet (they failed as `INVALID_ENUM`); a new valid grade code is a warning (`GRADE_ADDED_TO_LIST`) and joins the list on commit. The downloaded template's Lists sheet carries the current lists.
- "Reset database" clears the lists and re-seeds the staff types.
- `GET /grades` and `GET /settings/staff-grades` return the managed lists (deprecated).
- The employee page shows an Engineer's staff type read-only, like Supervisor and Superintendent (the server already refused the change).
### Removed
- The hard-coded staff type list (`CONTROLLED_SGDS`, `CONTROLLED_STAFF_GRADE_DESCRIPTIONS`); it is only the seed now (`SEED_STAFF_TYPES`).

## [1.12.0] - 2026-11-23
### Added
- **Batch 5.4: job budget and man-hours (DEC-59, ADR-029).** One pure rule (`fw.rules.jobs.budget`) gives activities/year, man-hours and cost per job item; the new `budget` module loads everything in bulk.
  - Job item responses carry `budget` (activities/year, hours and, for Admin, rate and cost in the current contract year); worksite detail carries `budget_totals`.
  - `POST /worksites/{id}/job-items/budget-preview` and `POST /job-items/budget-preview`: live figures for an unsaved item (nothing saved). The job item form and the Add Worksite rows show them while typing.
  - `GET /worksites/{id}/planned-vs-actual`: per item and per month, hours for every role that can see the worksite, money for Admin. The worksite page has a Planned vs actual section with a date range; the job items table has activities/year, annual hours, annual cost (Admin) and a totals row.
  - `salary_revision_lines.telephone_allowance` and `housing_transport_allowance` (migration 0023, default 0), with optional import columns after `notes`.
### Changed
- **Planned figures change.** Fortnightly items were counted twice (the budget ignored `period_interval`); items now count only inside their own dates and the worksite contract dates; hours are pro-rated by day instead of "days since start / 365, capped at 1".
- **Hourly rate** = (salary portion + the revision line's own provisions + gratuity + leave salary) x (1 + `hr_overhead_rate`) / `standard_ot_divisor_hours`, built with payroll's formulas; no hard-coded 1.05 or 208 (`SETTING_MISSING`). Revision detail `planned_hourly_cost` uses the same rule. Where a grade's revision provisions differ from the payroll settings, planned vs actual says so (`PROVISIONS_DIFFER_FROM_PAYROLL`).
- `GET /payroll/budget-vs-actual` moved to the budget module (same path, Admin only); it takes `from`/`to` (default: each worksite's contract year), returns items and months, and `prorated_budget` is now the planned cost for the period. Actual hours: site visits on approved days; actual cost: approved payroll allocations split over items by approved hours; budget-only staff: actual = planned. The Payroll Budget tab and the Job Costing report use it.
### Fixed
- Project Attendance Summary counts actual man-hours only on approved days, and no longer assumes 8 hours for a scheduled entry.
### Removed
- `calculate_revision_planned_hourly_cost` (with its 1.05/208 defaults) and the old budget loop in `PayrollService`.

## [1.11.0] - 2026-11-23
### Changed
- **Batch 5.3b: grade codes are stored as the base code everywhere (DEC-58, ADR-028).** Revision lines, job items and employees hold `G3C`; revisions show `G3C-2026` through the new `salary_revisions.suffix_label` (default: year). Input accepts `-YYYY`, `-R<n>` and `G5-C`; anything else (e.g. `G3C26`) is rejected with `INVALID_GRADE_CODE` instead of being guessed. Migration 0022 strips existing suffixes (stops on duplicates).
- **Payroll provisions now follow settings.** Payroll runs and salary structures read the seeded setting names (`provision_*`, `standard_ot_divisor_hours`) instead of names that never existed, so provisions are 842 (132+65+30+550+65) instead of the hard-coded 550. **Existing draft runs will change when recalculated.** Approved runs are unchanged. No money setting has a fallback any more: a missing one stops with 422 `SETTING_MISSING`.
- **Admin only (DEC-47):** payroll runs, run detail, issues and records, salary revision detail and its template export. The worker's own payslip (`/mobile/me/payroll`, `/payroll/my-records`) is unchanged.
- Engineers' imports skip the salary sheets (`SHEET_ADMIN_ONLY`) and money/rate settings and `default_password` in Company_Settings (`SETTING_ADMIN_ONLY`) without storing their values; their template leaves them out; they cannot commit or roll back a batch that writes such data.
- Site-local dates for the budget, salary structures and salary/revision defaults.
- "Reset database" now re-seeds the default company settings (the migration 0003 values), so payroll works straight after a reset without reimporting Company_Settings.
### Fixed
- Budget no longer prices unknown grades at 10.00/hour: such job items are left out of the totals and listed as `MISSING_GRADE_RATE` warnings (shown on the Budget tab).
- Editing or deleting a future salary row re-copies the amounts of later CREW_BREAK rows; CREW_BREAK rows cannot be edited or deleted directly (`CREW_BREAK_ROW_LOCKED`); the audit keeps the full row. Past and current rows stay locked.
- profile-details: grade validated; Staff Grade Description must be on the controlled list and is locked for Supervisors, Superintendents and Engineers (meeting 19 Nov); a future `effective_from` is rejected (`FUTURE_PROFILE_CHANGE_NOT_SUPPORTED`); `actor_role` is stored.
- Grade dropdowns (job items, employees, employee detail, Add Worksite) now list every grade in use (G8–G25 included) from `GET /grades`; the Add Worksite form no longer pre-fills "Gardener Helper"/`G3C`.
### Added
- `GET /grades`, `employee_attribute_history.actor_role`, budget `warnings[]`/`missing_rate_hours`, revision `display_grade_code`.
- Tests: grade parsing, budget warnings, CREW_BREAK resync and locks, Admin-only salary data and payroll, Engineer import skipping, profile-details, `SETTING_MISSING`, worker mobile payslip still available.
### Removed
- `tools/demo_data/antigravity-demo-data-generator-prompt.md` (replaced by `demo-data-generator-prompt.md`).

## [1.10.0] - 2026-11-20
### Fixed
- **Batch 5.3a: dashboard cards always showed 0.** The web read field names `/dashboard/summary` does not return. A typed mapper (`web/src/features/dashboard/summary.ts`, with tests) now reads the API's fields; no API field was renamed.
### Added
- `/dashboard/summary` returns `pending_visits_escalated_count` (open visits at least `pending_visit_escalation_days` past due; additive, web only). The pending-visits card shows it as the escalated badge.
- Backend tests: non-zero dashboard counts (`test_dashboard_summary.py`) and the demo workbook previewing with 0 errors (`test_demo_import_preview.py`).
- Mock demo data committed in `tools/demo_data/` (workbook, assignments, 5 route files, generator prompt). `.gitignore` keeps `docs/reference/client-files/` ignored.
### Security
- Personal-data scrub: real client names and Tally IDs in tests, seeds, demo scripts, docs, the mobile proxy and the import template examples replaced with the demo's mock people (2001-2024, 2701-2704, 2801-2802, 2901-2902). Git history is not rewritten.
### Removed
- `tools/demo_data/handover-2026-11-19.md` (an outdated copy of the handover).

## [1.9.1] - 2026-11-20
### Documentation
- Rebased on main after PR #25; handover status and queue updated (Batch 5.3 split into 5.3a and 5.3b; Batch 9 note on caching `AccessScope`).
- Added `docs/handover-addendum-batches-8-10.md` (Batches 8, 9 and 10).
- Handover updated with section 0 (changes since 19 Nov, owner decisions of 20 Nov, DEC-57 rule, PR #23 regressions, new work queue); the handover's Batch 6 is renamed Batch 7.
- Added the post-merge review of PR #22/#23 (`docs/reviews/review-pr22-23-2026-11-20.md`), the 19 Nov audit, the mobile-team notes, the client meeting notes of 19 Nov and `CLAUDE.md`.
- Demo data built from client files (`tools/demo_data/` workbook, assignments, routes) is git-ignored (golden rule 8).

## [1.9.0] - 2026-11-20
### Fixed
- **Batch 5.2: DEC-57 worksite scope applied everywhere (ADR-027).** Non-admins no longer see an empty Worksites page once supervisors are assigned. Worksites, the planner job-item picker, Employees, Attendance, Live Map, Pending Visits, the dashboard and all 15 reports now use one scope service (`AccessScope`) and the same rule.
- Worksite detail and the worksite supervisor list had no scope check (any user could read any worksite by ID); they now return 404 outside scope.
- `/live/trail/{id}` and the employee DSAR export let a user with an empty scope through; both now refuse.
- Pending-visit explain/reschedule/close now check scope.
- Dashboard pending-approvals counts were not scoped and counted reassignments with a status that does not exist; both fixed.
### Added
- `Worksite_Supervisors` import sheet (`job_number`, `supervisor_tally_id`, `notes`; role must be SUPERVISOR; commits after Worksites and Employees; idempotent). Template regenerated.
- Admin "Assign supervisors from crews" review (`GET /worksites/supervisor-proposals`, `POST /worksites/supervisors/bulk-assign`), "Unassigned only" Worksites filter, and an unassigned-worksites dashboard warning.
- `GET /job-items/destinations`: reassignment destinations list every active worksite (no costs).
- `read_only` flag on employee, attendance, leave and reassignment responses; the web hides edit and approve controls for cross-crew workers, and the server refuses attendance decisions on them (`READ_ONLY_SCOPE`).
- Company setting `scope_site_worker_window_days` (default 31, PROPOSED_DEFAULT).
- Deactivating a supervisor or changing their role ends their worksite assignments (audited, automatic).

## [1.8.0] - 2026-11-20
### Added
- Operational Enhancements & Access Control Hardening (Batch 6):
  - Access Control & Financial Privacy (DEC-47, DEC-51):
    - Excel workbook imports and exports (`/worksites/export`, `/employees/export`, `/imports/*`) strictly restricted to `ADMIN` and `ENGINEER`.
    - Worksite budget amounts, planned labor costs, and pricing figures strictly restricted to `ADMIN`; masked as `null` for all other roles.
    - Salary structures table and salary history APIs restricted to `ADMIN` only (403 for non-admins).
  - Multi-Supervisor Worksite Scoping (DEC-57, ADR-026):
    - Migration `0020_worksite_supervisors.py`: Created `worksite_supervisors` table enabling multiple field supervisor assignments per worksite.
    - Added supervisor assignment management endpoints: `GET`, `POST /api/v1/worksites/{id}/supervisors`, and `DELETE /api/v1/worksites/{id}/supervisors/{supervisor_id}`.
    - Operational scoping: Field supervisors now see only their assigned worksites and workers assigned to their worksite's job items.
    - Web UI: Added "Assigned Field Supervisors" management card in `WorksiteDetail.tsx`.
  - Employee Profile Governance & Attribute History:
    - Migration `0021_employee_attribute_history.py`: Created `employee_attribute_history` table for immutable change auditing of designation, grade code, and driver status.
    - Added `PATCH /api/v1/employees/{id}/profile-details` and `GET /api/v1/employees/{id}/attribute-history`.
    - Controlled dropdowns for `staff_grade_description` and `grade_code` across employee creation and edit modals.
    - Role-locked designations for `SUPERVISOR`, `SUPERINTENDENT`, and `ENGINEER`.
    - Added confirmation prompt before modifying employee hierarchy reporting lines.
    - Added optional initial salary structure configuration inline during employee creation.
  - Salary Structures DEC-39 Cost Breakdown & Future Revision Governance:
    - Added column sorting across all headers in `SalaryStructures.tsx`.
    - Added full on-screen DEC-39 cost breakdown: Basic Salary, Allowances, Total Salary Portion, Gratuity `((Basic/365)*30)`, Leave Salary `(Basic/12)`, Monthly Provisions (sum of company settings provisions + Gratuity + Leave Salary), Total Staff Cost, HR Overhead (5%), and Final Cost.
    - Implemented `PATCH` and `DELETE /api/v1/employees/{id}/salary/{salary_id}` for editing and deleting future-dated salary revisions prior to activation (strictly guarded by `effective_from > site_today(country)` per DEC-06).
    - Revision grade line suffixing: revision lines append `"-{rev_code}"` with fallback base grade code matching in side-by-side diffs and template exports.
  - Worksite & Accommodation UX:
    - Worksite Excel export includes secondary `Job_Items` sheet tab.
    - Dynamic Group & Zone creation (`+ Add New...` / "__NEW__").
    - GPS "My Location" centering button on Polygon map editor.
    - PlaceSearch autocomplete integration on Accommodation boundary drawing.
    - Inline job items creation within the Add Worksite modal.
    - Accommodation Edit and Activate/Deactivate actions.
  - Documentation & ADRs:
    - Created `ADR-026` (`docs/decisions/026-worksite-scoping-salary-cost-transparency.md`).
    - Updated `docs/decisions/decision-register.md` (DEC-47, DEC-51, DEC-57) and `docs/07-data-model.md`.

## [1.7.3] - 2026-11-19
### Fixed
- Hotfix: Worksite Page Errors & Job Item Creation Validation:
  - Web UI:
    - Fixed 404 error on `Worksites.tsx` by updating endpoint `/api/v1/payroll/salary-revisions` to `/api/v1/salary-revisions`.
    - `JobItemModal`: Added required `start_date` input (defaulted to worksite start date or current date) and optional `end_date` input, sent on create and edit.
    - `JobItemModal`: Replaced planned grade text input with required `<select>` populated from active salary revision lines (with `G1A`..`G7C` fallback).
    - `JobItemModal`: Replaced staff grade description text input with required `<select>` strictly constrained to the 16 controlled items from the master import list without uncontrolled default values.
    - `JobItemModal`: Formatted 422 error details into readable `<field>: <message>` lines under the form instead of `[object Object]`.
    - Added unit test suite `JobItemModal.test.ts` verifying error parsing, payload generation, and controlled lists.
  - Backend:
    - Added `@field_validator("staff_grade_description")` on `JobItemBase` and `JobItemUpdate` enforcing membership in the controlled staff grade description list with descriptive error messages.
    - Added test coverage in `test_jobs_api.py` verifying 422 rejection for uncontrolled descriptions, missing start dates, and missing planned grade codes, along with successful creation.


## [1.7.0] - 2026-11-19
### Added
- Client Alignment & Audit Fixes (Batch 5):
  - OT2 Overtime Rule Alignment (DEC-01):
    - OT2 = all worked hours on a public holiday or on the worker's own weekly off day (`is_ot2_day = inputs.is_public_holiday or inputs.is_weekly_off`).
    - Unassigned non-off day = OT1 for all worked hours (`day_type = "UNASSIGNED"`).
    - Normal assigned day = OT1 for hours beyond standard hours.
    - Removed hardcoded Sunday check (`is_ot2_weekday`); if worker's `weekly_off_day` is not configured, does not default to Sunday and raises `NO_WEEKLY_OFF_DAY` flag instead.
  - Background Jobs Scheduler (`fw/worker.py`):
    - Production async scheduler executing periodic watchdogs (`check_no_activity` & `check_stale_devices` every 15 minutes), daily pending visit detection & reminders (per site local date), daily document expiry checks, retention purge (>60d sync changes, >6mo notifications), and yearly archiving per DEC-38.
    - Removed lazy document expiry check and global variable from `notifications/service.py`.
    - Idempotent execution, structured start/complete logging, and admin `JOB_FAILURE` alert creation on error.
  - Multi-Process Safety & Scaling:
    - Database Migration `0019_stream_tickets.py`: Created `stream_tickets` table with 30s TTL and single-use atomic consumption for SSE authentication across multiple web worker processes.
    - `LivePositionBroadcaster`: Added PostgreSQL `LISTEN live_positions` channel consumer that fans out live position updates to local SSE subscribers across processes with duplicate suppression.
  - Site-Local Date & Clock:
    - Added `site_today(country)` and `site_now(country)` in `fw/core/clock.py` resolving country timezone from settings.
    - Replaced all raw `date.today()` calls and hardcoded `ZoneInfo("Asia/Dubai")` usages.
  - Attendance & Payroll Resilience:
    - Removed blanket exception swallows in attendance calculation; missing salary structures now explicitly flag `NO_SALARY_STRUCTURE`.
    - Month-end report generation executes in a separate transaction post-commit, creating `MONTH_END_REPORTS_FAILED` alerts without rolling back approved payroll runs.
  - Web UI & API Route Consolidation:
    - Fixed salary revisions API endpoint URL in `WorksiteDetail.tsx` (`/api/v1/salary-revisions`).
    - Handled silent/empty catch blocks across `WorksiteDetail.tsx`, `Attendance.tsx`, `AuthContext.tsx`, `Shell.tsx`, `BasePlanner.tsx`, `OperationalPlanner.tsx`, and `SalaryStructures.tsx` with error states and logging.
    - Consolidated duplicate device revocation routes onto `POST /api/v1/devices/{device_id}/revoke` and `/reset` with `REVOKE_DEVICE` audit logging; removed orphaned `api/devices.py`.
  - Documentation & ADRs:
    - Created `ADR-025` (`docs/decisions/025-batch5-audit-fixes.md`).
    - Updated `docs/03-business-rules.md`, `docs/05-attendance-engine.md`, `docs/06-payroll-and-cost.md`, `docs/12-reports.md`, `docs/decisions/decision-register.md`, and added clarification notes in `docs/reference/field_workforce_system_requirements.md`.

## [1.6.0] - 2026-11-19
### Added
- Client Alignment (Batch 4): Breaks, Fixed Crew Structure, Payroll Formula Text, and Governance:
  - Database Migration `0018_reporting_lines_active.py`:
    - Added `is_active` (boolean, default True, indexed), `deactivated_at`, and `deactivated_by` to `employee_reporting_lines`.
    - Converted unique constraint `uq_employee_manager_relationship` to partial index `uq_employee_manager_relationship_active` filtering `WHERE is_active = true`.
    - Replaced index `ix_unique_single_supervisor` with partial unique index filtering `WHERE relationship = 'SUPERVISOR' AND is_active = true`.
    - Added `change_source` column to `employee_salary` (nullable varchar(50)) to distinguish crew break propagation updates from formal salary revisions.
  - Break Time: One Source of Truth (DEC-03, DEC-41):
    - Attendance Engine break priority: Worker salary structure (`employee_salary.break_minutes` if > 0) -> Seasonal/Effective `TimeRule.break_minutes` -> Company Default (`default_break_minutes`).
    - Removed hardcoded "or 30" fallback; company default setting is now the definitive calculation fallback.
    - Job-item `break_override_minutes` is strictly display reference and never affects calculation (`DailyCalculationInputs.first_site_break_override` remains unused).
    - Daily calculation result and explanations reflect definitive `break_source`: `SALARY_STRUCTURE` / `TIME_RULE` / `COMPANY_DEFAULT`.
    - Setting or updating `break_override_minutes` on a supervisor propagates to all linked active crew members in `employee_salary` with effective dating (`change_source = 'CREW_BREAK'`).
    - Propagation is strictly idempotent, updates future-dated salary rows, updates same-effective-date rows in-place (preserving non-crew change sources), never invents baseline salary rows for workers without prior salary history, and rejects locked payroll periods with `HTTP 422 PAYROLL_PERIOD_LOCKED`; retroactively recalculates unlocked attendance for dates prior to today; newly linked workers inherit supervisor's crew break upon assignment.
    - Master Data Import pipeline commits `Employee_Salary` before applying idempotent crew-break propagation, defaulting new salary structures to the supervisor's crew break when omitted. Re-importing workers with a changed supervisor issues an `UPDATED` preview action and automatically soft-deactivates the former active supervisor link upon commit.
    - Web UI salary history (Employee Detail & Payroll Salary Structures drawer) labels `CREW_BREAK` updates with a dedicated "Break change" badge with no false monetary difference.
  - Fixed Crew Structure & Governance (DEC-10, ADR-024):
    - Enforced fixed crew topology: Workers have exactly 1 supervisor (manager must have role `SUPERVISOR`); Superintendents and Engineers attach ONLY to Supervisors; direct `WORKER -> SUPERINTENDENT/ENGINEER` links are forbidden.
    - Added pure validation rules in `fw.rules.hierarchy`: `WORKER_DIRECT_LINK_NOT_ALLOWED`, `SUPERVISOR_LINK_ROLE_MISMATCH`, `INVALID_LINK_SUBJECT` (rejects supervisor linking to a supervisor, or superintendent/engineer link to a non-supervisor), `HIERARCHY_ROLE_MISMATCH`, and `HIERARCHY_CYCLE`.
    - Enforced validations in `OrgService.add_reporting_line` and Master Data Import pipeline preview (surfaced as blocking preview ERRORs, not crashes).
    - Transitive scope & approval inheritance: Workers inherit supervisor's superintendents and engineers for transitive scope (`compute_transitive_scope`), approval routing (leaves, reassignments, attendance reviews), live map, and reporting.
    - Soft deactivation & auditability: `OrgService.remove_reporting_line` and hierarchy editor soft-deactivate links (`is_active = False`) preserving complete history. All operational queries across attendance, scheduling, sync, live map, and reports filter `is_active = true`.
    - Hierarchy Violations Audit & Remediation Tooling: Admin endpoint `GET /api/v1/employees/hierarchy-violations` lists non-conforming legacy links with `can_move_to_supervisor` indicators, `GET /api/v1/employees/hierarchy-violations/export` exports violation roster to Excel, `POST /api/v1/employees/hierarchy-violations/{id}/move-to-supervisor` safely attaches the manager to the worker's supervisor before deactivating the direct link, and `POST /api/v1/employees/hierarchy-violations/{id}/deactivate` soft-deactivates the link.
    - Frontend Web UI: Employee Detail Hierarchy editor restricts worker manager candidates strictly to `SUPERVISOR`, hides direct supt/eng inputs on worker profiles, displays inherited leadership read-only with an `(inherited via supervisor)` badge, restricts supt/eng linking only to supervisor profiles, and provides an interactive "Hierarchy Audit & Violations" modal with live resolution actions and Excel download.
  - Payroll Formula Text Alignment:
    - Corrected formula descriptions across Web UI labels/guides (`web/src/routes/Payroll.tsx`), documentation (`docs/06-payroll-and-cost.md`, `docs/modules/payroll.md`, `docs/decisions/020-month-end-payroll-and-dynamic-budget.md`), and historical changelog entries:
      - Gratuity formula: `basic / 365 * 30` (or 21 days for < 5 years service).
      - Leave salary formula: `basic / 12` (or pro-rated basic / 30 * days).
    - Pinned exact calculation test in `backend/tests/test_payroll_rules.py` (Basic 1,100 -> Gratuity 90.41, Leave Salary 91.67). `fw.rules.payroll.formulas.py` logic remained untouched.
  - Decision Register & Documentation Updates:
    - Updated `docs/decisions/decision-register.md` with client confirmations (dated 19 Nov 2026): DEC-01 (OT1/OT2 definitions), DEC-03/DEC-41 (break precedence), DEC-10 (fixed crew hierarchy), DEC-30 (missed-hours deductions remain), DEC-47 (salary reports restricted to Admin), DEC-49 (drivers measured camp-to-camp minus break).
    - Status updates: DEC-38 & DEC-56 set to `HUMAN` ("implemented; awaiting client/counsel review"); DEC-44 set to `DROPPED` ("omitted by client in later meetings").
    - Phase 10 status updated to `dropped (client omitted transport)` in `docs/phases/README.md`.
    - Report inventory aligned from 16 to 15 reports across `docs/12-reports.md` and `docs/README.md` (`driver-run-sheet` dropped with transport).
    - Regenerated master bulk import template `FieldWorkerTracker_Import_Template_v1.0.xlsx` with updated reporting instructions and validations.

- System Refinements & Lifecycle Controls (Batch 3):
  - Database Migration `0016_leave_cover_and_batches.py`: Added `leave_requests.cover_employee_id` (indexed), `reassignment_requests.batch_id` (indexed), `reassignment_requests.batch_note`, and `scheduled_work.is_weekly_off_cover`.
  - Single Standalone System Admin (`0017_single_standalone_admin.py`, ADR-023): Decoupled the single `ADMIN001` system administrator from the `employees` table (`users.employee_id` nullable strictly when `role = 'ADMIN'`), added PostgreSQL partial unique index `uq_users_single_admin` guaranteeing at most one Admin account, restricted `employees.role` strictly to operational roles (`WORKER`, `SUPERVISOR`, `SUPERINTENDENT`, `ENGINEER`), blocked `ADMIN` creation/promotion in APIs & Excel imports (`ADMIN_ROLE_RESERVED`), updated database reset/seeding and all tests to reuse `ADMIN001` via `UserService.get_or_create_system_admin`, and removed `Admin` from Employees UI filters.
  - Company Settings & Budget-Only Roles Alignment: Unified mobile & web default password resolution onto the single `default_password` setting (`SyncService.get_default_password`), fixed `alarm_lead_minutes` resolution in mobile day-plan sync, added `company_name` and `pending_visit_escalation_days` to the import registry, master template, and `docs/18-company-settings.md`. Resolved `GET /api/v1/settings/staff-grades` from the union of active `employees` and active `job_items`, intersected imported `budget_only_staff_types` against resolved workforce/job grades on import, and surfaced any orphaned saved budget-only roles as removable active chips on the Settings tab.
  - Role Permission Split (`SUPERINTENDENT` vs. `SUPERVISOR`): Granted `SUPERINTENDENT` direct edit permissions across Base Planner & Operational Planner and approval permissions for Leave Requests, Reassignments, Reassignment Batches, and Attendance Decisions; restricted `SUPERVISOR` strictly to view-only on Base Planner and request/draft-batch mode on Operational Planner.
  - Leave Auto-Cover & Bulk Cover: Added optional `cover_employee_id` to Leave Requests with weekly-off mismatch indicators; approving a leave auto-assigns the cover worker across all working days of the leave (never skipping their own weekly off day, instead tagging `is_weekly_off_cover = true` and rendering **`Weekly Off (Covering)`** badges in Operational Planner Coverage & Roster views). Added `POST /api/v1/leave-requests/{leave_id}/bulk-cover` and a **"Cover All Slots"** button on Leave Management to cover every remaining uncovered slot of an approved leave with one worker.
  - Supervisor Draft Reassignment Batches: Supervisors stage multiple operational shifts into a `localStorage`-persisted Draft Batch (`POST /api/v1/reassignment-requests/batch`); approvers (`ADMIN`, `ENGINEER`, `SUPERINTENDENT`) see grouped batch cards in Approvals Inbox with **Approve All** (`POST /api/v1/reassignment-batches/{batch_id}/approve`), **Reject All** (`POST /api/v1/reassignment-batches/{batch_id}/reject`), and individual per-line decisions.
  - `localStorage`-Backed Undo & Redo in Planning: Created reusable `web/src/hooks/usePlannerHistory.ts` (25-step cap, 24h TTL, `Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z`) and wired Undo/Redo into both `BasePlanner` (saved template snapshots) and `OperationalPlanner` (inverse shift API mutations for editors; instant draft stack undo/redo for Supervisors).
  - Tally ID Change & Previously-Used Guardrail: Added Admin-only `GET /api/v1/employees/check-tally-id` and `POST /api/v1/employees/{id}/change-tally-id` atomically updating `employees.tally_id` and linked `users.username` while preserving all UUID-linked history and logging `CHANGE_TALLY_ID` in `audit_logs`. Enforced a previously-used `tally_id` guardrail (`409 TALLY_ID_PREVIOUSLY_USED` unless `confirm_reuse=true`) on both Change Tally ID and Create Employee.
  - Admin-Only Deactivation & Option A Clean Reactivation: Added impact preview, password-verified (`verify_password`) + typed-confirmation (`DEACTIVATE`/`REACTIVATE`) endpoints with optional `effective_date` for Employees (`/employees/{id}/deactivation-impact|deactivate|reactivate`), Worksites (`/worksites/{id}/...`), and Job Items (`/job-items/{id}/...`). Deactivating an employee immediately disables web/mobile logins (`User.is_active = False` + revokes `UserSession`s), removes active roster entries, cancels future shifts (`WORKER_DEACTIVATED`), and surfaces **`Needs Cover (Worker Deactivated)`** gaps; deactivating a worksite/job item cancels future shifts & occurrences to immediately free assigned workers; Option A Clean Reactivation restores active visibility/login without restoring old schedules. Restricted visibility of deactivated Employees, Worksites, Job Items, and Accommodations strictly to `ADMIN` (`Active` / `Deactivated` / `All` filters).
  - Documentation: Authored `docs/19-tally-id-and-lifecycle-guide.md` and updated `docs/07-data-model.md` and `docs/README.md`.

- System Refinements & Patches (Batch 2):
  - Editable Employee Hierarchy (Admin-Only): Added interactive reporting-line editor to Employee Detail Hierarchy tab allowing Admin to add/replace a single direct Supervisor and add/remove multiple Superintendents and Engineers; non-admins remain read-only and Admin accounts (`ADMIN`/`ADMIN001`) are strictly excluded from hierarchy links.
  - Master Excel `boundary_polygon` Column: Added optional `boundary_polygon` column (GeoJSON Polygon or WKT `POLYGON((...))`) to both `Worksites` and `Accommodations` sheets in the master template, preview validator (`INVALID_POLYGON`), and atomic PostGIS commit pipeline (publishing boundary-changed sync events).
  - Selective Sheet Import: Added optional `sheets` filter parameter to `POST /api/v1/imports` and an Import Scope selector (*All Sheets in File* vs. *Specific Sheet(s)*) on the Master Data Import screen.
  - Database Reset Admin Password Verification: Updated `POST /api/v1/settings/reset-database` and the Settings Danger Zone modal to require both `RESET` confirmation text and verified current Admin password before clearing tables.
  - Paid Leave Payroll Run Option: Added `treat_leaves_as_paid` toggle when generating a Draft Payroll Run (`POST /api/v1/payroll/runs` and Payroll modal) so all approved leave hours can be paid without deduction when required, recorded in run/record snapshots for auditability.
  - Urgent Leave 3-Day Notice Exemption: Exempted `EMERGENCY` and `SICK` leave types from the 3-day advance notice requirement for all roles (`fw.rules.scheduling.leave.validate_leave_dates` and Leave Management UI).
  - Login Password Visibility Toggle: Added `Eye` / `EyeOff` password visibility toggle buttons to the Login page and Forced Password Change inputs.

### Changed
- Mobile Contract Documentation (`docs/09-mobile-sync-contract.md`, v1.1.1): Full alignment audit against implemented mobile APIs — documented `POST /api/v1/mobile/consent/withdraw`, corrected `GET /api/v1/mobile/me/payroll` (`WorkerMobilePayrollSlip`) response schema, added complete request/response JSON examples for every endpoint, documented server-side PostGIS verification verdicts and flags, clarified password strength rules and planned `/mobile/me/scorecard` status, added a complete HTTP error code matrix, and added 9 end-to-end operational scenarios.

### Added
- System-Wide Refinements and Patches:
  - Base Planner Sunday Quota Overflow & Target Styling Reset: When using "Fill Active Working Days", if a worker's weekly rest day falls within target days (e.g. Friday), automatically schedules Sunday to satisfy the required 6-day quota. Automatically disables cyan target styling on slot cells once planned quota has been reached.
  - Base Planner Monthly Week Selection Capping: Capped selectable weeks of the month in recurring monthly cadences to `occurrences_per_period` (e.g. 1 week for 1x/month, 2 weeks for 2x/month), disabling extra checkboxes and allowing 1-click week switching for single-visit cadences.
  - Approved Leave Cancellation Lockdown: Restricted leave cancellation strictly to `REQUESTED` leaves; attempts to cancel an `APPROVED` leave now return `HTTP 400 VALIDATION_ERROR` ("Approved leave cannot be cancelled once approved"), preserving coverage integrity and preventing orphaned shift gaps.
  - Multi-Tier Break Duration Hierarchy (One Source of Truth): Configured break minutes priority: worker salary structure (`employee_salary.break_minutes`) > seasonal/effective time rule > company default (`default_break_minutes`). Setting crew break on a supervisor propagates directly to linked crew members' salary structures (`employee_salary`). Job-item break override is strictly display reference and never affects calculation.
  - Operational Planner Public Holiday Skipping: Configured operational planner template slot expansion to skip statutory public holidays by default when generating daily shifts from master base blueprints.
  - Daily Dashboard Document Expiry Alerts: Added automatic daily document expiry scanning during alert retrieval (`check_document_expiry_alerts`) and integrated a dedicated Document Expiry Alert card with lead time and expiration countdown badges into the Operations Dashboard linking to `/documents`.
  - Multi-Page Interactive Sorting Controls: Added interactive sorting toggles across Employees (Name vs Tally ID), Worksites (Job Number vs Name), Base Planner (Job Number Asc/Desc), and Operational & Master Planner (Worksite Job Number Asc/Desc).
  - Mobile Payslips API: Added `GET /api/v1/mobile/me/payroll` with optional `period=YYYY-MM` filter, returning formatted payslips with earnings, deductions, currency, and period. Exported to `openapi-mobile.json`.
  - Voluntary Worker Password Change: Added `POST /api/v1/mobile/auth/change-password` allowing workers to update their passwords directly from the mobile app after validating their old password.
  - Mobile Proxy Enhancements: Added Payslips card on Worker Profile tab, added Change Password interactive modal on Profile tab, and fixed CAMP geofence event emission to cleanly report `ENTRY` and `EXIT` for accommodation camps.
  - Dedicated Employee Password Reset: Added `POST /api/v1/employees/{employee_id}/reset-password` endpoint that auto-provisions a `User` record if one does not already exist, resets to company default password, and clears lockouts.
  - Employee Phone & Email Persistence: Fixed bulk import pipeline to persist `phone` and `email` to database, and updated Employee Detail view to render both contact fields with editing permissions for Admin and Engineer roles.
  - Human-Readable Audit Trail: Enriched audit trail diffs on Employee Detail page with human-readable labels for UUIDs (`actor_name`, `entity_label`, friendly field key formatting).
  - Planned Attendance Schedule Fallback: In attendance daily calculation, populated baseline 5-point schedule fallbacks from company settings (`default_accommodation_start`, `default_first_site_start`, `default_break_minutes`, `default_last_site_end`, `default_accommodation_end`) when no matching `TimeRule` specifies hours.
  - Budget-Only Staff Types Handling: Excluded budget-only positions (`budget_only_staff_types`) from `BasePlanner` and `OperationalPlanner` views. In `get_budget_vs_actual` and Job Costing reports, credited actual cost as equal to pro-rated planned cost so contract budgets account for budgeted roles without false variance skew.
  - Leave Request 3-Day Notice & Admin Bypass: Enforced 3-day advance notice rule across all user roles, with an explicit `bypass_notice` confirmation checkbox for administrators.
  - Salary Revision Precedence & Worksites Filter: Implemented resolution precedence (Worksite `salary_revision_code` > Company Setting `default_salary_revision_code` > latest active revision). Exposed `salary_revision_code` in worksite CRUD APIs, added salary revision filter toolbar to Worksites view, and enabled editing in Worksite Detail.
  - Company Settings Pre-fill & Documentation: Pre-filled all company settings catalog defaults in the bulk import template (`Company_Settings` sheet) and authored comprehensive reference documentation `docs/18-company-settings.md`.
  - Budget-Only Roles Config & Persistence: Fixed `get_unique_staff_grades` to retrieve only real active employee staff grades from workforce records, eliminating phantom roles from appearing when no matching workforce exists. Fixed array/JSON-string parsing and case-insensitive matching in Settings tab, and granted Engineers role permission to update settings.
  - Staff Grade Filter on Employees Page: Enriched the Employees view filter dropdown to include all unique workforce staff grade descriptions alongside system roles, with seamless support across both server-side query params and client-side hierarchy tree filtering.
  - Cross-Role Planner Candidate Recommendations & Budget-Only Worker Exclusion: Strictly excluded budget-only workers from candidate recommendations across Base Planner, Operational Planner, and AssignModal. Added `all_roles` query parameter to recommendation endpoints and interactive `[ ] Show all workforce roles` checkbox toggles across `AssignModal`, `OperationalPlanner`, and `BasePlanner` to allow cross-grade candidate visibility when needed.

### Added
- PHASE-13 (Hardening, Archive, Backup, Privacy and Go-Live):
  - Database Migration `0014_archive_and_retention.py`:
    - Created `archive_records` table (`id`, `year`, `file_name`, `file_path`, `file_size_bytes`, `sha256_checksum`, `encryption_algo`, `record_count`, `status`, `archived_at`, `verified_at`, `purged_at`, `purged_record_count`, `details`).
    - Added `consent_status`, `consent_withdrawn_at`, `anonymised_at` to `employees`.
    - Added `status`, `withdrawn_at`, `withdrawal_reason` to `consent_records`, altered `device_id` to nullable.
  - Yearly Archive Engine (`fw.modules.archive`):
    - Export, AES-256-GCM encryption with 96-bit nonce and 16-byte authentication tag (PyCA `cryptography`), SHA-256 checksum computation, downloadable `.enc` package, verified sample decryption, and transactional purge using `SET LOCAL fwt.bypass_immutability = 'on'`.
    - Purges historical raw `mobile_event_logs`, `site_visits`, and `tracking_gaps` for the archived calendar year while preserving daily attendance records and payroll snapshots for 7 years.
    - Endpoints: `GET /api/v1/admin/archives`, `POST /api/v1/admin/archives`, `GET /api/v1/admin/archives/{year}/download`, `POST /api/v1/admin/archives/{year}/verify`, `POST /api/v1/admin/archives/{year}/purge`.
  - Statutory Data Retention & Privacy Controls:
    - Purge endpoint `POST /api/v1/admin/retention/purge`: purges transient `sync_changes` older than 60 days and resolved notifications older than 6 months.
    - Terminated worker anonymisation endpoint `POST /api/v1/admin/retention/anonymise`: anonymises inactive employees terminated > 2 years per UAE labour law while retaining hours and payroll history for audit.
    - Worker Tracking Consent Withdrawal: mobile endpoint `POST /api/v1/mobile/consent/withdraw` and admin endpoint `POST /api/v1/employees/{id}/withdraw-consent`. Immediate rejection (`HTTP 403 CONSENT_WITHDRAWN`) of subsequent location batches; emits `WorkerConsentWithdrawn` domain event creating Admin alert.
    - Employee Data Subject Access Request (DSAR): `GET /api/v1/employees/{id}/export-dsar` generates a multi-sheet Excel package (Profile, Consent History, Documents, Attendance Summary, Payroll Slips).
  - Web UI Features:
    - Archive Viewer & Retention Management in Admin Settings (`web/src/features/admin/ArchiveSettings.tsx`, integrated into `web/src/routes/Settings.tsx`).
    - Export & Import action buttons on Employees page (`/api/v1/employees/export`, Link to `/imports`), Worksites page (`/api/v1/worksites/export`, Link to `/imports`), and Planner pages (Roster export, Link to `/imports`).
    - Employee Detail DSAR Export button, Consent Status badge, and administrative Consent Withdrawal button.
  - Disaster Recovery & Performance Benchmarks:
    - Automated restore drill tool `tools/backup_restore_drill.py`: creates backup dump, restores to scratch database, validates data parity across 9 tables, checks PostGIS geometry validity (`ST_IsValid`), and measures RTO against the 4-hour SLA (achieved 4.49s). Full record saved in `docs/runbooks/restore_drill_record.json`.
    - 300-worker performance load test `tools/load_test.py`: verified all non-functional requirements in `docs/14-nonfunctional.md` (Sync changes pull: 94.8ms < 300ms p95; List endpoints: 227.9ms < 300ms p95; Week view roster: 1104.1ms < 1500ms p95; Event batch ingest: 455.1ms < 500ms p95).
    - Spatial point-in-polygon batch optimization in `EventEnrichmentService` using in-memory Shapely geometries.
    - Standalone air-gapped archive decryptor `tools/decrypt_archive.py` supporting CLI verification, key generation, and decryption of AES-256-GCM packages without a database connection.
    - Automated semver versioning engine `tools/version.py`: manages synchronized versions across `version.json`, `web/src/version.ts`, `web/package.json`, and `backend/pyproject.toml`, logged in `docs/system-versioning.md`, with an automatic git `pre-commit` hook.
  - Production Deployment & Reverse Proxy:
    - Dual reverse proxy support for sovereign deployments:
      - Default: Caddy (`infra/caddy/Caddyfile`) with automatic Let's Encrypt TLS.
      - Alternative: Nginx (`infra/nginx/nginx.conf`) with TLS 1.3, HSTS, CSP, SSE streaming optimizations (`proxy_buffering off;`), 12MB client upload limit for Excel workbooks, and Docker Compose `--profile nginx`.
    - Production compose manifests at repository root `docker-compose.prod.yml` and `infra/docker-compose.prod.yml`.
  - Operational Runbooks (`docs/runbooks/`):
    - `01-production-deployment.md`: Azure UAE North topology, secrets management, rolling zero-downtime deployment, health probes, and rollback procedures.
    - `02-backup-and-restore-drill.md`: Point-in-time recovery policy, quarterly drill procedure, and recorded pre-go-live drill result.
    - `03-incident-breach-response.md`: 72-hour SDAIA and UAE Data Office breach notification protocols, severity classification, containment steps.
    - `04-sync-failure-recovery.md`: Mobile sync gap recovery, cursor drift diagnostics, and forced snapshot resync.
    - `05-admin-operations-guide.md`: Operating guide for yearly archive, retention purge, DSAR exports, and consent withdrawal.
  - Legal & Architectural Documentation:
    - Assigned operational role owners and statuses for all 10 human actions in `docs/legal/01-human-actions.md`.
    - Updated Decision Register (`DEC-38`, `DEC-55`, `DEC-56`).
    - Architecture Decision Record `docs/decisions/022-archive-retention-and-hardening.md` (ADR-022).

- PHASE-12 (Reports and the Generated Reports section):
  - Database Migration `0013_reports_history.py`:
    - Created `generated_reports` table (`report_key`, `country`, `period_start`, `period_end`, `kind`, `params`, `file_name`, `file_ref`, `version_no`, `status`, `sha256`, `file_size_bytes`, `visible_roles`, `generated_by`, `generated_at`).
    - Created `report_exports` table (`report_key`, `format`, `status`, `filters`, `requested_by_user_id`, `file_ref`, `file_name`, `file_size_bytes`, `sha256`, `error_message`, `created_at`, `completed_at`).
  - Storage Adapter (`fw.adapters.storage`):
    - Pluggable `FileStoragePort` protocol and `LocalStorageAdapter` implementing secure relative path validation, parent directory auto-creation, SHA-256 digest computation, and local streaming.
  - Reports Core & Registry (`fw.modules.reports`):
    - Comprehensive `REPORTS_REGISTRY` managing 15 active reports (`daily-attendance`, `monthly-attendance`, `employee-movement`, `site-visits`, `employee-utilization`, `transportation-time`, `late-early-departure`, `project-attendance-summary`, `pending-visits`, `staffing-gaps`, `document-expiry`, `weekly-roster`, `payroll`, `provisions-staff-cost`, `job-costing`; `driver-run-sheet` omitted as transport is inactive).
    - Formatters:
      - Excel (`fw.modules.reports.formatters.excel`): Single header row, formatted ISO dates, typed numerics/currencies, no merged data cells, column width auto-fit, and a secondary `Filters` sheet capturing execution parameters.
      - CSV (`fw.modules.reports.formatters.csv_formatter`): RFC 4180 compliant CSV stream.
      - PDF (`fw.modules.reports.formatters.pdf_formatter`): Pure-Python landscape tabular PDF 1.4 formatter for daily attendance and payroll sheets.
    - Handlers for all 15 reports implementing business rules, time calculations, planned vs actual comparisons, variations, and transitive scope filtering.
    - Role Scoping & Confidentiality: `payroll`, `provisions-staff-cost`, and `job-costing` strictly ADMIN only (403 Forbidden for Engineers, Superintendents, and Supervisors).
    - Asynchronous export job runner: `POST /api/v1/reports/{key}/export` dispatches background jobs; status polled via `GET /api/v1/exports/{id}`; files downloaded via `GET /api/v1/exports/{id}/download`.
    - Month-end automatic report generation: Automatically generates 11 reports for each active country upon draft payroll run creation (`PayrollRunCreated`) and final approval (`PayrollRunApproved`).
    - File naming convention (DEC-46): `<Company>_<Report>_<Country>_<Period>_generated-<datetime>.xlsx`, suffixed with `_APPROVED` for approved runs.
    - Immutable archive: Generated reports cannot be mutated; re-downloading (`GET /api/v1/generated-reports/{id}/download`) returns the exact file with identical byte length and SHA-256 checksum.
    - Notifications: Emits in-app notifications to Admins and Engineers upon month-end draft and approved package readiness.
  - Web UI Features:
    - Reports API client (`web/src/features/reports/api.ts`).
    - Reports Hub (`web/src/features/reports/ReportsHub.tsx`): Interactive catalog browser, category filtering, typed dynamic filter toolbar (dates, year, month, country, worksite, supervisor), results preview table, and export action buttons with real-time job status polling.
    - Generated Reports archive (`web/src/features/reports/GeneratedReports.tsx`): Filterable archive table (country, status, kind, period, search), status chips (`DRAFT` / `APPROVED`), version badges, visible role pills, file sizes, and one-click direct re-download.
    - Top tab navigation in `web/src/routes/Reports.tsx` seamlessly switching between Reports Hub and Archive, with `/reports/generated` route in `router.tsx` and sidebar link in `Shell.tsx`.
  - Architecture & Verification:
    - ADR-021 (`docs/decisions/021-reports-registry-history-and-visibility.md`).
    - Comprehensive integration tests in `backend/tests/test_reports_api.py` covering catalog role isolation, 403 enforcement, daily calculations, openpyxl inspection of generated Excel files, PDF headers, month-end automatic generation lifecycle, and re-download byte identity.
    - All 173 backend tests passing; import-linter and pyright passing with 0 errors; frontend build verified.

- PHASE-11 (Month-end Payroll, Salary Revisions, and Job Budget):
  - Pure Payroll Rules (`fw.rules.payroll`):
    - Overtime formulas complying with 208-hour standard monthly divisor (26 days × 8 hours): OT1 rate = `(basic / 208) * 1.25` (only hours beyond standard hours on normal working days); OT2 rate = `(basic / 208) * 1.50` (all hours worked on public holidays and worker's weekly off day). Benchmark: Basic $1,100 -> OT1 $6.61, OT2 $7.93.
    - Missed hours deduction: `missed_hours * (basic / 208)` deducted from monthly salary portion. Paid leaves (annual, sick) incur zero deduction.
    - Statutory employer provisions: Gratuity accrual = basic / 365 * 30; Leave salary provision = basic / 12.
    - 5 company provisions (Visa, Air Ticket, Uniform, Medical, Accommodation) from company settings.
    - HR overhead: 5% added to Total Staff Cost for Final Staff Cost.
    - Planned hourly cost calculation for job budgeting from grade revision lines.
  - Database Migration `0012_payroll_and_budget.py`:
    - Tables: `salary_revisions`, `salary_revision_lines`, `payroll_runs`, `payroll_records`, and `job_cost_allocations`.
    - Added `salary_revision_code` column to `worksites` for dynamic contract budget binding.
  - Backend Module (`fw.modules.payroll`):
    - Automated draft creation via background check (`POST /api/v1/payroll/auto-run-check`) running `payroll_auto_run_delay_days` (default 5) after month-end.
    - Draft re-runs with automatic `run_no` increment.
    - Issues endpoint (`GET /api/v1/payroll/runs/{id}/issues`) identifying unapproved overtime and missing employee salary structures.
    - Approval endpoint (`POST /api/v1/payroll/runs/{id}/approve`) freezing immutable snapshots in `payroll_records` and setting `locked = True` on attendance records for that period and country.
    - Role-based scoping: Admin manages and approves; Engineers inspect scoped records read-only; Supervisors receive 403.
    - Worker-facing approved payroll slips endpoints: `GET /api/v1/payroll/my-records` and `GET /api/v1/mobile/me/payroll` returning employee-side pay components with employer provisions withheld.
    - Salary revisions management: listing, creation, and side-by-side diff comparison (`POST /api/v1/salary-revisions/diff`).
    - Dynamic job budget vs actual cost allocation (`GET /api/v1/payroll/budget-vs-actual`) and worksite revision binding (`PUT /api/v1/payroll/worksites/{id}/revision`).
  - Web UI Features (`web/src/routes/Payroll.tsx`):
    - 3-tab layout: Payroll Runs & Approvals, Salary Revisions, and Job Budget vs Actual.
    - Payroll Runs tab: Run status badges (`DRAFT` / `APPROVED`), run numbers, summary KPI cards, Draft Inspector with collapsible Issues Panel, Re-run Draft button, Approve Payroll confirmation modal, and worker records table with search.
    - Worker Detail Drawer: Comprehensive employee pay breakdown and employer staff cost breakdown (with 5% HR OH).
    - Explanatory Formula Guide ("i" icon modal): Detailed documentation of legal/contractual math (208 divisor, OT1 vs OT2 classification, basic / 365 * 30 gratuity, basic / 12 leave salary, 5% HR OH).
    - Salary Revisions tab: Revision selector dropdown, grade pricing lines table, "Export Template" button generating pre-filled sheet, and "Import Revision & Diff" modal with side-by-side red/green diff preview.
    - Excel Template Import & Diff: Real `.xlsx` template export (`GET /api/v1/salary-revisions/{code}/export-template`), drag-and-drop Excel file upload, automated side-by-side diff (`POST /api/v1/salary-revisions/preview-file`), inline editable preview grid, and single-click revision commit.
    - Worker Records Table enhancements: Clear Role pills with color-coding, Role filtering dropdown (Workers, Supervisors, Engineers, Admins), employee Tally ID rendering, and explicit standard target vs worked hours display (`8h/d (208h) / XX.Xh`).
    - Job Budget vs Actual stability: Safe variance calculation ensuring robust rendering without undefined property exceptions.
    - Job Budget vs Actual tab: Worksite cards/table with dynamic revision binding dropdown, annual planned hours, annual labor budget, pro-rated budget, actual allocated cost from attendance minutes, variance indicators, and prominent information banner detailing the provision basis distinction between planned budgets and actual costs.
  - Mobile Simulator & Proxy:
    - Added Monthly Payslips card in worker Profile tab calling `/api/v1/payroll/my-records` and showing approved payslips with period, worked hours, OT amounts, and net pay.
  - Architecture & Verification:
    - ADR-020 (`docs/decisions/020-month-end-payroll-and-dynamic-budget.md`).
    - Bulk Master Data Import & Template Integration: Enabled `Salary_Revisions` and `Salary_Revision_Lines` sheets in master import registry (`SHEET_REGISTRY`) and commit pipeline, allowing master workbook (`FieldWorkerTracker_Import_Template_v1.0.xlsx`) and standalone revision sheets to be previewed, diffed, and committed directly.
    - Unit tests (`tests/test_payroll_rules.py`) and integration tests (`tests/test_payroll_api.py`) verifying all 8 checklist requirements.

- PHASE-09 (Live Map, Pending Visits, Alerts, and Documents):
  - Database Migration `0011_live_map_and_alerts.py`:
    - Created dedicated `live_location_access_logs` table (`id`, `user_id`, `access_type`, `filters`, `client_ip`, `user_agent`, `created_at`) with performance indexes (`ix_live_location_access_logs_user`, `ix_live_location_access_logs_created_at`) for surveillance auditing without polluting business mutation logs.
  - Live Streaming & Positions:
    - SSE stream endpoint (`GET /api/v1/live/stream`) with 20s heartbeat and single-use 30s tokens via `POST /api/v1/live/stream-ticket` (`StreamTicketManager`).
    - Position query endpoint (`GET /api/v1/live/positions`) computing dynamic live states (`ACTIVE`, `NO_RECENT_SIGNAL`, `LOCATION_DISABLED`, `NOT_SCHEDULED`) against `live_active_window_minutes`.
    - Route trail playback endpoint (`GET /api/v1/live/trail/{employee_id}`) returning chronological GPS breadcrumbs.
    - Newest-wins update policy for `employee_last_position` ensuring late batch uploads from offline devices never overwrite newer position records.
    - Privacy audit logging: every view of live locations (polling or SSE streaming) is automatically recorded in `live_location_access_logs`.
  - Alerts & Incident Management:
    - Automated `TRACKING_INTERRUPTED` alert creation on `LOCATION_DISABLED` events and resolution on `LOCATION_ENABLED`.
    - Automated document expiry alert evaluation (`check_document_expiry_alerts`) against configured lead days (e.g. 30 days) raising `DOC_EXPIRY` alerts.
    - Alert scope resolution: alerts link to `employee_id` and are visible throughout the worker's management hierarchy (Supervisor, Superintendent, Engineer) and Admin.
  - Pending Visits Workflow:
    - Day-close detection (`detect_pending_visits`) identifying unvisited scheduled work occurrences (`OPEN`).
    - Automatic exemption for workers on approved leave.
    - Follow-up lifecycle: Supervisor explanation modal (`EXPLAINED`), Engineer/Admin reschedule (`RESCHEDULED` with source `FOLLOW_UP`), and closure (`CLOSED`).
    - Daily reminders runner (`check_pending_visit_reminders`) and escalation badges for visits open 3+ days.
    - Automatic reconciliation and closure when late batch uploads confirm a visit.
  - Web UI Features:
    - Interactive Live Map (`/live`) with MapLibre GL GeoJSON clustering (`cluster: true`), worksite polygons, accommodation polygons, state-colored markers, and selected worker route breadcrumb line.
    - Live Map side panel with search, state and supervisor filters, worker cards showing two distinct ages: position fix age and device last-contact age.
    - Interactive **Journey Replay Player** in Live Map worker slide-out panel featuring date selection, animated path replay, Play/Pause control, timeline scrubber, and speed multipliers (1x–30x) styled to match the light theme.
    - Connection indicator showing real-time SSE streaming or 30s polling fallback.
    - System Page (`/system`) enhancements: Moved application health and telemetry from Dashboard to System page; added dedicated password change section for users and administrators.
    - Authentication improvements: First sign-in password change fallback allowing default temporary password verification and dedicated temporary password input in `Login.tsx`.
    - Dynamic Budget-Only Roles: Endpoint `GET /api/v1/settings/staff-grades` resolving unique staff grades from employees, excel import support, and dynamic checkboxes in Settings.
    - Mobile Proxy Simulator: Added Live Auto-Upload toggle (`⚡ Live Upload: ON`) transmitting events in real time to the server as the route plays, Clock Mode toggle (`🕒 Clock: Live/Simulated`), and verified transit inference without unnecessary transit pings.
    - Pending Visits screen (`/pending-visits`) with search, status filters, 3+ days escalation badges, Explain modal, Reschedule modal with worker assignment, Close modal, and CSV export.
    - Documents Expiry screen (`/documents`) for Admin with lead days filters, status badges (`OK`, `EXPIRING`, `EXPIRED`), alert engine check trigger, and CSV export.
    - Boundary Tools & Setup Queue (`/boundaries`):
      - Bulk Boundary Export (`GET /api/v1/boundaries/export`) supporting CSV and GeoJSON downloads.
      - Bulk Boundary Import (`POST /api/v1/boundaries/import`) supporting CSV and JSON with primary keys (`job_number` for worksites, `accommodation_code` for camps), automatic WKT/GeoJSON format resolution, and graceful skip reporting for unknown keys.
      - 1-click **Copy GeoJSON** and **Copy WKT** buttons in Worksite detail header and Copy Boundary modal.
      - **Paste Polygon** tool in Mobile Simulator (`http://localhost:8085`) supporting WKT and GeoJSON string rendering with centroid alignment and zoom-to-fit.
    - Dashboard Overview tiles (`/`) showing Today's Attendance breakdown, Live Workforce status, Pending Visits with escalation alerts, Late Arrivals, and Overtime Hours Today.
  - Architecture & Testing:
    - ADR-019 (`docs/decisions/019-live-location-access-logging-and-streaming.md`).
    - Complete test suite `test_phase09_live_map_pending_alerts.py` covering all 7 checklist requirements. All 151 backend tests passing; modular monolith import contracts strictly kept (0 violations).

- PHASE-08 (Events Ingestion, Enrichment, and Attendance Engine):
  - Database migration `0010_events_and_attendance.py`:
    - Enrichment columns on `mobile_event_logs`: `server_verdict`, `server_site_id`, `server_accommodation_id`, `distance_to_polygon_m`, `flags`, `processing_status`, `error_reason`, `device_clock_skew_s`, and `batch_id`.
    - PostgreSQL append-only trigger `trg_mobile_event_logs_append_only` with `trg_mobile_event_logs_immutability()` function blocking DELETE operations and modifications to device-reported columns (`event_timestamp_utc`, latitude, longitude, accuracy, mock location, sequence number, device clock), with session-local bypass (`fwt.bypass_immutability`) for admin reset operations.
    - Tables: `employee_last_position` (live map positions with latest timestamp upsert guarantee), `site_visits` (reconstructed polygon visits with entry/exit times, durations, and observed/inferred tags), `tracking_gaps` (interrupted location tracking intervals with distance and unaccounted minutes), `attendance_records` (per-worker/date tracking state and current calculation pointer), `attendance_calculations` (immutable calculation versions with SHA-256 `input_hash`), `attendance_comments` (operational comment threads), `attendance_approvals` (audited decisions), and `pending_visits` (day-close unvisited assignment tracking).
  - Pure Python Business Rules (`fw.rules.attendance`):
    - `verdicts.py`: Spatial containment evaluation (`INSIDE`, `BORDERLINE`, `OUTSIDE`, `NO_POLYGON`), distance to assigned polygon, clock skew detection, and accuracy threshold checks.
    - `visits.py`: Deterministic state machine for time-ordered events; visit opening, confirmation polling, duplicate entry suppression, inferred exit on departure/day close, and minimum duration thresholding.
    - `gaps.py`: Reconstruction of location interruptions (`LOCATION_DISABLED` to `LOCATION_ENABLED`), tracking unaccounted minutes (`gap_minutes - break_used`), and `TRACKING_GAP` flag evaluation.
    - `engine.py`: 5-point planned schedule resolution from effective-dated time rules, job-item break override priority, signed variations (`worked_minutes - required_minutes`), grace period application, business status classification (`PRESENT`, `PARTIAL`, `ABSENT`), overtime engine (OT1 beyond standard hours / rest days; 100% OT2 for public holidays and Sundays per DEC-01), movement split (productive, transit, offsite, idle), review routing, and deterministic `input_hash`.
  - Backend Services & Architecture:
    - Decoupled `EventsIngested` domain event bus publishing in `EventsService.ingest_batch`.
    - Synchronous attendance listener in `fw.modules.attendance.listeners` running PostGIS spatial enrichment and daily attendance calculation within the transaction.
    - `EventEnrichmentService` PostGIS spatial enrichment (`ST_Covers`, `ST_Distance`).
    - `AttendanceWatchdogs`: Scheduled alert runners for `NO_ACTIVITY` (assigned workers with no events past alarm time) and `STALE_DEVICE` (inactive devices past threshold).
    - FastAPI endpoints under `/api/v1/attendance`: `/attendance` list with role/scope filtering and pagination, `/attendance/exceptions` review queue, `/attendance/{id}` details with current calculation and comment threads, `/attendance/{id}/calculations` version history, `/attendance/{id}/timeline` derived event timeline, `/attendance/{id}/comments` supervisor explanations, `/attendance/{id}/decisions` engineer approval/rejection with mandatory comment on rejection, `/attendance/recalculate` manual recompute with audit reasons, and `/attendance/events` raw event audit table.
    - Approvals inbox integration: Connected `AttendanceService.get_attendance_approvals` to `/api/v1/approvals` endpoint, providing unified badge counts and action rows across leave, reassignments, and attendance.
    - Employee API & Org service: Added accommodation filtering (`has_accommodation`, `accommodation_id`) to `GET /api/v1/employees`.
    - Audit Trail enrichment: Added human-readable entity descriptions, actor names, and readable diff mappings resolving raw UUIDs into employee names, job items, and accommodation names.
  - Web UI Features:
    - Client-specified Attendance table layout matching contract: Planned (7 columns), Actual (7 columns), Variations, Review chips, and Approval status. Non-accommodation workers render `n/a` for camp commute columns.
    - Slide-over Attendance Detail Drawer: KPI summary cards, Overtime & Day Classification, Movement breakdown, Chronological timeline with Observed / Inferred badges, Version history with diff inspection, Supervisor comment thread, and Engineer Approve/Reject action form with required rejection justification.
    - Recalculate Modal: Admin dialog to re-trigger calculations across date ranges with audit reason tracking.
    - Approvals Inbox: Added Attendance tab with live badge count, exception summary cards, and one-click review drawer.
    - Employee Creation Modal: Dialog for adding operational staff with immediate multi-tier leadership assignment (Supervisor, Superintendent, Project Engineer) and accommodation assignment.
    - Employee Directory Accommodation Filter: Quick filters for "With Camp", "Without Camp / Self", and specific camp selections.
    - Mobile Tester Proxy Simulator: Added simulation date picker with 1-7 day backdated testing support.
  - Testing & Verification:
    - Test suites: `test_attendance_scenarios.py` (covering all worked examples A through H), `test_attendance_verdicts.py` (spatial verdict classification and flags), `test_attendance_immutability.py` (database trigger immutability), `test_attendance_api.py` (end-to-end API lifecycle), and `test_attendance_watchdogs.py` (alert generation). 144 passing tests across backend.
    - Demo script `tools/seed_phase08_demo.py` demonstrating end-to-end event ingestion, enrichment, attendance calculation, supervisor explanation, and engineer approval.
    - Architecture Decision Record `docs/decisions/018-attendance-engine-and-review-workflow.md`.

  - Database migration `0009_mobile_sync.py`:
    - `sync_changes`: Per-worker append-only change log with monotonic cursor (`id BIGINT IDENTITY`), `employee_id`, `entity_type`, `entity_id`, `op`, `payload` JSONB, `priority`, and `created_at`.
    - `consent_records`: Workers' accepted privacy and location tracking consent history.
    - `mobile_event_logs`: PostGIS-enabled immutable raw location event logs (`Geometry(POINT, 4326)`), device timestamp, capture timestamp, coordinates, accuracy, battery, and server processing flags.
  - Domain Events & Synchronous Listeners:
    - Domain events (`ScheduledWorkChanged`, `HolidayChanged`, `TimeRuleChanged`, `EmployeeProfileChanged`, `WorksiteBoundaryChanged`, `AccommodationBoundaryChanged`) registered on `fw.core.event_bus`.
    - Synchronous listeners in `fw.modules.sync.listeners` materialize changes into `sync_changes` in the same database transaction.
  - Mobile Auth & Security:
    - Worker authentication (`POST /mobile/auth/login`) by Employee ID (`tally_id`) and default password (`Welcome123!`).
    - Forced first-login password change (`POST /mobile/auth/change-password`).
    - Single-device binding (`registered_devices`): rejects subsequent logins from mismatching devices with HTTP 409 `DEVICE_MISMATCH`.
    - Admin-only device reset action (`POST /devices/{device_id}/reset-binding`).
    - Location consent verification (`GET /mobile/auth/consent`, `POST /mobile/auth/consent`).
    - Mobile heartbeat (`POST /mobile/auth/heartbeat`) and token revocation (`POST /mobile/auth/logout`).
  - Change Log Synchronization Engine:
    - Full baseline snapshot (`GET /mobile/sync/snapshot`) returning `PROFILE`, `SETTINGS`, `DAY_PLAN` (30-day sliding window), `SCHEDULE_ITEM`, `JOB` (with boundary polygon and geofence circle helper), and `ACCOMMODATION`.
    - Delta sync (`GET /mobile/sync/changes?cursor=N`) with server-side entity coalescing, returning only the latest state per entity.
    - Compaction floor check signaling `resync_required = true` when cursor falls below retention floor.
    - Client sync acknowledgment (`POST /mobile/sync/ack`).
  - Location Event Batch Ingestion:
    - Batch ingestion endpoint `POST /mobile/events/batch` accepting up to 200 raw events per request.
    - Validates timestamps (rejects >30 days old or >5 min future clock skew) and WGS84 coordinate bounds.
    - Idempotent deduplication returning `DUPLICATE` without double-inserting.
    - Persists raw events immutably in `mobile_event_logs`.
  - Push Adapter:
    - `PushProvider` port with `NullPushProvider` and `FcmPushProvider`.
  - Web Dashboard Devices View:
    - `Devices.tsx` (`/devices`): Device status KPIs, search/filter, platform badges, sync lag calculation, and Admin-only device binding reset.
    - Wired into React router and `Shell.tsx` navigation bar with `Smartphone` icon.
  - Developer & Integration Tooling:
    - Standalone Mobile Tester Proxy & GPS Simulator (`tools/mobile-proxy/`) with interactive Leaflet map, worksite/camp polygon rendering, geofence circle visualization, draggable worker pin, Point-in-Polygon detection, auto-event queueing, and batch dispatch.
    - Demo seed script `tools/seed_phase07_demo.py` provisioning worker 2001 ("Ravi Varghese"), company settings, consent policy, accommodation, and worksite.
    - OpenAPI export script `tools/export_openapi.py --tag mobile` and exported `openapi-mobile.json`.
    - CI check in `.github/workflows/ci.yml` verifying OpenAPI schema synchronization.
    - Mobile developer onboarding guide in `docs/18-mobile-integration-guide.md`.
    - Architecture Decision Record `docs/decisions/017-mobile-sync-and-events-architecture.md`.
    - Phase 07 to Phase 08 & 09 Handoff and Architecture Documentation in `docs/phases/PHASE-07-HANDOFF.md`.
  - Base Planner Blueprint Integration:
    - Integrated `base_roster_templates` and `base_roster_entries` into `SyncService.build_snapshot` and delta change listeners, ensuring recurring blueprint schedules sync shifts, worksites, and polygon boundaries to mobile workers without requiring single-day operational records.
    - Updated `save_base_template` to publish `ScheduledWorkChanged` domain events to invalidate and update mobile sync logs.
  - Mobile Tester Proxy & Web Dashboard Enhancements:
    - Dynamic Auto-Route generation connecting accommodation camp and assigned worksite with realistic shift timing.
    - Automatic map viewport bounding box auto-fit for accommodation and worksite polygons.
    - Interactive custom polygon drawing tool with real-time area calculation and WKT / GeoJSON clipboard export.
    - Dashboard polygon editor bridge: "Paste Polygon" modal in `PolygonEditor.tsx` accepting GeoJSON and WKT.
    - Audio shift alarm synthesizer and Network Inspector with exportable JSON traffic logs.
    - "Clear Map" reset button for scratch layers.
    - Full upstream reporting chain traversal in employee detail view.
    - Explicit PostGIS `ST_AsGeoJSON` loading in event listeners to eliminate `MissingGreenlet` errors.
- PHASE-06 (Leave Management, Temporary Reassignment & Approvals Inbox):
  - Pure domain rules in `backend/src/fw/rules/scheduling/`:
    - `leave.py`: Date order validation, overlapping leave checks against requested/approved leaves, notice period checking (3+ days ahead for non-admin, past leaves allowed for Admin), and leave taken counting (working days excluding worker's weekly off day and public holidays vs calendar days).
    - `reassignment.py`: 3-day notice validation strictly enforced for all roles (`date_from - today >= 3`), late approval detection (`LATE_APPROVAL` flag if decided within 3 days of shift), expired request detection, and live hours preview calculation with overtime and grade group mismatch warnings.
  - Database migration `0008_leave_reassignment_approvals.py`:
    - `leave_requests`: Stores employee leave records (`ANNUAL`, `SICK`, `UNPAID`, `EMERGENCY`, `OTHER`), date bounds, status (`REQUESTED`, `APPROVED`, `REJECTED`, `CANCELLED`), reason, and audit user references.
    - `reassignment_requests`: Stores operational change requests (`REPLACE`, `MOVE`, `ADD`, `CANCEL`), dates, original and cover workers, target job item, reason category, notice flags, and decision audit metadata.
    - `alerts`: Stores operational alerts (`COVER_NEEDED`, `PENDING_BOUNDARY`, `DOC_EXPIRY`) for supervisors, superintendents, engineers, and administrators.
    - `scheduled_work`: Extended with `reassignment_request_id` and `is_late_approval` boolean flag.
  - Event-driven notifications and alerts:
    - Domain events (`LeaveApprovedEvent`, `LeaveCancelledEvent`, `ReassignmentApprovedEvent`) published on the core event bus by `SchedulingService`.
    - `NotificationService` subscribes synchronously: creates `COVER_NEEDED` alert on leave approval and resolves it on leave cancellation or cover reassignment approval, preserving strict modular monolith layer boundaries.
  - Web API endpoints mounted under `/api/v1`:
    - Leave endpoints: `POST /leave-requests`, `GET /leave-requests`, `GET /leave-requests/{id}`, `POST /leave-requests/{id}/approve`, `POST /leave-requests/{id}/reject` (mandatory reason), `POST /leave-requests/{id}/cancel`, `GET /leave-requests/summary` (working days vs calendar days per worker/type), `GET /leave-requests/template` (downloadable Excel template), `POST /leave-requests/import` (bulk Excel import with error reporting).
    - Reassignment endpoints: `POST /reassignment-requests` (refused if <3 days notice for any role), `POST /reassignment-requests/preview` (live preview of worker hours impact), `GET /reassignment-requests`, `GET /reassignment-requests/{id}`, `POST /reassignment-requests/{id}/approve`, `POST /reassignment-requests/{id}/reject` (mandatory reason), `POST /reassignment-requests/{id}/cancel`.
    - Approvals inbox: `GET /approvals` (scoped to engineer's reporting lines, Admin sees all, counts badge).
    - Staffing gaps: `GET /staffing-gaps` (surfaces uncovered approved leave slots).
    - Alerts: `GET /alerts`, `POST /alerts/{id}/resolve`.
  - Frontend views:
    - `Approvals.tsx` (`/approvals`): Tabs for Leave Requests, Reassignments, and Attendance placeholder; status filtering; approve/reject actions with mandatory rejection reason dialog.
    - `LeaveManagement.tsx` (`/leave`): Year selector; working days vs calendar days summary cards; record leave modal with 3-day notice client validation; cancel leave action; admin-only standalone leave Excel import modal with template downloader.
    - `OperationalPlanner.tsx`: `TO_BE_COVERED` cells rendered with amber dashed border, alert icons, and one-click "Select Cover" candidate modal; coverage badges rendered on roster and operational grid cells.
    - `Shell.tsx`: Navigation updated with Approvals Inbox and Leave Management links; dynamic red pill badge showing real-time pending approvals count.
    - `Dashboard.tsx`: Active operational alerts widget displaying `COVER_NEEDED` and `PENDING_BOUNDARY` action items.
  - Architecture Decision Record `docs/decisions/016-leave-and-temporary-reassignment.md`.
- PHASE-05 (Rebuilt Planner: Base Planner & Operational Planner):
  - Clean architectural separation into two dedicated workspaces:
    - **Base Planner (`/base-planner`)**: Blueprint recurring master schedule engine. High-density 7-weekday matrix grid (`MON` to `SUN`) grouped by Worksite. Explicit day-by-day storage (`MON`..`SUN`) and in-modal cadence selection for monthly (`W1_MON`..`W4_SUN`) and quarterly (`M1_W1_MON`..`M3_W4_SUN`) line items without fragile mask overwrites. Contract quota enforcement prevents planning excess visits in the base blueprint. Fully enables all 7 days with candidate warnings for rest days.
    - **Operational Planner (`/operational-planner`)**: Live daily operations calendar with 7-weekday calendar date grid. Displays base blueprint shifts as low-opacity muted chips (45%), surfaces approved leave gaps as `TO_BE_COVERED` alert slots (amber dashed border), and supports single-day operational covers (`OVERRIDE`) and compensatory shifts (`DIRECT`) rendered in solid opacity (100%). Visual target recommendations belong solely to Base Planner.
  - Database migration `0007_base_op_planner.py`:
    - `base_roster_templates`: Stores recurring blueprint definition (`allocation_mode` in `UNIFORM`, `DAY_OF_WEEK`, `start_date`, `end_date`, `is_active`, `version`).
    - `base_roster_entries`: Stores assigned workers per template with explicit `weekday_mask` (`MON`..`SUN`, or periodic cadence `W1_MON`, `M1_W2_WED`), `assigned_hours`, and `sequence`.
    - `scheduled_works`: Enhanced with `original_employee_id`, `override_reason`, and expanded source enum (`TEMPLATE`, `STANDING`, `DIRECT`, `OVERRIDE`, `EXCEPTION`, `FOLLOW_UP`).
  - Pure domain rules in `backend/src/fw/rules/scheduling/`:
    - `blueprint.py`: Resolves Base Roster Templates into daily slots across dates, evaluating periodic cadence matching (`W1_MON`..`W4_SUN`, `M1_W1_MON`..`M3_W4_SUN`), rest-day warnings, and public holiday overtime flags without artificial weekday dropping.
    - `quotas.py`: Equal window pacing calculations for periodic visits (e.g. 2 visits/month) as visual guidance only. Deterministic, zero-swapping visit evaluation based on creation timestamp and date.
    - `operational.py`: Resolves cell state hierarchy (`OPERATIONAL OVERRIDE > APPROVED LEAVE GAP (TO_BE_COVERED) > BASE BLUEPRINT`).
  - Worksite contract overview:
    - Added Contract Validity Period (`start_date` – `end_date` or `Ongoing`) and Annual Operating Budget (`budget_amount AED / year`) to `/worksites` and `/worksites/:id`.
  - Frontend components and routes:
    - `BasePlanner.tsx`: Worksite line items list in 7-weekday matrix, click-to-assign slot modal with in-modal multi-week cadence checkboxes, convenience Mon–Sat fill action (skipping worker's weekly rest days), in-modal Supervisor's Crew filter toggle, 3-tier candidate ranking with rest-day warnings and remote capacity tracking, slot headcount capping (`required_staff_count`), silent background refresh with scroll retention, and base template saving with quota enforcement.
    - `OperationalPlanner.tsx`: Coverage view (Job-centric) and Worker Roster view (Worker-centric), sticky freeze headers, visual distinction between blueprint (muted) and operational (solid) shifts, shift labeling accurately distinguishing "Cover" (replacement) from "Additional" (within quota) and "Excess" (extra visits), candidate exclusion of covered worker and current slot workers, silent background refresh with scroll retention, staging workspace modal with multi-worker selection, staged removals with undo, editable hours/reason inputs, atomic save/cancel, shift reason visibility via note icon and tooltips, pure light-theme enterprise styling.
    - Fixed monthly and quarterly period quota aggregation in `get_operational_coverage` to evaluate occurrences across the complete calendar month or quarter instead of isolating 7-day week views.
    - Fixed weekly off day normalization across backend rules (`blueprint.py`, `operational.py`) and frontend planners (`BasePlanner.tsx`, `OperationalPlanner.tsx`) using `is_same_weekday` helper, correctly skipping rest days and displaying warnings when database stores full uppercase strings (e.g. `FRIDAY`).
    - Base planned worker operational removal: Planners can operationally remove base recurring blueprint workers for a specific date with a mandatory reason. Renders in the operational grid in red (`bg-rose-50 border-dashed border-rose-300 text-rose-800`, line-through worker name, `REMOVED` badge, note tooltip), and provides `[Remove Base Shift]` and `[Restore Base Worker]` actions in the modal.
    - Worker Roster tab enhancements: Persistent sticky freeze header (`sticky top-0 z-10 bg-slate-100 shadow-sm border-b`), hours heatmap shading on weekly totals (amber for under, emerald for met, purple for overtime `+X.Xh OT`) and daily cells (sky for partial shift, solid indigo for 8h met, purple for >8h overtime, neutral slate for weekly off, red line-through for removed), exclusion of system administrators (`Employee.role != 'ADMIN'`), real-time search by worker name, tally ID, grade, or assigned job number, filter by job / worksite dropdown, and supervisor crew grouping toggle.
    - Entity pinning and week navigation scroll retention: Pin icon buttons for worksites in Coverage View and Base Planner, and for workers in Worker Roster View, persisted in `localStorage` and sorted to the top. Week navigation maintains vertical scroll position seamlessly without jumping to the top.
- PHASE-05 (Planner: yearly plan and weekly roster):
  - Pure domain rules for scheduling (`fw.rules.scheduling`):
    - `assignment.py`: Date generator for standing assignments across repeating weekday patterns and holiday skips.
    - `markers.py`: Day marker evaluator producing `SKIPPED` (public holiday), `WEEKLY_OFF`, `ON_LEAVE`, `TO_BE_COVERED`, and `FREE`.
    - `validation.py`: Assignment validation engine checking `PERMANENT_EXCLUSIVE`, duplicate assignment, `OVER_STANDARD_HOURS`, `UNDER_STANDARD_HOURS`, `GRADE_GROUP_MISMATCH`, and `PAST_DATE` (Admin allowed, non-admin blocked).
    - `suggestions.py`: Candidate recommendation and ranking engine implementing DEC-52 (same grade-group first-class eligibility, exact staff type match first with asterisk `*`, site familiarity in past 14 days, supervisor affinity, and available free capacity).
    - `allocation.py`: Capacity calculation per day/week/month against standard hours from salary structure (default 8 h), including Ramadan -120 min reduction.
    - `excel.py`: Pure openpyxl roster export matching the client's weekly schedule layout with worker rows, day cells, and hours summaries.
  - Database migration `0006_planner_and_scheduling.py` introducing `standing_assignments` and `scheduled_work` tables with partial unique indexes, check constraints (`ck_scheduled_work_sequence_positive`), and optimistic locking.
  - Scheduling module (`fw.modules.scheduling`):
    - 13-month rolling horizon generation of daily scheduled work from standing assignments linked to occurrences.
    - Assignment ending lifecycle (`POST /standing-assignments/{id}/end`) with future unstarted row cancellation and audit logging.
    - Occurrence-linked scheduled work CRUD, dry-run validation, and two-step collision-free sequence reordering.
    - Weekly roster aggregation with site chips, day markers, and row totals vs standard hours.
    - Job coverage matrix with assigned vs required staffing and under-staffed slot tracking.
    - Binary Excel streaming (`/roster?format=xlsx`).
  - Web API endpoints mounted under `/api/v1`:
    - `GET /roster`: Weekly roster JSON or streaming Excel export (`?format=xlsx`).
    - `GET /schedule/coverage`: Job coverage matrix for a week.
    - `GET /workers/{id}/allocation`: Worker allocated hours per day/week/month vs standard hours.
    - `GET /occurrences/{id}/recommendations` & `GET /job-items/{id}/recommendations`: Ranked candidate suggestions.
    - `GET /standing-assignments`, `POST /standing-assignments`, `POST /standing-assignments/{id}/end`: Year plan standing assignments.
    - `POST /scheduled-work`, `PATCH /scheduled-work/{id}`, `POST /scheduled-work/reorder`, `POST /scheduled-work/validate`: Scheduled work operations.
  - React Web Dashboard Planner (`web/src/routes/Planner.tsx` and `web/src/features/planner`):
    - Weekly Roster view with human-readable week selector (`Week 1 - NOV 2026 (02 - 08 Nov)`), compact/expanded chip modes, problems-only filter, and worker capacity inspection.
    - Job Coverage view with persistent sticky day header (`sticky top-0 z-20` on table headers), site-by-site staffing gaps, normalized weekday pattern resolution (fixing Monday vs Thursday target resolution), chronological assignment priority (preventing new slots from stealing requirement from fulfilled visits), weekly quota-based excess evaluation (allowing Sunday compensatory shifts without false excess badges), 6-state visual legend (Fully Staffed, Under-Staffed, Quota Met, Excess Assigned, Public Holiday, and No Requirement), soft-teal Quota Met indicators, sky-blue Public Holiday badges, and purple excess badges/chips (`+X Excess`).
    - Fixed 1x/week periodic items without explicit pattern defaulting to Thursday by strictly resolving target day to Monday (`week_start`) and updating `_suggest_date` in `fw.rules.jobs.occurrences` for `total_slots == 1`.
    - Fixed periodic assignment priority in `get_coverage_view` to sort assigned dates strictly by `earliest_created` timestamp, guaranteeing that earlier assigned slots retain requirement fulfillment and subsequent slots are recorded as excess without slot swapping.
    - Added weekly rest day detection and warning notices in `AssignModal`, displaying candidate rest day badges (`⚠️ Rest Day Today`) and informing planners that standing schedules skip rest days and non-scheduled days (Sundays) on future weeks, recommending "Save Current Date" for one-off compensatory shifts.
    - Added comprehensive live end-to-end regression test suite `backend/tests/test_planner_scenarios.py` verifying target day resolution, sequential slot assignment, and rest day warnings.
    - Relative weekday alignment for monthly recurring standing assignments (e.g. preserving 1st Wednesday of the month across rolling 13-month horizon), planning week Monday anchoring, and guaranteed explicit date materialization for off-day/holiday compensatory shifts.
    - Assign Modal with staged crew editing, clean `✕` remove chips, no automatic server calls, explicit "Save Current Date" vs "Save Recursively (Standing Team)" alongside "Cancel", candidate search, multi-tier ranking, automatic PERMANENT conflict blocking, supervisor crew filter toggle, accurate Quota Met warning notice, compensatory shift tips, and clean recursive standing series cancellation.
    - Collapsible left navigation sidebar (`w-64` to `w-16`) with persisted toggle state, maximizing planner workspace view.
    - Global 401 Unauthorized response interceptor in `AuthContext` auto-clearing credentials and redirecting to `/login`.
    - Authenticated download streaming for Master Data template and error workbooks in `Imports.tsx`.
    - Top navigation Crew / Supervisor filter dropdown displaying supervisor names, filtering the Workers Capacity Side Panel and defaulting Assign Modal recommendations to that supervisor's crew.
    - Worker Capacity Side Panel displaying compact, space-efficient worker list grouped by supervisor crew with hours allocated vs standard hours, progress indicators, and capacity filters (All, Available, Overtime), populated immediately on initial mount.
    - Job Item modal clarity: re-labeled occurrence duration to "Work Shift Duration / Visit" and prevented default Mon-Sat selection for weekly-1x and periodic job items.
    - Employees & People view: primary grouping by Supervisor crew, Superintendent and Engineer chips with click-to-focus smooth scrolling, leadership oversight executive cards with click-to-filter, and organizational headcount metrics.
    - Excel export button downloading `.xlsx` roster formatted to the client's specification.
  - ADR-014: Planner standing assignments, scheduled work, and roster markers.
  - Integration tests and 300-worker roster performance benchmark (< 2s) in `backend/tests/test_scheduling_api.py`.
- PHASE-04 (Sites, boundaries and job items):
  - Map-stack compatibility gate (ADR-006): installed and verified `maplibre-gl@6.16.0`, `react-map-gl@8.1.3`, `terra-draw@1.39.0`, `terra-draw-maplibre-gl-adapter@1.5.0`, and modular Turf packages (`@turf/area`, `@turf/boolean-valid`, `@turf/kinks`, `@turf/centroid`). Interactive polygon drawing, vertex editing, area computation, and self-intersection checks verified.
  - Pure domain rules for jobs (`fw.rules.jobs`):
    - `format.py`: Job number validation (`^\d{2}[ABC]\d{5}$`), strict letter extraction (`A` = outdoor, `B`/`C` = indoor/water feature).
    - `frequency.py`: Structured frequency normalization and expected annual activities / hours calculation across WEEK, MONTH, QUARTER, YEAR.
    - `day_split.py`: 9-hour day chunk split (e.g. 42.688 h = 4 x 9.0h + 6.688h) and multi-day occurrence duration calculation.
    - `occurrences.py`: 13-month rolling horizon occurrence slot generation, budget-only staff types exclusion (seeded default `["HSE Engineer", "Project Manager", "Irrigation Engineer"]`).
  - Database migration `0005_sites_boundaries_jobs.py` introducing `worksites`, `job_items`, and `job_occurrences` tables with PostGIS Polygon geometry, GiST spatial indexing, optimistic locking, and check constraints.
  - Jobs module (`fw.modules.jobs`): Worksites CRUD, polygon boundary validation via PostGIS (`ST_IsValid`, `ST_Area > 0`, `ST_PointOnSurface`), boundary setup queue aggregation, copy boundary (pull and push), job items CRUD with automatic occurrence generation, validation panel calculations, occurrences listing/updating.
  - Import pipeline integration (`Worksites` and `Job_Items` sheets): Excel phrase frequency normalizer (e.g. "Daily", "Monthly", "6x / week"), hyphenated / combined job number rejection, atomic commit with automatic occurrence generation.
  - Web API endpoints mounted under `/api/v1`:
    - Worksites: `GET /worksites`, `POST /worksites`, `GET /worksites/{id}`, `PATCH /worksites/{id}`.
    - Boundaries: `PUT /worksites/{id}/boundary`, `POST /worksites/{id}/copy-boundary`, `POST /worksites/{id}/copy-boundary-to`, `PUT /accommodations/{id}/boundary`, `GET /boundary-queue`.
    - Job Items: `POST /worksites/{id}/job-items`, `PATCH /job-items/{id}`, `POST /job-items/{id}/generate-occurrences`, `GET /job-items/{id}/validation`.
    - Occurrences: `GET /occurrences`, `PATCH /occurrences/{id}`.
  - React Web Dashboard views:
    - `/worksites` (`web/src/routes/Worksites.tsx`): Filterable worksites list, outdoor/indoor indicators, boundary status chips, create worksite modal.
    - `/worksites/$worksiteId` (`web/src/routes/WorksiteDetail.tsx`): Overview tab with metadata & inline editing; Job Items tab with create/edit modal; Boundary tab with interactive MapLibre + Terra Draw editor, area calculation, copy boundary modals; Occurrences tab with 13-month slot schedule table.
    - `/boundaries` (`web/src/routes/Boundaries.tsx`): Boundary setup queue with overall completion bar, metric cards for worksites and accommodations, filterable queue table, direct draw actions, and camp boundary drawing modal.
    - Map components (`web/src/features/map`): `MapContainer` with satellite/streets switcher, API key setup prompt banner, OSM fallback; `PolygonEditor` with Terra Draw and Turf validity checks; `PlaceSearch` for Dubai / KSA geocoding.
- PHASE-03 (Import framework, master data import and salary structures):
  - Pure domain rules for payroll salary arithmetic (`fw.rules.payroll.salary`): fixed salary portion calculation, standard round-to-cents money rounding, upcoming 1st-of-month effective date computation, and salary delta computation.
  - Pure domain rules for workbook normalization and validation (`fw.rules.imports.normalizer`, `fw.rules.imports.validator`): text normalization, grade code year suffix stripping, controlled Staff Grade Description (SGD) aliases with unknown flag, cell semantics (`_` clears optional, blank preserves, error on clearing required), date range checks, intra-file natural key clash detection, and reporting line hierarchy issue detection (cycles, self-reference, multi-supervisor).
  - Database migration `0004_import_and_salary.py` adding `import_batches`, `import_rows`, and `employee_salary` tables with foreign keys and check constraints.
  - Imports module (`fw.modules.imports`): Code-driven single source of truth `SHEET_REGISTRY` covering 14 sheets, dynamic Excel template generator (`tools/generate_import_template.py` and `generator.py`), multipart/raw workbook parser with composite same-file foreign key resolution, preview engine with field-level diffs (`old -> new`), atomic multi-sheet commit in dependency order, user provisioning for web roles, and guarded safe rollback (`POST /imports/{id}/rollback`).
  - Payroll module (`fw.modules.payroll`): Effective-dated worker salary structure management, revision history, and query services.
  - Web API endpoints mounted under `/api/v1`:
    - Imports: `GET /imports/template`, `POST /imports`, `GET /imports/{id}/preview`, `POST /imports/{id}/commit`, `POST /imports/{id}/rollback`, `GET /imports/{id}/errors.xlsx`, `GET /imports`.
    - Salary: `GET /employees/{id}/salary`, `POST /employees/{id}/salary`, `GET /salary-structures`.
  - React Web Dashboard views:
    - `/imports` view (`web/src/routes/Imports.tsx`): Excel upload zone, cell rule guide, preview summary metrics, filterable rows with status badges and visual diffs, error report generator, batch history with safe rollback.
    - `/salary-structures` view (`web/src/routes/SalaryStructures.tsx`): List of workers with current salary structure, standard hours, active fixed salary portion, last change date and difference delta, revision history drawer, and salary revision modal.
    - Employee Detail (`web/src/routes/EmployeeDetail.tsx`): New Salary tab displaying active structure, last change badge, and revision history.
  - ADR-013: Import pipeline framework, registry single-source, and salary structures.
  - Automated demo script for Phase 03 (`backend/tools/demo_phase03.py`).
- PHASE-02 (Settings, time rules and calendars):
  - Pure domain rules resolver for time rules (`fw.rules.time_rules`): scope hierarchy (`EMPLOYEE > TEAM > DRIVERS > COMPANY`), manager relationship weighting (`SUPERVISOR > SUPERINTENDENT > ENGINEER`), specificity (`OUTDOOR_ONLY` / `INDOOR_ONLY` > `ALL`), and field-level inheritance with full explainability.
  - Verification of the client 5-point planned schedule calculation: 05:00 / 06:00 / 0:30 / 15:30 / 17:00 => 12:00 total (720 min), 09:00 worked (540 min).
  - Database migration `0003_settings_and_time_rules.py` adding `time_rules`, `public_holidays`, and `consent_policies` tables with foreign keys and check constraints; seeded catalog settings, default company time rule, statutory public holidays (AE & SA), and consent policy v1.
  - Settings service & schemas supporting effective-dated updates (closing prior active records at `new_effective_from - 1 day`), setting history tracking, and time rule CRUD with scope protection for Engineers.
  - Explainer API endpoint `GET /time-rules/resolve` returning effective schedule, planned total/worked minutes, standard hours adjustments, winning primary rule, and field-level source traces.
  - Public holidays endpoints (`GET /public-holidays`, `POST /public-holidays`, `DELETE /public-holidays/{id}`) and consent policy endpoints (`GET /consent-policies`, `POST /consent-policies`).
  - Web Dashboard Settings view (`web/src/routes/Settings.tsx`): 7 tabs (Company Settings with effective-dated edit modal & history drawer, Time Rules table with create modal, Resolver Check Tool with visual 5-point schedule & candidate trace, Public Holidays, Budget-Only Staff Types checklist, Default Password policy, and Consent Notice publisher).
  - ADR-012: Time rules resolver hierarchy, field inheritance, and scope.
  - Automated demo script for Phase 02 (`backend/tools/demo_phase02.py`).
- PHASE-01 (Access and people):
  - Pure domain rules for hierarchy validation: cycle prevention in directed management graph, single supervisor constraint, and transitive descendant scope resolution (`fw.rules.hierarchy`).
  - Pure password policy rules: default password detection, strength validation, and expiration/locking after `default_password_max_days` (`fw.rules.password`).
  - Database migration `0002_access_and_people.py` introducing `audit_logs`, `users`, `user_sessions`, `employees`, `employee_reporting_lines`, `employee_grade_history`, `groups`, `zones`, `accommodations`, `employee_documents`, `registered_devices`, and `company_setting_values`.
  - Identity module with Argon2id password hashing, rotating refresh token sessions in httpOnly cookies, forced password change on default password, and Admin reset-to-default capability.
  - Org module providing Employees CRUD with optimistic locking (`version`), bulk update of operational settings, Grade Code change tracking, reporting lines management, groups/zones/accommodations, and documents/devices tracking.
  - Audit module recording append-only audit entries on all state-changing actions with actor, diff, entity_id, and timestamp.
  - Full Web API routers mounted under `/api/v1` for Auth, Employees, Users, Org Entities, Devices, and Audit Logs.
  - React Web Dashboard additions: Login view with forced password change flow, role-filtered Shell navigation, Employees table with supervisor grouping and bulk update modal, Employee Detail view with Profile/Hierarchy/Documents/Device/History tabs, Users Admin view, and Audit Log viewer.
  - ADR-011: Transitive reporting scope resolution and session token rotation.
  - Fictional seed script (`tools/seed_phase01.py`) and automated demo script (`tools/demo_phase01.py`).
- PHASE-00 (Foundation):
  - Monorepo structure (`backend/`, `web/`, `infra/`, `tools/`).
  - Docker Compose environment with PostGIS 16-3.4, FastAPI API container, Procrastinate worker, Vite/React web container, and Mailpit mail catcher.
  - Root `.env.example` and developer onboarding `README.md`.
  - Backend FastAPI app factory with `/health` (liveness) and `/health/ready` (database readiness).
  - Pydantic v2 settings with `DEPLOYMENT_COUNTRY` validation (`AE` or `SA`).
  - Async SQLAlchemy 2.0 session factory and Alembic migration baseline with PostGIS extension.
  - `core` shared libraries: RFC 7807 problem details error handling, UTC `Clock` port/adapters, JSON `structlog` logging, and domain event bus.
  - Country rule packs Protocol and implementations for UAE (`AE`) and Saudi Arabia (`SA`).
  - Architecture layers contract enforcement via `import-linter` (9 modular monolith layers + pure rules contract).
  - React 18 + Vite + TypeScript frontend shell with TanStack Router, Tailwind CSS, and OpenAPI code generator (`openapi-typescript`).
  - CI workflow (`.github/workflows/ci.yml`) covering linting, type-checking, architecture contract verification, database migration rollback, and web build.
  - PR template (`.github/pull_request_template.md`).
  - Full dependency verification audit in `docs/17-dependencies.md` and ADR 010.
- Documentation pack for Field Worker Tracker: requirements reference, 15 numbered docs, 6 design docs, 14 phase plans with context packs and checklists, decision register, ADRs 001-009, legal/compliance drafts, import template v1.0.
- Agent rules and skills (architecture, conventions, time and money, documentation, safety, dependencies, phase workflow; add-module, add-endpoint, add-synced-entity, db-migration, write-adr, import-column, add-dependency, start-phase, finish-phase).
### Decisions captured
- See `docs/decisions/decision-register.md` and the answers logs in `docs/reference/`.
