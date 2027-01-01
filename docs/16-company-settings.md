# 16 - Company Settings Catalog & Configuration Guide

This document is the definitive reference for all effective-dated company configuration parameters in Field Worker Tracker (FWT). It defines the parameter keys, supported data types, default values, country scopes, and operational business rules governing their behavior.

---

Status column: SEEDED / GIVEN_BY_CLIENT / PROPOSED_DEFAULT rows are created by the migrations and are the rows of the import template's Company_Settings sheet (`DEFAULT_COMPANY_SETTINGS`). Rows marked **Not seeded** have no row until an Admin sets one; the code then uses the default shown. Checked against the code on 25 Nov 2026. **Only Admin changes settings** (new effective-dated values); every role can read them (DEC-67).

## 1. Architecture & Precedence

All company settings are stored in the `company_setting_values` table and managed through the `SettingsService`. Every setting is **effective-dated** (`effective_from`, `effective_to`), allowing policies and provision rates to evolve without distorting historic payroll runs or past attendance records.

### Resolution Precedence
When resolving a setting for a worker, worksite, or process:
1. **Direct Entity Override** (e.g. Worksite `salary_revision_code` or Employee `weekly_off_day`) takes highest priority.
2. **Country-Specific Setting**: A setting matching the worker's or worksite's operating country (`country = 'AE'` or `country = 'SA'`) with `effective_from <= target_date` (ordered by `effective_from DESC`).
3. **Global Setting**: A fallback setting where `country IS NULL` with `effective_from <= target_date`.
4. **Hardcoded System Default**: Safe fallback defined in service code if the setting key is missing.

---

## 2. Settings Catalog

### 2.1 Financial, Overtime & Provisions

**Who can see them (audit 2026-12-01 H2, owner 2 Dec 2026):** every key in this table except `currency` and `default_salary_revision_code` is Admin-only to read as well as to write (API and web). The list is `PAY_SETTING_KEYS` in `fw/rules/settings_visibility.py`; a new pay or cost key goes there too.

| Setting Key | Data Type | Default Value | Unit | Country Scope | Status | Business Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `currency` | string | `AED` (AE), `SAR` (SA) | — | Country | GIVEN_BY_CLIENT | ISO 4217 currency symbol used for payslips, payroll runs, tenders, and job budgets. A payroll run stores it (`currency`); the web shows every amount through one formatter as "AED 1,234.56", with the run's currency or the country's (v1.16.0). |
| `standard_ot_divisor_hours` | decimal | `208` | hours | Global | GIVEN_BY_CLIENT | Monthly standard hours divisor used to derive hourly base rate for overtime calculations (`basic_salary / 208`). |
| `ot1_multiplier` | decimal | `1.25` | ratio | Global | GIVEN_BY_CLIENT | Overtime multiplier applied to normal working day excess hours (`1.25x`). |
| `ot2_multiplier` | decimal | `1.50` | ratio | Global | GIVEN_BY_CLIENT | Overtime multiplier applied to weekly rest day (OT2 weekday) and public holiday hours (`1.50x`). |
| `hr_overhead_rate` | decimal | `0.05` | fraction | Global | GIVEN_BY_CLIENT | Corporate HR management and administrative overhead applied to total labor cost in job costing (5%). |
| `provision_visa` | decimal | `132.00` | currency/mo | Global | GIVEN_BY_CLIENT | Monthly amortized visa and residency permit accrual provision per employee. |
| `provision_air_ticket` | decimal | `65.00` | currency/mo | Global | GIVEN_BY_CLIENT | Monthly air ticket allowance provision per employee for annual repatriation travel. |
| `provision_uniform` | decimal | `30.00` | currency/mo | Global | GIVEN_BY_CLIENT | Monthly uniform, safety gear, and PPE allocation provision per employee. |
| `provision_accommodation` | decimal | `550.00` | currency/mo | Global | GIVEN_BY_CLIENT | Monthly base camp housing and camp facility provision per accommodated employee. |
| `provision_medical` | decimal | `65.00` | currency/mo | Global | GIVEN_BY_CLIENT | Monthly mandatory health insurance and medical services provision per employee. |
| `gratuity_days_per_year` | integer | `30` | days | Global, per country | GIVEN_BY_CLIENT | Statutory end-of-service gratuity entitlement days credited per completed year of service. Gratuity = basic / 365 × this. Read by payroll, the salary list, salary revisions and the job budget (before v1.107.0 they used a fixed 30). |
| `leave_salary_divisor` | integer | `12` | months | Global, per country | GIVEN_BY_CLIENT | Annual leave salary provision divisor across payroll months. Leave salary = basic / this (before v1.107.0 a fixed 12). |
| `default_salary_revision_code` | string | `(none)` | code | Country | PROPOSED_DEFAULT | Default salary revision code used to look up grade hourly rates for worksites that have not specified an explicit revision code. **Not seeded.** When unset, budgets use the worksite's revision code, else the country's latest active revision. |

---

### 2.2 Working Hours & Scheduling Defaults

| Setting Key | Data Type | Default Value | Unit | Country Scope | Status | Business Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `default_weekly_off_day` | string | `SUNDAY` (AE), `FRIDAY` (SA) | — | Country | GIVEN_BY_CLIENT | Default weekly rest day assigned to employees upon initial onboarding or import if not explicitly specified. |
| `standard_hours_default` | decimal | `8.0` | hours | Global | GIVEN_BY_CLIENT | Default contractual standard daily working hours used when employee salary structure is not yet assigned. |
| `planned_workday_hours` | decimal | `9.0` | hours | Global | GIVEN_BY_CLIENT | Default expected daily operational window including work and unpaid midday break. |
| `reassignment_min_notice_days` | integer | `3` | days | Global | PROPOSED_DEFAULT | Advance notice required before an operational shift or replacement reassignment can be dispatched. |
| `occurrence_horizon_months` | integer | `13` | months | Global | PROPOSED_DEFAULT | Number of months into the future for which recurring contract job slots are automatically materialized. |
| `roster_materialise_weeks` | integer | `4` | weeks | Global | PROPOSED_DEFAULT | ADR-032: Base Planner templates become scheduled work from tomorrow to this many weeks ahead (1-26). Owner decision 25 Nov 2026. |
| `budget_only_staff_types` | JSON array | `["Project Manager", "HSE Engineer", "QA/QC Engineer", "Irrigation Engineer"]` | list | Global | PROPOSED_DEFAULT | Job staff grades budgeted on contract items but excluded from field occurrence generation and worker planning grids. Actual cost is credited equal to planned cost in job costing. On Excel import, intersected case-insensitively with resolved staff grades across active employees and job items; any previously saved roles not currently in active records remain visible as removable chips in Settings and apply automatically if matching staff/jobs are added. |

---

### 2.3 Attendance, Geofencing & Tracking Parameters

| Setting Key | Data Type | Default Value | Unit | Country Scope | Status | Business Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `default_accommodation_start` | string | `05:00` | HH:MM | Global | PROPOSED_DEFAULT | Baseline planned departure time from accommodation camp when no scoped TimeRule specifies camp departure. **Not seeded:** no row exists until an Admin sets it (Settings or the Company_Settings import sheet); the code uses the default shown. Time rules (DEC-03) normally supply these times. |
| `default_first_site_start` | string | `06:00` | HH:MM | Global | PROPOSED_DEFAULT | Baseline planned arrival and work commencement time at first worksite when no scoped TimeRule specifies site start. **Not seeded:** no row exists until an Admin sets it (Settings or the Company_Settings import sheet); the code uses the default shown. Time rules (DEC-03) normally supply these times. |
| `default_break_minutes` | integer | `30` | minutes | Global | PROPOSED_DEFAULT | Baseline fallback unpaid midday lunch/rest break duration deducted from on-site elapsed time when neither worker salary structure break nor seasonal time rule specifies a break. **Not seeded:** no row exists until an Admin sets it (Settings or the Company_Settings import sheet); the code uses the default shown. Time rules (DEC-03) normally supply these times. |
| `default_last_site_end` | string | `15:30` | HH:MM | Global | PROPOSED_DEFAULT | Baseline planned work finish and departure time from last worksite when no scoped TimeRule specifies site end. **Not seeded:** no row exists until an Admin sets it (Settings or the Company_Settings import sheet); the code uses the default shown. Time rules (DEC-03) normally supply these times. |
| `default_accommodation_end` | string | `17:00` | HH:MM | Global | PROPOSED_DEFAULT | Baseline planned arrival time back at accommodation camp when no scoped TimeRule specifies camp return. **Not seeded:** no row exists until an Admin sets it (Settings or the Company_Settings import sheet); the code uses the default shown. Time rules (DEC-03) normally supply these times. |
| `grace_period_minutes` | integer | `10` | minutes | Global | PROPOSED_DEFAULT | Leniency window for late arrival or early departure before attendance status flags a discrepancy. |
| `explanation_limit_worked_minutes` | integer | `15` | minutes | Global, per country | OWNER (2 Jan 2027) | Worked time more or less than required by more than this: approval waits for the supervisor's explanation (DEC-95). |
| `explanation_limit_start_minutes` | integer | `15` | minutes | Global, per country | OWNER (2 Jan 2027) | Start (first site entry; a driver's accommodation departure) earlier or later than planned by more than this: explanation needed. |
| `explanation_limit_end_minutes` | integer | `15` | minutes | Global, per country | OWNER (2 Jan 2027) | End (last site exit; a driver's accommodation return) earlier or later than planned by more than this: explanation needed. |
| `explanation_limit_break_minutes` | integer | `15` | minutes | Global, per country | OWNER (2 Jan 2027) | Break longer or shorter than planned by more than this: explanation needed. |
| `allow_outside_locations_for_testing` | boolean | `false` | — | Global | OWNER (3 Jan 2027, DEC-97) | **Testing only** (client feedback 22 Dec 2026: "a testing option for locations outside the UAE and Saudi Arabia"). `true`: My Location on the boundary editor works anywhere, and a boundary outside the country (boundary import, master import) gets no `OUTSIDE_COUNTRY` warning. Swapped longitude/latitude is still refused. The boundary editor shows a *Testing mode* banner while it is on. Keep `false` in normal use (migration 0046). |
| `shortfall_grace_applies` | boolean | `true` | - | Global | PROPOSED_DEFAULT | Payroll: a day's shortfall within the grace is not deducted; beyond it the whole shortfall counts (DEC-75, pending client confirmation). |
| `shortfall_rounding_minutes` | integer | `15` | minutes | Global | PROPOSED_DEFAULT | Payroll: only whole blocks of this many minutes below the plan are deducted, rounded down; 0 = every minute (DEC-75, pending client confirmation). |
| `paid_leave_types` | list | `["ANNUAL", "SICK"]` | list | Global (a country may have its own) | PROPOSED_DEFAULT | Payroll: approved leave of these types is paid; any other type (EMERGENCY, UNPAID, OTHER) is deducted as missed hours. Only known leave types are accepted (422 `INVALID_SETTING_VALUE`). Admin only to read and change; edited in Settings › Leave Types (DEC-78, pending client confirmation, C6). |
| `min_visit_minutes` | integer | `10` | minutes | Global | PROPOSED_DEFAULT | Minimum continuous presence duration inside a worksite geofence to register a legitimate `SiteVisit`. |
| `gap_flag_minutes` | integer | `15` | minutes | Global | PROPOSED_DEFAULT | Threshold of continuous missing location pings or disabled GPS during working hours that triggers a `TrackingGap`. |
| `max_transit_minutes` | integer | `90` | minutes | Global | PROPOSED_DEFAULT | Maximum expected travel duration between camp and worksites before transit is flagged as abnormal. |
| `geofence_circle_radius_m` | integer | `300` | meters | Global | PROPOSED_DEFAULT | Default geofence radius applied around representative coordinates when a worksite or camp lacks a polygon boundary. |
| `approach_polling_interval_s` | integer | `60` | seconds | Global | PROPOSED_DEFAULT | GPS capture interval used by worker mobile devices when approaching within 500m of a scheduled geofence. |
| `confirmation_polling_interval_s` | integer | `300` | seconds | Global | PROPOSED_DEFAULT | Periodic GPS heartbeat interval used by worker mobile devices during confirmed stationary site visits. |
| `day_close_delay_minutes` | integer | `120` | minutes | Global (a country may have its own) | PROPOSED_DEFAULT | How long day close waits after each country's midnight before closing the day that ended (planned days with no attendance become ABSENT, pending review; doc 05 §6b-2). The wait lets a phone upload the evening first, for example a night shift running past midnight. Default 120: day close at 02:00 local time. Whole minutes from 0 (at midnight) to 720; anything else is `422 INVALID_SETTING_VALUE`. Nothing is locked: a day is locked only when its payroll month is approved (owner, 11 Dec 2026; before then the value was stored but unused). |
| `alarm_lead_minutes` | integer | `30` | minutes | Global | PROPOSED_DEFAULT | Minutes before planned camp departure (`accommodation_start`) to schedule the mobile morning wake-up alarm (replaces legacy `day_plan_alarm_lead_minutes`). |
| `pending_visit_reminder_hours` | integer | `24` | hours | Global | PROPOSED_DEFAULT | Delay before unassigned site visits trigger an automated supervisor review alert. |
| `pending_visit_escalation_days` | integer | `3` | days | Global | PROPOSED_DEFAULT | Days before an open unresolved pending visit escalates to Engineer/Admin review. **Not seeded:** no row exists until an Admin sets it (Settings or the Company_Settings import sheet); the code uses the default shown. The import template's example row says 3 (it said 7 until v1.94.0). |

---

### 2.4 System, Sync & Security Defaults

| Setting Key | Data Type | Default Value | Unit | Country Scope | Status | Business Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `company_name` | string | `FieldWorkerTracker` | text | Global | PROPOSED_DEFAULT | Short company name prefix used in generated report filenames (`<Company>_<Report>_<Country>_<Period>.xlsx`). **Not seeded:** no row exists until an Admin sets it (Settings or the Company_Settings import sheet); the code uses the default shown. |
| ~~`default_password`~~ | — | — | — | — | RETIRED | **Retired as a setting on 2 Dec 2026 (DEC-72, migration 0035 deleted every version).** `PUT /settings/default_password` is `422 SETTING_RETIRED` and an import row for it is skipped. Since 7 Dec 2026 the company default password is back, but **not as a setting**: Settings › Passwords stores only its hash in `company_default_password` (DEC-74, migration 0036), so no settings read, import or audit can show it. |
| `default_password_max_days` | integer | `7` | days | Global | PROPOSED_DEFAULT | Days an account can stay on the **company default password** (new account, import, reset; DEC-74). Not changed by then: the next sign-in locks the account (`ACCOUNT_LOCKED`, `DEFAULT_PASSWORD_EXPIRED`) until Admin resets it. Setting a new default restarts the window. |
| `login_max_failed_attempts` | integer | `5` | attempts | Global | GIVEN_BY_CLIENT | Wrong passwords in a row (web and mobile) before the account is locked (DEC-66). |
| `login_lockout_minutes` | integer | `15` | minutes | Global | GIVEN_BY_CLIENT | How long the sign-in lock lasts; Admin can unlock earlier (DEC-66). |
| `schedule_sync_window_days` | integer | `30` | days | Global | PROPOSED_DEFAULT | Future time horizon in days synchronized down to worker mobile devices during cursor synchronization. |
| `live_active_window_minutes` | integer | `15` | minutes | Global | PROPOSED_DEFAULT | Time window in minutes within which the latest worker location ping is rendered as "Active/Online" on Live Map. |
| `document_expiry_lead_days` | integer | `30` | days | Global | PROPOSED_DEFAULT | Advance notification window before passport, residency visa, or driving license expiration triggers an HR alert. |
| `payroll_auto_run_delay_days` | integer | `5` | days | Global | PROPOSED_DEFAULT | Days after month-end before `POST /payroll/auto-run-check` (a manual Admin shortcut) creates a missing draft. Drafts are not created automatically (owner, 2 Dec 2026, audit H6). |
| `scope_site_worker_window_days` | integer | `31` | days | Global | PROPOSED_DEFAULT | DEC-57: a worker counts as "on my worksite" for the Employees list when they hold an active standing assignment there today, or have scheduled work there within this many days before or after today. **Not seeded:** no row exists until an Admin sets it (Settings or the Company_Settings import sheet); the code uses the default shown. |
| `max_location_accuracy_m` | integer | `100` | m | Global | SEEDED | Location events less accurate than this are kept but not used to decide an inside/outside verdict. |
| `clock_skew_tolerance_s` | integer | `120` | s | Global | SEEDED | Allowed difference between the phone clock and the server clock before an event is flagged. |
| `event_future_tolerance_s` | integer | `300` | s | Global | SEEDED | Events stamped further in the future than this are rejected. |
| `event_max_age_days` | integer | `7` | days | Global | SEEDED | Events older than this on upload are rejected. |
| `no_activity_alert_after_minutes` | integer | `60` | min | Global | SEEDED | A scheduled worker with no events for this long during the working day raises an alert. |
| `stale_device_hours` | integer | `24` | h | Global | SEEDED | A registered phone silent for this long is shown as stale. |
| `location_policy_version` | integer | `1` | — | Global | SEEDED | Version of the location consent policy the phone must accept (`/mobile/policy/location`). |
| `map_loads_soft_limit_month` | integer | `7200` | per month | Global | SEEDED | Google Maps soft limit for map loads per month: 80 % of the daily quota over 30 days (runbook 08, ADR-033). |
| `geocodes_soft_limit_month` | integer | `2400` | per month | Global | SEEDED | Google geocoding soft limit per month (runbook 08, ADR-033). |

---

## 3. Managed lists (DEC-60, amended 23 Nov 2026)

Staff types (Staff Grade Description, "Designation") and grade codes are managed lists, not settings, but they are shown under **Settings → Managed Lists**:
- Staff type and grade dropdowns are plain dropdowns of the active values; the record's current value stays selectable, marked "(not in list)" when it has left the list.
- **Staff types:** only an Admin adds, deactivates and reactivates them, in Settings → Managed Lists. Duplicates (ignoring case and spaces) are refused; a near spelling or known alias asks "Did you mean …?" and needs "Add anyway". Deactivated values leave the dropdowns; records that use them keep them. Never deleted; audited. Imports never add a staff type (an unknown one is an error).
- **Grade codes** come only from salary revisions: the list is every base code (`G3C`) with a line in an active salary revision, and it follows the revisions automatically. To add a grade, add a line for it to a revision. Settings shows the grade list read-only.
- `budget_only_staff_types` is chosen from the staff type list (Settings > Budget-Only Roles shows the active list). A saved value that is not in the list (for example "QA/QC Engineer" from a settings import) is flagged "Not in the staff type list": Admin can add it to the list, Admin or Engineer can remove it (v1.16.0).
- **Grade level of a designation** (client feedback, 22 Dec 2026): the Admin can map a staff type to a grade level (Settings → Managed Lists, *Grade level*), e.g. Team Leader → G3. Its Grade Code dropdowns (new employee, the employee's profile details, a job item's planned grade) then offer only that level and the adjacent ones (G2, G3 and G4): the next existing level below and above. *Any grade* (no level) offers every grade, as before. The seed designations start with the levels the owner confirmed (DEC-92: G1 Gardener Helper and Hand Watering, G2 Gardener Expert and the technicians, G3 Team Leader, G5 Foreman Without DL and Supervisor, G6 Foreman With DL, G7 Superintendent, G11 Admin, G16 the engineers and Commercial - QS, G20 Project Manager); migration 0042 and Reset database set them. A record's current grade stays selectable. It filters the dropdowns only; imports and existing records are not checked against it.
- **Roles of a designation** (owner, 2 Jan 2027; client feedback 22 Dec 2026, DEC-94): Settings → Managed Lists, *Roles*, one tick per role (Worker, Supervisor, Superintendent, Engineer). The new-employee form lists a designation only for its roles, and the API and the import refuse other pairs (`DESIGNATION_NOT_FOR_ROLE`). None ticked: every role. Seed defaults (migration 0043, Reset database): Worker = Gardener Helper, Gardener Expert, Gardener - Hand Watering, Team Leader, Irrigation Technician, Palm Tree Technician; Worker and Supervisor = Foreman With DL, Foreman Without DL; Supervisor = Supervisor; Superintendent = Superintendent; Engineer = Irrigation, Landscaping and HSE Engineer, Commercial - QS, Project Manager, Admin. *Designated Driver* is fixed: Workers, Supervisors and Superintendents only.
- Reset database clears both lists and re-seeds the staff types; the grade list comes back with the next salary revision.

**Groups and zones** are not managed lists, but the worksite forms (Add Worksite, worksite edit) offer "Other – add new…" in their dropdowns to Admin only (DEC-61; Admin and Engineer in v1.14): a group needs only its name (the next free 3-digit code is given), a zone its code and name, with the same duplicate and "Did you mean …?" checks.

## 4. Editing and Overriding Company Settings

Settings can be managed and reviewed via two mechanisms:
1. **Settings Screen in Web Dashboard**: Navigate to `/settings` to inspect active values, audit changes, and update keys.
2. **Bulk Import Template (`Company_Settings` sheet)**:
   - Administrators can download the comprehensive Excel import template from `/imports`.
   - The `Company_Settings` sheet is pre-populated with example rows for all catalog settings above.
   - Re-uploading this sheet applies effective-dated updates to settings idempotently.

## 5. Countries (DEC-73, owner 7 Dec 2026)

### 5.1 The list (Settings › Countries, DEC-96)
Since v1.108.0 every country the system supports is a row of the **`countries` table** (migration 0045 created it with the two below). Before, it was a fixed list in `backend/src/fw/rules/countries.py` (DEC-73), which now only holds the seed and the copy each process uses.

| Field | AE | SA | Used for |
|---|---|---|---|
| `code` | AE | SA | stored on employees, worksites, public holidays, salary revisions, payroll runs, time rules and country-scoped settings. Never changes |
| `name` / `short_name` | United Arab Emirates / UAE | Saudi Arabia | every country picker and label on the web |
| `currency_code` | AED | SAR | salary, payslips and payroll amounts; the `currency` setting of a new country |
| `currency_symbol` | AED | SAR | labels every amount on the web in that currency (v1.109.0; the currency code until the Admin sets one). Exports and payroll runs keep the currency code |
| `time_zone` | Asia/Dubai | Asia/Riyadh | each country's "today", day close at its own midnight, event times |
| `weekly_off_day` | SUNDAY | FRIDAY | anyone without their own weekly off; the `default_weekly_off_day` setting of a new country |
| `map_bounds` | 51.0–56.6 E, 22.4–26.4 N | 34.4–55.8 E, 16.2–32.3 N | the boundary checks (`SWAPPED_AXES`, `OUTSIDE_COUNTRY`) on the server and in the web editor; empty: no check |
| `is_active` | yes | yes | an inactive country leaves every picker, the daily jobs and the allowed values; its records keep it |

Everything reads the active list:
- the server: time zones, currencies, map areas, the planners' holiday lists, the daily jobs per country, the payroll auto-run loop, `DEPLOYMENT_COUNTRY`;
- **request checks:** an unknown or inactive country code is refused with `422` naming the allowed ones. This covers employees, worksites, time rules, public holidays, settings, salary revisions, payroll runs and the budget and job-item checks;
- the **import template**: the allowed values of every `country` column;
- the **database**: `employees`, `worksites` and `public_holidays` have foreign keys to `countries`;
- the **web**: loaded from `GET /api/v1/countries` after sign-in.

The API reloads the list after every change; the worker at the start of every pass (at most a minute later).

### 5.2 Which country applies
- **The employee's country** decides their time zone and "today", public holidays (OT2), time rules (their country's plus the *All countries* rules), default weekly off, currency and payroll run. An employee on a site in another country still follows their own country.
- **The country of the day** (DEC-86): a worker moved to another country follows the new one from the move's date (always the 1st of a month) and the old one for every day before it. Recalculating a past day, a phone event that arrives late, day close, the payroll month's run and its attendance lock, attendance times and the attendance reports all use the country of that day. The move is made on the Employee page (Profile › *Move to another country*, Admin) with the salary in the new currency; a plain edit doesn't change an existing worker's country. A country **entered by mistake** is corrected instead (DEC-87: Profile › *Correct the country*, or the import), only while the worker has no attendance, phone events, approved payroll or move: then every day reads the corrected country.
- **The worksite's country** decides the `PUBLIC_HOLIDAY` warning when a day is checked for that site, the eligible-worker count in the worksite wizard, the budget currency, and the country filter in reports and budgets.
- **Different countries are allowed, with a warning, never a block:**
  - **both planners:** a worker from another country is offered after the site's own country, marked *Country differs*, and a warning toast appears when they are added;
  - **the reassignment preview:** the same warning;
  - **the worksite wizard:** next to a supervisor from another country, and on the review step;
  - **the master import:** a `Worksite_Supervisors` row gets a `COUNTRY_MISMATCH` warning;
  - **the planner assignments import:** a row warning.

### 5.3 Adding, editing and deactivating a country (Admin)
**Settings › Countries** (Admin; doc 10), on `POST /api/v1/countries` and `PATCH /api/v1/countries/{code}`.
- **Add:** code (two letters), name, short name, currency code and symbol, time zone (IANA), weekly off, map area (optional), and **the country to copy from**. The new country starts with **every company setting** of that country (same values and dates) and its **company and drivers time rules**; its own currency and weekly off replace the copied ones. Worksite and employee time rules, public holidays and salary revisions aren't copied: they belong to the other country's sites, people and calendar.
- **Edit:** name, short name, currency symbol, weekly off, map area and order any time. The **currency code and time zone** only while no employee, worksite or payroll run uses the country (`409 COUNTRY_IN_USE`): changing them would change past pay and past days. The code never changes.
- **Deactivate:** refused for AE (the default country) and while active employees or worksites use it (`409 COUNTRY_IN_USE` with the counts). Reactivating is always allowed.
- Every change is audited (`COUNTRY_ADDED`, `COUNTRY_UPDATED`, `COUNTRY_DEACTIVATED`, `COUNTRY_REACTIVATED`).
- **Settings › Reset database** puts the list back to AE and SA.

### 5.4 One server for every country (owner, 7 Dec 2026, DEC-74)
There is one server for all countries (DEC-54's separate Saudi server is dropped). What used to follow the server's own country (`DEPLOYMENT_COUNTRY`, audit **L3**) now follows each country:
- **Day close and pending visits** run for every country in the list, each after that country's own midnight (`day_close_AE`, `day_close_SA`, …; Settings › System lists each one). Day close waits `day_close_delay_minutes` after it (default 120), with the country's own value when it has one.
- **Accommodation boundaries** (no country of their own) are checked against every country's area: inside any one is fine.
- The **lockout message** names its time zone ("UAE time") instead of "site time".

`DEPLOYMENT_COUNTRY` is now only the server's **home country**: the time zone of the other daily housekeeping jobs (roster roll-out, document expiry, retention, archive), the default "today" for screens that don't pick a country, and the fallback for a worksite import row without a country. Country stays a rule selector for each record, never a filter on who can see it.

