# 03 - Business Rules

Rule IDs (BR-...) can be cited in code comments and PRs. Rules marked **[DEC-nn]** depend on a decision in `decisions/decision-register.md` and must be implemented behind a setting.
Detailed algorithms live in docs 04, 05 and 06.

## 1. Conventions
- **BR-CV-01** All instants are stored in UTC. The **work date** is the local calendar date in the site's country time zone (`Asia/Dubai` AE, `Asia/Riyadh` SA). Shifts crossing local midnight are out of scope for v1: flag `CROSSES_MIDNIGHT` for review.
- **BR-CV-02** Durations are whole minutes. **Variation = Actual - Planned**; negative means shortfall. Use this signed convention everywhere.
- **BR-CV-03** Money is `numeric(14,2)`, rounded half-up at the line level. Rates may keep more precision internally (e.g. hourly rate to 6 dp) but displayed and stored amounts are 2 dp.
- **BR-CV-04** `is_active=false` replaces deletion for referenced records. Only Admin may hard-delete, and only if nothing references the record.
- **BR-CV-05** Every state change is audited (actor, action, entity, safe diff, reason, UTC time).
- **BR-CV-06** Editable records have a `version` integer. Updates must send the version; a mismatch returns `409`.

## 2. Employees and hierarchy
- **BR-EM-01** Tally ID is the business key, unique, text. Names are never relationship keys.
- **BR-EM-02** Operational **role** is separate from **Grade Code** and **Staff Grade Description**.
- **BR-EM-03** Grade Code selects the salary line. SGD matches workers to Job Items. There is no mapping table between them.
- **BR-EM-04** SGD values come from the managed staff-type list (DEC-60): only Admin adds, deactivates or reactivates a value; a near spelling or known alias (`Gardner Helper` -> `Gardener Helper`) asks "Did you mean ...?". Imports never add a staff type: an unknown value is an error. (Owner, 1 Dec 2026) A deactivated value is **retired**: it can't be chosen for new records, and existing records keep it. Filters on staff type or grade list the values present in the data being filtered, retired ones marked "(retired)"; only create and edit dropdowns use the active list (plus the record's own value). The last active staff type can't be deactivated (`LAST_ACTIVE_VALUE`), and the confirm before deactivating shows how many active employees and job items use the value and whether it is in the budget-only roles setting.
- **BR-EM-05** Reporting lines are links `(employee, manager, relationship)`. A worker has **exactly one supervisor**; superintendents and engineers attach to supervisors only, and workers inherit them **[DEC-10]**. What a person sees is worksite-based: a supervisor sees their assigned worksites, superintendents and engineers their supervisors' worksites **[DEC-57]**.
- **BR-EM-06** Hierarchy validation: no self-link; no cycles; managers must exist and be active; at most one SUPERVISOR per employee.
- **BR-EM-07** Changing an employee's Grade Code records a history row (old, new, who, when, reason, effective date).
- **BR-EM-08** `is_driver` marks drivers. A driver's work time runs from accommodation departure to accommodation return and their transit counts as productive.
- **BR-EM-09** Weekly off day: each employee can have their own; if blank, the country's default weekly off day setting applies **[DEC-21]**.
- **BR-EM-10** Bulk update is allowed for accommodation, break minutes and weekly off day, in scope, with one audit entry per employee.
- **BR-EM-11** Every employee, worksite and salary revision carries a **country** (AE or SA). The country decides the time zone, holidays, currency and salary scale used for that record, from the one country list (doc 16 §5) **[DEC-34, DEC-73]**.

## 3. Worksites and Job Items
- **BR-JB-01** One Worksite = one job number = one boundary. Format: 2 digits + letter (A outdoor, B indoor, C water feature) + 5 digits, one number per record, no hyphens or combined numbers. `is_outdoor` is an explicit Y/N on the worksite.
- **BR-JB-02** All Job Items of a Worksite share its boundary. A Job Item is unique by (worksite, sub_item_code).
- **BR-JB-03** `staff_grade_description` is required on a Job Item and must be in the controlled list.
- **BR-JB-04** Frequency is structured: `frequency_unit` (WEEK/MONTH/QUARTER/YEAR) x `occurrences_per_period` x `period_interval`. Free-text frequencies are normalized at import (see 11).
- **BR-JB-05** `hours_per_occurrence_per_staff` is the time **each** worker must give per occurrence. It is never divided among workers. Example: 3 workers x 9 h = 27 man-hours.
- **BR-JB-06** Expected activities and annual hours are **calculated by the system** from the structured frequency (6 per week = 6 x 52, monthly = 12, quarterly = 4, 3 per year = 3). Figures declared by the client are optional and informational; a difference is shown as info and the calculated value is used.
- **BR-JB-07** Staff types listed in the company setting **budget-only staff types** (HSE Engineer, Project Manager, Irrigation Engineer...) exist only for the budget: never scheduled, never tracked. The list is pre-filled with the distinct staff types found in job items **[DEC-09, DEC-48]**.
- **BR-JB-08** Renewal reference (R1, R2) is a label. It never selects a salary revision.
- **BR-JB-09** The boundary is set after import through the map UI. A Worksite without a boundary cannot be synced to phones and shows a "no boundary" warning in the scheduler.
- **BR-JB-10** Group and Zone are normalized entities linked by code.
- **BR-JB-11** `deployment_type`: **PERMANENT** = a worker assigned to this job on a day does only this job that day (no other assignment may be added that day); **REMOTE** = a worker can take several jobs in a day while assigned hours do not exceed the day's capacity **[DEC-36]**.
- **BR-JB-12** Suggestions: workers whose **grade group** (G1 to G7) equals the job item's planned grade group are eligible, exact staff type first. Empty list = neutral message. Assignment is done in the system **[DEC-52]**.

## 4. Scheduling (summary - see 04)
- **BR-SC-01** Occurrences are generated from frequency and the active period; low-frequency occurrences get their dates assigned manually.
- **BR-SC-02** Suggestions list workers of the job item's grade group (G1 to G7), exact staff type first (BR-JB-12). A user confirms assignments.
- **BR-SC-03** A worker may have several assignments per day, each with its own sequence and hours. The scheduler shows total assigned hours, not elapsed time.
- **BR-SC-04** Temporary reassignment: requested by Supervisors, Superintendents, Engineers or Admin **at least `reassignment_min_notice_days` (3) days ahead** and **approved by an Engineer, Superintendent or Admin** before it takes effect. Original assignments are preserved **[DEC-43, DEC-10]**.
- **BR-SC-05** Leave: the supervisor records the request, an Engineer, Superintendent or Admin approves; approved leave blocks assignment and marks affected slots TO BE COVERED. Leave never changes pay; the system counts leave taken **[DEC-46]**.
- **BR-SC-06** Server-side validation rejects duplicates and hard conflicts, and warns on soft ones.
- **BR-SC-07** Planning is a recurring weekly blueprint (**Base Planner** templates, filled into the schedule `roster_materialise_weeks` ahead) plus **standing assignments**, adjusted day by day in the **Operational Planner** and viewed as a weekly **roster**; assigned hours are shown against each worker's standard hours **[DEC-42, ADR-032]**.
- **BR-SC-08** Public holidays: work is scheduled as normal and the holiday is shown on the day; hours worked on a holiday are OT2, and the worker's phone gets a normal working day flagged as a holiday **[ADR-032, DEC-01, DEC-70]**. A holiday or weekly off not worked is a paid day off: never absent, never deducted **[DEC-89]**. Weekly off and leave apply only where they exist and are skipped. Uncovered slots are marked TO BE COVERED (no automatic relief).

## 5. Events and attendance (summary - see 05)
- **BR-AT-01** Raw events are immutable. The server never edits event time or location.
- **BR-AT-02** The server verifies each ENTRY/EXIT/PING against the stored polygons with PostGIS. The device's claim is stored; the **server verdict** drives attendance.
- **BR-AT-03** Regular worker: `worked = (last site exit - first site entry) - effective break`. Inter-site travel stays inside the interval. Accommodation commute is excluded.
- **BR-AT-04** Driver: `worked = accommodation return - accommodation departure - effective break` **[DEC-49]**.
- **BR-AT-04a** A driver's plan on a day with assigned work is the **planned** camp-to-camp day minus the break (Drivers rule; e.g. 05:30 to 18:30, break 60 = 720 min), not the site jobs' hours, so shortfall compares like with like **[DEC-76]**.
- **BR-AT-05** Grace: if shortfall <= grace minutes the requirement counts as satisfied; actual time and shortfall are unchanged and `grace_applied` is recorded.
- **BR-AT-06** Planned times come from the most specific **time rule** in force on the work date: employee, then team (supervisor/superintendent/engineer link), then drivers, then company, with a narrower `applies_to` (outdoor/indoor) winning over ALL; the company default times fill any point no rule sets. The break is the crew break on the worker's salary row, else the time rule's break, else the company default break. A job item's break override is shown only and never used. The value used and its source are saved with each calculation, and the phone's day plan uses the same resolution **[DEC-03, DEC-41, DEC-70]**.
- **BR-AT-07** Business status: PRESENT / PARTIAL / ABSENT. Review status: AUTO / PENDING_REVIEW / APPROVED / REJECTED (returned for correction). They are separate fields.
- **BR-AT-08** A tracking gap is recorded and flagged; it never changes worked time automatically. The report shows **unaccounted time** = tracking-off minutes inside the shift span minus the break minutes used, so location off during the break is not penalised **[DEC-04]**.
- **BR-AT-09** Any recalculation creates a new immutable calculation version; approvals point to the version they approved.
- **BR-AT-10** Inferred information (exit inferred from last ping, interpolated movement) is always labelled INFERRED **[DEC-05]**.
- **BR-AT-11** Comment types: EXPLANATION, OVERTIME_JUSTIFICATION, ATTENDANCE_CORRECTION, DISCIPLINARY_NOTE, PENDING_VISIT_EXPLANATION, OPERATIONAL, REVIEW_NOTE **[DEC-33]**. Comments never change events or master data.
- **BR-AT-12** Each calculation also stores the movement split: shift span, productive, transit and idle minutes (see 05 section 6b) **[DEC-28]**.
- **BR-AT-13** The planned schedule has five points: accommodation start, first-site start, break, last-site end, accommodation end. Planned total time = accommodation end - accommodation start; planned worked time = last-site end - first-site start - break **[DEC-41]**.
- **BR-AT-14** Supervisors, superintendents and engineers are tracked by **site visits** like workers. Only **drivers** use accommodation-to-accommodation time **[DEC-49]**.
- **BR-AT-15** Only rows with a variation beyond grace, a review flag, or overtime need review; the Engineer approves those. Clean rows are automatic **[DEC-43]**.
- **BR-AT-16** Workers without company accommodation have no accommodation times; planned and actual accommodation columns show n/a and total time = first site to last site.

## 6. Payroll and cost (summary - see 06)
- **BR-PY-01** Pay comes from the worker's own **salary structure** (effective-dated; changes apply from the next month). Grade code is not used for pay. Grade revisions are for the job budget only **[DEC-06, DEC-37]**.
- **BR-PY-02** Gratuity = Basic / 365 x 30. Leave salary = Basic / 12.
- **BR-PY-03** Provisions (actual) = visa + air ticket + uniform + accommodation + medical from company settings (one value for everyone) plus gratuity (basic/365 x 30) and leave salary (basic/12), calculated for everyone. Transportation is not a provision **[DEC-39]**.
- **BR-PY-04** Gross pay = salary portion + OT. Total staff cost = gross pay + per-month provision. HR OH (5%) is added: **final total staff cost = total staff cost + HR OH**.
- **BR-PY-05** OT hourly rate = basic / 208 x multiplier (1.25, 1.5; settings). **OT2 (1.5)** = all hours worked on a public holiday or on the worker's own weekly off day (DEC-01, owner confirmed 19 Nov 2026; Sunday default removed). **OT1 (1.25)** = hours beyond standard hours on normal days, and all hours on an unassigned non-off day. Fixed OT is paid as given. Overtime is reviewed and approved before it is paid **[DEC-01]**.
- **BR-PY-06** Insufficient hours raise review flags. Shortfall is deducted as missed hours (BR-PY-09); an ABSENT day only once its review is approved **[DEC-30]**. Per day, a shortfall within the grace is not deducted (`shortfall_grace_applies`, default true) and only whole blocks of `shortfall_rounding_minutes` (default 15) count, rounded down **[DEC-75, pending client confirmation]**. Only the shortfall in regular hours is deducted: the plan counts up to the standard day, and a public holiday or weekly off worked in part deducts nothing, so a day is never paid overtime and deducted for the same hours **[DEC-88]**. Public holidays and weekly offs are paid days off and are never deducted, worked or not **[DEC-89]**.
- **BR-PY-07** Employee payroll and employer cost are shown separately. Provisions are employer cost, not cash to the employee.
- **BR-PY-08** Finalized payroll is an immutable snapshot.
- **BR-PY-09** Deductions apply per DEC-30: missed hours deduct at basic / 208 per hour (`missed_hours * (basic / 208)`). Net pay = gross pay - deductions **[DEC-30]**. Approved leave is paid or deducted by its type: the types in `paid_leave_types` are paid (defaults ANNUAL and SICK), every other type (EMERGENCY, UNPAID, OTHER) adds its hours to missed hours **[DEC-78, pending client confirmation]**. Unpaid leave counts working days only (not the employee's weekly off or their country's public holidays), each at the standard hours, and its deduction never exceeds the month's basic (hours capped at 208) **[DEC-80, pending client confirmation]**.
- **BR-PY-10** Month-end: Admin creates the **draft** payroll for the previous month from the Payroll page; creating it also generates the month-end reports. The draft is **manual** (owner, 2 Dec 2026, audit H6): from the 1st of each month the Admin dashboard shows a reminder until the previous month's draft exists; a run is always **one calendar month of one country**, and a month has one run: generating it again re-runs the draft, a draft can be cancelled, an approved run is final **[DEC-79]**; Admin re-runs as needed and **approves**; events uploaded after approval are ignored for that month; abnormal cases are handled outside the system **[DEC-45]**.
- **BR-PY-12** A worker who joins or leaves in the month is paid for the calendar days employed, from the join date up to the last working day (the employment end date): fixed monthly pay and employer provisions x days employed / days in the month; hourly rates stay on the full basic. A worker deactivated before the draft is still in it for the days worked, and the draft lists joiners and leavers as an information line **[DEC-90]**.
- **BR-PY-11** The job budget uses the salary revision file (grade cost with its own provisions) and the job items; it is for display and comparison only **[DEC-29]**.

## 7. Settings and overrides
- **BR-ST-01** (DEC-71, owner 2 Dec 2026) Time rules have five **levels**, most specific first: **Employee > Drivers > Worksites > Company season > Company default**, as of the work date. Each rule sets only the times it fills; the rest come from the next level down (field by field). Within one level the rule that started later wins. A **Worksites** rule applies to the listed worksites; the day's scheduled sites (in order) decide which apply. **Mixed day** (the worker's sites fall under different Worksites rules): accommodation start and first site start come from the rules of the day's first scheduled site; last site end and accommodation end from the day's last scheduled site; the break is the longest among the day's site rules. **Break:** an Employee or Drivers rule that sets a break wins; otherwise the crew break in the salary structure is the break unless a Company season or Worksites rule in effect that day has a longer one; without a crew break, the rules' break; else the company default setting. The TEAM scope and outdoor-only/indoor-only rules no longer exist (migration 0033 turned them into Employee and Worksites rules) (**ADR-012**, **[DEC-03, DEC-41, DEC-71]**).
- **BR-ST-01a** (owner, 1 Dec 2026; levels 2 Dec 2026) The **company default** (a Company rule with no end date) must set all five planned points: accommodation start, first site start, break, last site end, accommodation end. This is checked on create, edit and import (`DEFAULT_RULE_INCOMPLETE`), and Settings warns about any active default stored without them. A **Company season** (a Company rule with an end date), Worksites, Drivers and Employee rules set only the points that change. A point no rule sets comes from the company default settings (`default_*`), point by point. A rule's 0-minute break is a set value and stays 0. Each attendance calculation records which rule (with its level and, for a Worksites rule, the site) or default supplied each planned point.
- **BR-ST-01b** (DEC-71) **Who changes time rules:** everyone sees the rules for the sites and people in their scope. Company default, season and Drivers rules: Admin only. Worksites rules: Admin, Engineer and Superintendent, for worksites in their scope (DEC-57). Employee rules: the same roles, for employees in their scope. A change takes effect from a chosen date (an edit dated after the rule's start ends the rule the day before and starts a new version); a change that would alter a day inside an approved payroll period is refused (`PAYROLL_APPROVED`), and a rule reaching into one can be ended but not removed. Every change is audited and re-sends the affected day plans to the phones' change log.
- **BR-ST-02** Changing a setting never rewrites finalized attendance or payroll.
- **BR-ST-03** Public holidays are organization-wide per country (stored in `public_holidays`).
- **BR-ST-04** All settings, time rules and overrides are **effective-dated**. Attendance for a date is always judged by the values in force on that date, including when it is recalculated later. Setting updates close previous active rows at `new_effective_from - 1 day` (**ADR-008, ADR-012**, **[DEC-35]**).
- **BR-ST-05** **Work-period rules** (Ramadan, summer midday break, any seasonal rule) apply between two dates, per country, to all jobs (a Company season) or to chosen worksites (a Worksites rule, DEC-71). They can change the day's working minutes, the break, and/or define a blocked window that counts as break. The scheduler's daily capacity and attendance's required time follow them **[DEC-35]**.

## 8. Countries
Each employee, worksite, salary revision, public holiday and country-scoped setting carries a **country** (AE or SA). The **country list** (Settings › Countries, the `countries` table, DEC-96; doc 16 §5) gives each country its time zone, currency, default weekly off and map area; holidays, time rules and settings are stored per country. Attendance, holidays, time rules and pay follow the **employee's** country; the worksite's country decides the planner's holiday warning for that site, the budget currency and report filters. A different country between an employee and the site is allowed with a warning (DEC-73). (The unused Country Rule Pack classes were deleted on 7 Dec 2026.) **Each country runs as its own stack** (ADR-009): the UAE stack first, a separate Saudi stack inside the Kingdom when Saudi goes live, same code and images **[DEC-34, DEC-54]**.

### 8.1 What the country selection does (19 Nov meeting item 1)
The country picker appears on employees, worksites, public holidays, salary revisions and company settings. It decides which country's rules apply to that record. It is **not** a filter on who can see the record; access follows roles and scope (DEC-57).

| Record | What its country decides |
|---|---|
| Worksite | The planner's `PUBLIC_HOLIDAY` warning for that site, the eligible-worker count in the wizard, the budget currency and the report and budget country filters |
| Employee | Their time zone and "today" (attendance days, day close, the phone), their public holidays (OT2), the time rules that apply, the default weekly off, and payroll: currency, the country's company settings (provisions, OT rates, standard hours), the salary revision used when no grade line is set. (Corrected 7 Dec 2026 to match the code: attendance follows the employee's country, not the site's.) |
| Public holiday | Which country's calendar it belongs to; a holiday only affects work and pay in that country |
| Salary revision | Which country's grades and salaries it holds; each country has its own active revision |
| Company setting | Whether a value is for one country or for all (blank). A country value wins over the all-countries value |

Normally every record in a deployment has the deployment's own country (`DEPLOYMENT_COUNTRY`, AE today). Each country runs as its own stack (ADR-009), so choosing SA in the UAE stack is only needed for records that really belong to Saudi Arabia.

## 9. Reports, monitoring and follow-up
- **BR-RP-01** Every report exports to Excel (XLSX); CSV also offered; PDF for daily attendance and the payroll sheet. Reports are scope-restricted and traceable to source records (see 12).
- **BR-RP-02** Utilization splits the shift into productive, transit and idle minutes. Transit = time between leaving one polygon and entering the next, up to `max_transit_minutes`; longer intervals count as off-site idle. Transit/idle are INFERRED. Drivers' transit counts as productive **[DEC-28]**.
- **BR-RP-03** Job costing compares actual allocated cost with the contract budget calculated from the salary revision file and job items (manual override optional). Variance = actual - budget **[DEC-29]**.
- **BR-RP-04** Live monitoring shows the last known verified position per worker with its **age** (event time) and the device's last contact. ACTIVE = accepted event within `live_active_window_minutes` and tracking not disabled; OFFLINE = scheduled today but otherwise. Late-uploaded events never overwrite a newer position **[DEC-31]**.
- **BR-RP-05** A pending visit is an ACTIVE assignment whose day closed without a counted visit (or an occurrence window that ended unmet). Follow-up status: OPEN, EXPLAINED, RESCHEDULED, CLOSED. Engineers manage it; Supervisors explain **[DEC-32]**.
- **BR-RP-06** Alerts: `TRACKING_INTERRUPTED` on an accepted LOCATION_DISABLED event (to in-scope Supervisors/Engineers), `PENDING_VISIT` reminders while OPEN, `DOC_EXPIRY` to Admin/HR. (Owner, 1 Dec 2026) The expiry check runs daily and also at once after an import commit or rollback and after a document is added or edited. It covers documents already expired as well as those expiring within `document_expiry_lead_days`, for active employees; it refreshes an alert when the document expires and resolves it when the document is renewed or no longer applies. The dashboard's Document expiry section, its count and the Documents page's default view are the same list, expired first. Shift-start reminders and arrival/departure confirmations on the worker's phone are app-side.
- **BR-RP-07** Month-end reports are generated automatically and every generated file is kept in the **Generated reports** section, named `<Company>_<Report>_<Country>_<Period>_generated-<date>.xlsx`; all copies stay downloadable **[DEC-46]**.
- **BR-RP-08** Operational reports are visible to Admin, Engineers, Superintendents and Supervisors in scope; salary and cost reports to Admin only **[DEC-47]**.

## 10. Settings catalog
Effective-dated values in `company_setting_values` (country-scoped where noted).

| Key | Default | Unit | Source |
|---|---|---|---|
| `currency` | AED (AE) / SAR (SA) | - | proposed |
| `default_weekly_off_day` | SUNDAY (AE) / FRIDAY (SA) | - | from client schedule |
| `standard_ot_divisor_hours` | 208 | h | client |
| `ot1_multiplier` / `ot2_multiplier` | 1.25 / 1.5 | x | client |
| `hr_overhead_rate` | 0.05 | fraction | client |
| `provision_visa` / `air_ticket` / `uniform` / `accommodation` / `medical` | 132 / 65 / 30 / 550 / 65 | per month | client salary file |
| `gratuity_days_per_year` | 30 | days | client |
| `leave_salary_divisor` | 12 | - | client |
| `standard_hours_default` | 8 | h | proposed (used when a worker has none) |
| `planned_workday_hours` | 9 | h | job unit day for splitting job hours |
| `grace_period_minutes` | 10 | min | client |
| `shortfall_grace_applies` | true | yes/no | owner; client to confirm (DEC-75) |
| `shortfall_rounding_minutes` | 15 | min | owner; client to confirm (DEC-75) |
| `paid_leave_types` | ANNUAL, SICK | list | owner; client to confirm (DEC-78, C6) |
| `min_visit_minutes` | 10 | min | client (a minimum time at site) |
| `gap_flag_minutes` | 15 | min | proposed |
| `max_transit_minutes` | 90 | min | proposed |
| `reassignment_min_notice_days` | 3 | days | client |
| `payroll_auto_run_delay_days` | 5 | days | client |
| `alarm_lead_minutes` | 30 | min | proposed (alarm = planned accommodation start - lead) |
| `geofence_circle_radius_m` | 300 | m | proposed |
| `approach_polling_interval_s` / `confirmation_polling_interval_s` | 60 / 300 | s | proposed |
| `schedule_sync_window_days` | 30 | days | client |
| `document_expiry_lead_days` | 30 | days | proposed |
| `live_active_window_minutes` | 15 | min | proposed |
| `pending_visit_reminder_hours` / `day_close_delay_minutes` | 24 / 120 | h / min | proposed |
| `occurrence_horizon_months` | 13 | months | proposed |
| `roster_materialise_weeks` | 4 | weeks | owner (ADR-032) |
| `default_accommodation_start` / `default_first_site_start` / `default_break_minutes` / `default_last_site_end` / `default_accommodation_end` | 05:00 / 06:00 / 30 / 15:30 / 17:00 | time / min | proposed (used where no time rule sets a value) |
| `map_loads_soft_limit_month` / `geocodes_soft_limit_month` | 7,200 / 2,400 | per month | ADR-033 |
| `default_password_max_days` | 7 | days | proposed (lock if default not changed) |
| `login_max_failed_attempts` / `login_lockout_minutes` | 5 / 15 | attempts / min | client (DEC-66) |
| `budget_only_staff_types` | list | - | chosen by Admin from the staff types found in job items |
| `max_location_accuracy_m`, `clock_skew_tolerance_s`, `event_future_tolerance_s`, `event_max_age_days`, `no_activity_alert_after_minutes`, `stale_device_hours`, `location_policy_version` | 100, 120, 300, 7, 60, 24, 1 | - | proposed |
The full catalog, with what is seeded, is `16-company-settings.md`. The company default password is set by the Admin in Settings › Passwords and stored as a hash only (DEC-74). Planned times and seasons live in **time rules** (`design/D3-time-rules-and-attendance-report.md`).

Notes: `provision_*` values are **defaults** used when a salary-revision line leaves that provision blank (per-grade values win). Country-specific settings (currency, default weekly off day, provisions, gratuity) are stored per country. Every value is effective-dated; changing one adds a new row with a start date.
