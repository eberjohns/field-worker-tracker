# Field Worker Tracker: Software Requirements Specification

| | |
|---|---|
| **Version** | 1.1 |
| **Date** | 30 November 2026 |
| **Replaces** | Software Requirements Specification v1.0 |
| **Companion documents** | Architecture v1.1, Database Schema v1.1, Mobile API contract (revision 1.3.0) |

## Changes since v1.0

| Area | Change |
|---|---|
| Scope | **Transport removed** (vehicles, runs and passengers). Drivers stay and are measured from camp to camp. There are **no email or push notifications** in this version; alerts appear on the dashboard. The worker's weekly scorecard is removed. |
| Roles | Supervisors **view and request** (leave, reassignment, explanations, comments). Superintendents **edit the plan and approve**. Engineers approve and can enter attendance times by hand. Admin is one standalone account. |
| Visibility | **Worksite-based**: a supervisor sees the worksites assigned to them; superintendents and engineers see their supervisors' worksites. |
| Admin only | Salaries, payroll, budgets and cost reports. Changing settings, public holidays and consent notices. Creating worksites and employees, imports, adding groups and zones, and deactivating or reactivating anything. |
| Sign-in | 5 wrong passwords lock the account for 15 minutes, on the web and on the phone. |
| Overtime | **OT2** = every hour worked on a public holiday or on the worker's own weekly off day. **OT1** = hours beyond standard hours on any other day; a worked day with no planned job is all OT1. |
| Deductions | Missed hours are deducted at basic ÷ 208 per hour, including unpaid leave and approved absent days. |
| Breaks | The crew break, unless a season or worksite rule that day has a longer break; a rule for one person or for drivers wins. The phone uses the same break as attendance. |
| Planning | **Base Planner** (a recurring weekly blueprint, filled 4 weeks ahead) and **Operational Planner** (day-by-day changes). Public holidays are worked as normal when work is scheduled. |
| Phone | A worker scheduled on a public holiday gets a normal working day (times and alarm) marked as a holiday. Holiday changes reach phones at their next sync. |
| Attendance | Days with planned work and no phone data are closed as **Absent** for review. Engineers and Admin can enter times by hand for a day the phone missed. |
| Profiles | Grade, staff type and driver changes can be dated in the future and apply on their date. Staff types and grade codes are managed lists. |
| Maps | Google Maps only. |
| Import | The fixed template only. Columns are found by their header name. |
| Month end | Draft payroll and 11 month-end reports, kept in a Generated Reports section. |

---

## 1. Introduction

### 1.1 Purpose
This document states what Field Worker Tracker must do. It is the reference for acceptance by the client.

### 1.2 Product
Field Worker Tracker manages a field workforce for a facilities and landscaping company: who works where, when, for how long, what it costs, and the proof that it happened. It covers the whole chain:
1. employee master data and crew structure;
2. recurring job schedules;
3. location events from workers' phones;
4. attendance and approvals;
5. payroll and staff cost;
6. reports.

### 1.3 Scope

| In scope | Out of scope |
|---|---|
| Web dashboard for Admin, Engineers, Superintendents and Supervisors | The worker phone app itself (built by a separate team against the mobile contract) |
| Server, database and the mobile API contract | Transport (vehicles, runs, passengers) |
| Bulk Excel import from the provided template | Email and push notifications; the worker's weekly scorecard |
| Planning: Base Planner, Operational Planner, leave, temporary reassignment | Checklists, biometric attendance, manual shift confirmation |
| Attendance from location events, review and approval | Bank wage files (WPS / Mudad) |
| Salary structures, overtime, provisions, month-end payroll, job budget and costing | Column mapping for client files other than the template |
| 15 reports, live map, management dashboard, alerts, audit log | A configurable role and permission engine (roles are fixed) |

### 1.4 Definitions

| Term | Meaning |
|---|---|
| Tally ID | The client's employee number. It is the employee's business key and their login name. |
| Worksite (parent job) | A job number, for example 32A14119, with one boundary on the map. The letter is A for outdoor, B for indoor, C for water feature. |
| Job item | A sub-item of a worksite with its own staff type, frequency, headcount and hours per visit. |
| Occurrence | One required visit of a job item, or a window in which it must happen. |
| Scheduled work | One worker, on one day, on one job item, with assigned hours. |
| Standard hours | The worker's normal daily hours (8, 10 or 12), from their salary structure. |
| Staff type | The role label used to match workers to job items, for example Gardener Expert. |
| Grade code | The salary grade, for example G2B (shown with its revision year as G2B-2026). It prices the job budget and gives the grade group (G1 to G7). It is not used for pay. |
| Grade group | G1 to G7, the first part of the grade code. Workers of the job item's grade group are suggested for it. |
| Time rule | Planned times for a day (leave accommodation, start at first site, break, end at last site, return to accommodation), set at one of five levels: company default, company season, worksites, drivers, one employee. |
| Boundary | The polygon drawn around a worksite or accommodation. |
| Geofence circle | A circle around a boundary that tells the phone to start checking its location. |
| Site visit | The time from entering a worksite boundary to leaving it. |
| Tracking gap | The time between the phone's location being switched off and on again. |
| Work date | The local calendar date of a shift in the site's country (Asia/Dubai or Asia/Riyadh). |
| OT1 / OT2 | Overtime paid at 1.25 / 1.5 times the basic hourly rate (basic ÷ 208). |
| Provision | An employer cost accrued per worker: gratuity, leave salary, visa, air ticket, uniform, accommodation, medical. |
| HR overhead | A percentage (5%) added to total staff cost. |
| Budget-only staff type | A staff type that exists only for the job budget (for example Project Manager). Never scheduled or tracked. |
| Effective-dated | A value with a start date. A change adds a new value from a date, so past days keep the values in force on them. |

### 1.5 How requirements are written
Each requirement has an ID (for example FR-PL-03) and uses "must". Values such as "10 minutes" are company settings that Admin can change with a start date (Appendix A) unless stated otherwise.

---

## 2. Overall description

### 2.1 Users

| User | Uses | Main purpose |
|---|---|---|
| Admin | Web | One standalone account. Master data, imports, settings, salaries, payroll, accounts and devices. Sees everything. |
| Engineer | Web | Manages operations on their worksites: job items, boundaries, time rules. Approves leave, reassignments and attendance. Enters attendance times by hand. |
| Superintendent | Web | Edits the plan for their worksites. Approves leave, reassignments and attendance. |
| Supervisor | Web | Views their worksites and crew. Requests leave and reassignments, explains pending visits, comments on attendance. |
| Worker | Phone only | Receives their schedule, day plan and alarm. The phone records location events. Sees their own approved payslips. |

### 2.2 Operating principles
1. The server decides schedules, attendance, payroll and permissions. The phone only collects observations and keeps what it needs offline.
2. The server checks every location against its own boundaries.
3. Location events are kept unchanged. Corrections, comments and approvals are separate records.
4. Approved attendance and payroll keep the values used, even if settings change later.
5. Records that are in use are deactivated, never deleted.
6. Each country runs as its own deployment, with its own rules, holidays and currency.

### 2.3 Operating environment
- **Web dashboard:** current desktop browsers. English first, built so Arabic (right to left) can be added.
- **Phone app:** Android, against the mobile contract. It works offline and sends its events when it is online again.
- **Hosting:** a managed PostgreSQL database with PostGIS, in the country of the deployment. The pilot runs on Render.

---

## 3. Roles and permissions

### 3.1 Accounts
- **FR-AC-01** There must be exactly one Admin account. It is not an employee, so Admin never appears in schedules, attendance or payroll.
- **FR-AC-02** Every other person must have one login. Their user name is their Tally ID.
- **FR-AC-03** Every account must start with the company default password and must change it at first sign-in. An account that keeps the default password longer than 7 days must be locked. *(Superseded 2 Dec 2026 by DEC-72, per-account temporary passwords; restored 7 Dec 2026 by DEC-74: the company default password, set by Admin and stored as a hash only.)*
- **FR-AC-04** Users must be able to change their own password. Only Admin can reset a password (back to the default).
- **FR-AC-05** Five wrong passwords in a row must lock the account for 15 minutes, on the web and the phone. Admin can unlock earlier.
- **FR-AC-06** A worker's account must be bound to the first phone they sign in from. Other phones must be refused and logged. Admin resets the binding when a worker changes phone.

### 3.2 What each role can do

| Area | Admin | Engineer | Superintendent | Supervisor | Worker |
|---|---|---|---|---|---|
| Employees | Create, edit, deactivate | View; edit weekly off, accommodation and break in scope | View | View | Own profile |
| Worksites, job items | Create, edit, deactivate | View; edit job items; draw boundaries; assign supervisors | View | View | Own sites |
| Groups, zones, accommodations | Create, edit, deactivate | View; add and edit accommodations | View | View | — |
| Base and Operational Planner | Edit | Edit | Edit | View | Own schedule |
| Leave | Record, approve | Record, approve | Record, approve | Record the request | Own leave |
| Temporary reassignment | Create (takes effect at once) | Create, approve | Create, approve | Request | Own changes |
| Attendance | View, recalculate, approve | View, approve, enter times by hand | View, approve | View, comment | Own summary |
| Pending visits | View, close | View, reschedule, close | View | View, explain | — |
| Time rules | Edit all levels | Worksites and employee rules in their scope | Worksites and employee rules in their scope | View (their scope) | Own times |
| Settings, public holidays, consent notices | Change | View | View | View | — |
| Salaries, payroll, budgets, cost reports | Full | — | — | — | Own approved payslips |
| Operational reports | All | In scope | In scope | In scope | — |
| Imports | Run | — | — | — | — |
| Exports | All | Without salary and budget columns | — | — | — |
| Accounts, devices, audit log | Full | — | — | — | — |

### 3.3 Visibility (scope)
- **FR-SC-01** A worker must have exactly one supervisor. Superintendents and engineers are linked to supervisors and look after those supervisors' crews.
- **FR-SC-02** A supervisor must see the worksites assigned to them. A superintendent or engineer must see the worksites of their supervisors. A worksite with no supervisor is visible to Admin only and is flagged.
- **FR-SC-03** A worker's day (attendance, events, live position, pending visits) must be visible to the supervisors of the worksite the worker was scheduled at that day. Superintendents and engineers also see their own crews on every day.
- **FR-SC-04** People seen only because they work on one of my worksites are read-only to me. I can view and comment, but edits and approvals follow the crew structure.
- **FR-SC-05** When moving their crew, supervisors must be able to choose any active job item as a reassignment destination.
- **FR-SC-06** Scope must be applied on every list, report, planner, calendar and map. A record outside scope must answer "not found".

---

## 4. Functional requirements

### 4.1 Employees
- **FR-EM-01** Each employee must have a unique Tally ID, a name, a role, a country, a staff type and a grade code. They may also have an accommodation, a weekly off day, a driver flag, documents, and joining and leaving dates.
- **FR-EM-02** Staff types must come from a managed list that only Admin changes. Grade codes must come from the active salary revisions. An import must never add a staff type: an unknown value is an error.
- **FR-EM-03** A change to grade code, staff type or driver flag must be kept in history (old value, new value, who, when, reason, effective date). A change dated in the future must wait and apply automatically on its date.
- **FR-EM-04** If the weekly off day is blank, the country's default applies: Sunday in the UAE, Friday in Saudi Arabia.
- **FR-EM-05** Weekly off, accommodation and break must be editable for several employees at once (bulk), with one audit entry per employee.
- **FR-EM-06** Admin must be able to change an employee's Tally ID (for example from a temporary to a permanent number) with a reason. The login name follows. The system must warn when the new ID was used by someone else before.
- **FR-EM-07** Document expiry dates must be stored for visa, passport, Emirates ID, labour card and driving licence. Only dates are stored, no document numbers or scans.
- **FR-EM-08** Deactivating an employee must show what it affects (future schedule, open requests) first. A deactivated employee keeps their history and can be reactivated by Admin.

### 4.2 Worksites and job items
- **FR-JB-01** A worksite must have one job number in the format 2 digits, a letter (A outdoor, B indoor, C water feature) and 5 digits, plus a name, a group, a zone, a country, contract dates and an outdoor flag.
- **FR-JB-02** A job item must be unique within its worksite. It must have a staff type, a planned grade code, a structured frequency (per week, month, quarter or year × count × every n periods), the number of staff, the hours each worker gives per visit, and a deployment type.
- **FR-JB-03** The system must calculate the expected visits and annual hours from the frequency. For example, 6 per week gives 312 a year. Figures declared by the client are kept for information only.
- **FR-JB-04** Hours per visit are per worker and are never divided among workers: 3 workers × 9 h = 27 man-hours.
- **FR-JB-05** A **permanent** job fills the worker's day: nothing else can be planned that day. **Remote** jobs can be stacked on one day while hours remain.
- **FR-JB-06** Boundaries must be drawn and edited on a Google map. A worksite without a boundary must be flagged in planning and is not sent to phones until it has one.
- **FR-JB-07** Budget-only staff types must never be scheduled or tracked.
- **FR-JB-08** Occurrences must be generated on request for 13 months ahead. Past occurrences must never change. A future occurrence that is already staffed must be kept and flagged for review when its job item changes.

### 4.3 Planning
- **FR-PL-01** The **Base Planner** must hold a recurring weekly blueprint per job item: which workers, on which weekdays (or on a 2- to 4-week or 1- to 3-month cycle), for how many hours.
- **FR-PL-02** The blueprint must be filled into the real schedule automatically, from tomorrow to 4 weeks ahead, and kept filled every day. It must skip the worker's weekly off day and approved leave, respect all dates and permanent-job clashes, and **schedule public holidays as normal**. A day changed by hand must never be overwritten by the blueprint.
- **FR-PL-03** The **Operational Planner** must show the live week: the blueprint, covers, extra shifts, removed shifts and days to be covered. Authorised users must be able to add, move, cover and remove shifts for a day.
- **FR-PL-04** Standing assignments (one worker on one job item for a date range) must create daily work on the job's working days, public holidays included (worked as overtime OT2, as in the Base Planner).
- **FR-PL-05** Each roster day must show why there is no work: Free, Weekly off, Leave, Public holiday, To be covered, or No boundary.
- **FR-PL-06** Each worker's planned hours must be shown against their standard hours, which a time rule may reduce (for example −2 hours in Ramadan). Going over must show as planned overtime (a warning); going under shows free hours.
- **FR-PL-07** Suggestions for a job item must list active, available, in-scope workers of the item's grade group, exact staff type first. Workers who recently worked at the site, belong to the same supervisor, or have more free hours rank higher. An empty list shows a neutral message.
- **FR-PL-08** The server must reject duplicates, inactive people or jobs, dates outside the job's period, budget-only staff types, approved leave, permanent-job clashes, out-of-scope changes and past dates (except for Admin). It must warn about weekly off days, public holidays, hours above standard, grade-group mismatches and missing boundaries.
- **FR-PL-09** The weekly roster must be exportable to Excel in the client's familiar layout.

### 4.4 Leave and temporary reassignment
- **FR-LV-01** The supervisor records a worker's leave request (annual, sick, unpaid, emergency, other). An Engineer, Superintendent or Admin approves or rejects it, with a reason when rejecting.
- **FR-LV-02** Approved leave must take the worker off the schedule for those days and mark their slots **to be covered**, with an alert. A cover worker may be named on approval.
- **FR-LV-03** There are no leave balances. The system must count leave taken per worker, type and year. Paid leave does not change pay. Unpaid leave is deducted as missed hours.
- **FR-RA-01** A temporary reassignment must be one of four types: **replace** (A out, B in), **move** (A to another site), **add** (an extra worker) or **cancel** (no work), for one date or a range.
- **FR-RA-02** It must be requested at least 3 days ahead, and approved by an Engineer, Superintendent or Admin before it takes effect. A request not decided by its date expires.
- **FR-RA-03** Approval must keep the original assignment, create the new one, and update both workers' phones.
- **FR-RA-04** Supervisors must be able to prepare several changes and submit them as one batch.
- **FR-AP-01** An **approvals inbox** must list pending leave, reassignments and attendance days for each approver, with counts on the menu.

### 4.5 Worker phone app (what the server provides)
- **FR-MB-01** The server must give the phone a full **snapshot**: profile, settings, accommodation, schedule, jobs with boundaries and geofence circles, and a **day plan** for each day from today to 30 days ahead. After that it must give only the **changes** since the phone's last sync.
- **FR-MB-02** Each day plan must say whether the day is a working day, weekly off, public holiday, leave or free. A working day must include the planned times, break, standard hours and morning alarm time (planned departure minus 30 minutes).
- **FR-MB-03** The day plan must use the same time rules and break as attendance (one resolver, FR-AT-04 and FR-AT-05), with the day's scheduled sites in order.
- **FR-MB-04** A worker with scheduled work on a public holiday must get a normal working day with times and alarm, marked as a holiday with its name. A worker without work on a holiday gets a holiday off.
- **FR-MB-05** Changes to the schedule, approved leave, public holidays (added, moved, renamed or removed), profile and boundaries must reach the phone at its next sync. Removing a holiday must never mark anyone off. There is no push: the phone checks before its alarm and when the app opens.
- **FR-MB-06** The phone must send location events in batches: **entry**, **exit**, **ping**, **location switched off** (with the last location and its time) and **location switched on**. The server must accept each event once (retries are safe) and answer per event: accepted, duplicate, or rejected with a reason.
- **FR-MB-07** The server must refuse events from a phone that is not the worker's registered phone. It must also refuse events after the worker withdraws consent.
- **FR-MB-08** Before tracking starts, the worker must accept the current location notice. A new notice version must be accepted again. Consent and its withdrawal must be recorded with the version, phone and time.
- **FR-MB-09** The worker must be able to see their own payslips for approved months: salary parts, overtime hours and amounts, and gross and net pay. They must never see provisions, overhead or cost.

### 4.6 Location events and attendance
- **FR-AT-01** Location events must never be changed or deleted. The server stores the phone's claim and its own verdict separately.
- **FR-AT-02** For each event, the server must work out whether the location is inside, near the edge of (within the reported accuracy), or outside a boundary, and the distance to it. An event less accurate than 100 m is kept but never used to confirm an entry or exit. A phone clock more than 2 minutes out must be flagged; times are never rewritten.
- **FR-AT-03** Site visits must be built from entries and exits. If the exit is missing, it must be estimated from the last location inside and labelled **estimated**. A visit shorter than 10 minutes does not count as a completed visit.
- **FR-AT-04** **Planned times** must come from the most specific time rule in force that day, time by time: the person's own (Employee), else the drivers', else a rule for the worksite (Worksites), else a company season, else the company default. On a day with several sites, the start times follow the first scheduled site and the end times the last. Company default times fill anything no rule sets (05:00, 06:00, 30-minute break, 15:30, 17:00). The attendance view shows the winning rule, level and site of each time.
- **FR-AT-05** The **break** must be the crew break on the worker's salary record unless a company season or worksite rule in force that day has a longer break (then the longer one); a person's or the drivers' rule break wins over both. Without a crew break, the rules' break (on a day with several sites, the longest), else the company default. The break used and where it came from must be saved.
- **FR-AT-06** **Worked time** for a worker, supervisor, superintendent or engineer = last site exit − first site entry − break. Travel between sites counts; the trip from and back to the accommodation does not. For a **driver**: return to accommodation − departure from accommodation − break.
- **FR-AT-07** **Required time** = the hours assigned that day. Variation = worked − required (negative is a shortfall). A shortfall within the **grace period** (10 minutes) counts as satisfied; actual time is never changed.
- **FR-AT-08** **Status**: Present = all assigned sites visited; Partial = some; Absent = none (and no approved leave).
- **FR-AT-09** **Overtime**: on a public holiday or the worker's own weekly off day, all worked hours are OT2. On a day with no assignment, all worked hours are OT1. Otherwise, OT1 = hours beyond standard hours. A day with no weekly off configured must be flagged, not assumed.
- **FR-AT-10** Location switched off must open a **tracking gap**, with both locations and the distance between them. **Unaccounted time** = time switched off within the shift minus the break. More than 15 minutes must send the day to review. Nothing is deducted automatically.
- **FR-AT-11** Each day must also be split into productive, travel and idle minutes. Travel is a gap between two boundaries of up to 90 minutes; anything longer counts as off-site. For drivers, travel counts as productive. These figures are estimates and must be labelled so.
- **FR-AT-12** Every recalculation must create a new, unchangeable version of the day. Approvals point to the version they approved.
- **FR-AT-13** Attendance must be recalculated when new events arrive, when the day's schedule changes, and when Admin asks. Values in force on the work date must be used.
- **FR-AT-14** **Day close:** after a site's day ends, every worker with planned work and no phone data must get an **Absent** day, with the planned hours as missed hours, for review. Leave days and weekly off days are not closed this way. Later events recalculate the day.
- **FR-AT-15** Engineers (for their crew) and Admin must be able to enter **times by hand** for a day the phone did not record, with a reason. The day gets a new version marked as manual and goes to review. This is refused once that month's payroll is approved.
- **FR-AT-16** A day timeline must show events, visits, gaps and accommodation trips, each labelled **observed** or **estimated**. Repeated pings inside a visit are collapsed.

### 4.7 Attendance review
- **FR-RV-01** Only days with a variation beyond grace, a review flag or overtime need review. All other days are automatic.
- **FR-RV-02** Engineers, Superintendents and Admin must be able to approve those days, singly or in bulk, or reject them with a reason. A rejected day returns for correction.
- **FR-RV-03** Supervisors must be able to comment, mainly where planned and actual differ. Comment types: explanation, overtime justification, attendance correction, disciplinary note, pending-visit explanation, operational, review note. Comments never change events or master data.
- **FR-RV-04** An approved day must return to review if a new version changes its worked minutes, overtime or status.
- **FR-RV-05** Each review reason must be shown by name (Appendix B).
- **FR-RV-06** Overtime counts for payroll only once its day is approved. An absent day is deducted only once its review is approved.

### 4.8 Pending visits
- **FR-PV-01** Each day, after day close, every planned assignment from the day before that had no counted visit (and no approved leave) must become an open **pending visit**. An occurrence whose window ended without its hours must also be flagged.
- **FR-PV-02** Supervisors explain a pending visit. Engineers reschedule it (a new assignment) or close it with a reason.
- **FR-PV-03** Open pending visits must raise a reminder alert every 24 hours.
- **FR-PV-04** A late phone upload that confirms the visit must close the pending visit automatically.

### 4.9 Payroll
- **FR-PY-01** Pay must come from each worker's own salary structure, dated: basic, special allowance, fixed overtime, bonus, telephone allowance, housing/transport allowance and standard hours. A change applies from the next payroll month. The grade code is not used for pay.
- **FR-PY-02** Each month, per worker:

| Item | Formula |
|---|---|
| Salary portion | basic + special allowance + fixed OT + bonus + telephone + housing/transport |
| OT1 amount | OT1 hours × basic ÷ 208 × 1.25 |
| OT2 amount | OT2 hours × basic ÷ 208 × 1.5 |
| Missed hours | unpaid leave hours + shortfall hours |
| Deduction | missed hours × basic ÷ 208 |
| Gross pay | salary portion + OT1 amount + OT2 amount |
| Net pay | gross pay − deduction |
| Gratuity | basic ÷ 365 × 30 |
| Leave salary | basic ÷ 12 |
| Provisions | visa + air ticket + uniform + accommodation + medical (company settings, same for everyone) |
| Per-month provision | provisions + gratuity + leave salary |
| Total staff cost | gross pay + per-month provision |
| HR overhead | total staff cost × 5% |
| Final total staff cost | total staff cost + HR overhead |

- **FR-PY-03** Money must be rounded half up to 2 decimals per line.
- **FR-PY-04** **Month end:** 5 days after month end, a **draft** payroll for the previous month must be created, with the month-end reports. Admin reviews it, can recalculate it any number of times, and approves it.
- **FR-PY-05** The draft must list its issues: overtime awaiting approval, absences awaiting review, workers without a salary structure or standard hours, and costs that could not be allocated by attendance.
- **FR-PY-06** Recalculating a long draft must run in the background with progress shown, so the dashboard stays usable.
- **FR-PY-07** Approval must freeze the run. A snapshot of everything used must be stored per worker, the month's attendance locked, and the final reports stored. An approved run never changes. Events that arrive later are kept but ignored for that month. Special cases (joiners, leavers, special payments) are handled outside the system.
- **FR-PY-08** Payroll, salaries and staff cost must be visible to Admin only.

### 4.10 Job budget and costing
- **FR-BG-01** A contract's budget must be calculated from the job items and the salary revision. The grade's monthly cost (salary parts, the revision's provisions, gratuity and leave salary), plus HR overhead, gives an hourly rate (÷ 208). That rate × the item's man-hours, pro-rated by day within each contract year, gives the budget. Admin may enter a manual budget for the whole contract instead.
- **FR-BG-02** Salary revisions must be used for the budget only. A revision may list only the grades that changed. Each country has its own revisions.
- **FR-BG-03** Each worker's monthly final cost must be shared across worksites in proportion to their approved attended minutes at each. A worker with no approved attendance is shared by scheduled hours, and this is shown as an issue. The parts must add up to the total exactly.
- **FR-BG-04** Job costing must compare the cumulative actual cost since the contract start with the budget pro-rated by elapsed days, showing the variance and %. It must state that budget provisions come from the salary revision and actual provisions from company settings.

### 4.11 Reports
- **FR-RP-01** Every report must export to Excel. CSV must also be offered, and PDF for daily attendance and payroll. Exports must have one header row, no merged cells, real numbers and dates, and a sheet recording the filters used.
- **FR-RP-02** Reports must respect scope. Payroll, provisions and staff cost, and job costing must be Admin only.
- **FR-RP-03** Figures must be traceable to the attendance day, visits and events behind them. Estimated values must be labelled.
- **FR-RP-04** The reports:

| # | Report | Content |
|---|---|---|
| 1 | Daily attendance | Planned and actual times (7 columns each), variations, status, overtime, flags, comments, approval |
| 2 | Monthly attendance | Days present, partial and absent; shortfall days; total and running worked time; overtime; days awaiting review |
| 3 | Employee movement | The worker's day from accommodation to sites and back, with gaps and unaccounted time |
| 4 | Site visits | Each visit by worker: site, job item, entry, exit, time spent, counted or not |
| 5 | Employee utilisation | Productive, travel and idle minutes, and utilisation % |
| 6 | Payroll | Salary parts, overtime hours and amounts, gross pay, deduction, net pay, last salary change |
| 7 | Provisions and staff cost | Salary portion, overtime, each provision, total staff cost, HR overhead, final total staff cost |
| 8 | Job costing | Budget, actual cost, pro-rated budget, variance per worksite |
| 9 | Transportation time | Time travelling between accommodation and sites, per worker and day |
| 10 | Late arrival / early departure | Late arrival, late departure from accommodation, early departure and shortfall beyond grace |
| 11 | Project attendance summary | Planned and deployed manpower per worksite, by staff type |
| 12 | Pending visits | Open follow-ups with age, status and latest explanation |
| 13 | Staffing gaps | Work on leave days not yet covered, understaffed occurrences, sites without boundaries |
| 14 | Document expiry | Documents expiring within 30 days or already expired |
| 15 | Weekly roster | The week in the client's layout, with daily totals against standard hours |

- **FR-RP-05** The month-end package must be generated with the draft payroll and again on approval. It contains 11 reports: payroll, provisions and staff cost, job costing, daily attendance, monthly attendance, project attendance summary, utilisation, site visits, transportation time, late arrival / early departure, and employee movement. Every generated file must be kept in **Generated Reports** with a new version each time, named `<Company>_<Report>_<Country>_<Period>_generated-<date and time>.xlsx`. Approved copies are marked APPROVED.

### 4.12 Live map, dashboard and alerts
- **FR-LM-01** The live map must show each in-scope worker's last confirmed position, how old it is, and the phone's last contact, on a Google map with today's sites. A late upload must never replace a newer position.
- **FR-LM-02** A worker is **active** with an accepted event in the last 15 minutes and tracking on. They are **offline** if scheduled today but otherwise. Workers not scheduled are hidden by default.
- **FR-LM-03** Every view of the live map must be logged (who, when, filters).
- **FR-DB-01** The dashboard must show today's attendance (present, partial, absent, not started), active and offline workers, pending visits, late arrivals and today's overtime. Each figure links to its list.
- **FR-AL-01** The system must raise dashboard alerts for:
  - location tracking switched off (cleared when it is switched on again);
  - no activity from a scheduled worker;
  - a silent phone;
  - expiring documents;
  - leave that needs cover;
  - open pending visits;
  - sign-in from an unregistered phone;
  - consent withdrawn;
  - month-end reports ready or failed;
  - a failed background job.
- **FR-AL-02** Shift-start alarms and arrival or departure confirmations are made by the phone itself.

### 4.13 Settings, time rules and public holidays
- **FR-ST-01** Company settings must be effective-dated, and per country where needed (a country value beats the all-countries value). Only Admin changes them; everyone reads them.
- **FR-ST-02** Time rules must set any of the five planned points, the break and a change to standard hours, at a level (company default with all five times; company season with an end date; chosen worksites; drivers; one employee) and a date range. Blank points inherit from the next level. Everyone sees the rules for their scope; Admin changes every level; Engineers and Superintendents change worksite rules for their worksites and employee rules for their people. A change takes effect from a chosen date and never alters an approved payroll month. Worksites, employee and time-rules pages show and add the rules.
- **FR-ST-03** Seasonal rules (Ramadan, the summer midday break) must apply between two dates. They change attendance's required time, the planner's capacity and the phone's day plan.
- **FR-ST-04** Public holidays must be set per country, as one or more days with a name. A holiday may be marked "subject to moon sighting" and moved. Only Admin changes them.
- **FR-ST-05** A changed setting must never rewrite approved attendance or payroll. Recalculating a past day uses the values in force that day.

### 4.14 Data import
- **FR-IM-01** Admin must be able to import the template workbook. Its sheets are groups, zones, accommodations, employees, reporting lines, salaries, worksites, job items, worksite supervisors, leave, public holidays, salary revisions and their lines, company settings and time rules.
- **FR-IM-02** Columns must be found by their header name, so columns may be moved and extra columns are ignored with a warning. A missing required column is an error.
- **FR-IM-03** Nothing may be written before Admin sees a **preview** that classifies every row as new, updated (old → new value per field), unchanged, reactivated, or an error with a clear code.
- **FR-IM-04** The commit must be all or nothing. Re-importing the same file must change nothing. An import must never delete a record.
- **FR-IM-05** A blank cell keeps the existing value; a single underscore clears an optional value.
- **FR-IM-06** Grade codes must be normalised (G5-C, G5C-2026 and G5C-R2 all become G5C). A code that can't be read with certainty is an error, never a guess.
- **FR-IM-07** The error rows must be downloadable as Excel.

### 4.15 Countries
- **FR-CT-01** Every employee, worksite, public holiday, salary revision and country setting must carry a country (UAE or Saudi Arabia).

| Record | What its country decides |
|---|---|
| Worksite | The time zone and "today" for attendance, the live map and pending visits; which holidays make worked hours OT2 there |
| Employee | Payroll currency and settings, and the worker's "today" on the phone |
| Public holiday | Which country's calendar it belongs to |
| Salary revision | Which country's grades it holds |
| Company setting | Whether a value is for one country or all |

- **FR-CT-02** Each country must run as its own deployment, with its data stored in that country. The country is not a visibility filter; access follows roles and scope.

### 4.16 Audit, retention and archive
- **FR-AU-01** Every change must be written to the audit log: who, role, what, the change, the reason and the time. Only Admin can read it.
- **FR-AU-02** Location events, attendance versions, comments, approvals and payroll snapshots must never be changed.
- **FR-AU-03** Each year, after that year's payroll is approved, Admin must be able to archive the year's location and attendance detail to an encrypted file with a checksum. The archive must be verified before old detail is removed from the live database. Archives are never deleted without a legal decision.
- **FR-AU-04** The retention periods (Appendix A) must be settings, confirmed with legal counsel before go-live.

---

## 5. Non-functional requirements

| ID | Requirement | Status in release 1.39 |
|---|---|---|
| NFR-01 | All traffic over HTTPS. | In place (hosting) |
| NFR-02 | Passwords stored with Argon2id. Short-lived access tokens; refresh tokens that rotate on every use and can be revoked. | In place |
| NFR-03 | Login lockout after 5 wrong passwords (15 minutes). | In place |
| NFR-04 | Role and scope checked on the server for every request. | In place |
| NFR-05 | Only the configured web addresses may call the API (CORS). | In place |
| NFR-06 | Security headers (content security policy, HSTS, content-type and referrer policies). | Before production |
| NFR-07 | Import uploads: workbooks only, at most 10 MB, macros and external links rejected. | Workbooks only in place; size and content limits before production |
| NFR-08 | A maximum session length, and revoking the session when an old refresh token is reused. | Before production |
| NFR-09 | Secrets only in the hosting environment, never in the code. | In place |
| NFR-10 | No tokens, passwords or location trails in logs. | In place |
| NFR-11 | Location collected only during tracked hours and only after consent. No document numbers or scans. | In place |
| NFR-12 | Google Maps sees only the map area viewed and search text. Worker positions are drawn in the browser. | In place |
| NFR-13 | Personal data stored and backed up in the deployment's country. | Production hosting |
| NFR-14 | Backups with point-in-time recovery; a second copy in another zone in the same country; a restore drill every quarter. Targets: data loss at most 15 minutes, recovery within 4 hours. | Production hosting |
| NFR-15 | Exports and archives on persistent storage. | Before production (the pilot's disk is temporary) |
| NFR-16 | The timed jobs (day close, pending visits, schedule fill, future profile changes, alerts, document expiry, retention, archive) run every day. | Before production on Render (no worker service on the pilot) |
| NFR-17 | Performance at 500 workers and 100 dashboard users: lists under 0.3 s; planner week under 1.5 s; 200-event upload under 0.5 s; phone change sync under 0.3 s; one day's attendance recalculation under 2 s; payroll draft under 3 minutes in the background; exports up to 50,000 rows under 2 minutes. | Measured locally (performance report) |
| NFR-18 | Location volume: about 60,000 events a day, 22 million a year, at 500 workers. | Designed for |
| NFR-19 | Maintenance outside 04:00–18:00 local time (the workers' day). | Operations |
| NFR-20 | Web: keyboard navigation, visible focus, sufficient contrast. English first; Arabic and right-to-left later. | In place (English) |
| NFR-21 | Legal review (UAE PDPL; Saudi PDPL and SDAIA) before go-live in each country. | Client action |

---

## 6. Known limitations of the pilot (release 1.41)

These are being addressed. None of them changes the requirements above.
- The automatic month-end draft (FR-PY-04) is started by Admin from the Payroll page; the timed start is not yet switched on.
- On the Render pilot the server runs the timed jobs itself (day close, the daily schedule fill, profile changes, alerts). The free plan sleeps when idle, so they run late and catch up when it wakes; alerts can only fire while it is awake.
- Phone change records older than 60 days are deleted, but a phone offline for longer is not yet told to take a fresh copy.

---

## Appendix A: Company settings (defaults)

| Setting | Default |
|---|---|
| Currency | AED (UAE), SAR (Saudi Arabia) |
| Default weekly off day | Sunday (UAE), Friday (Saudi Arabia) |
| Overtime divisor | 208 hours |
| OT1 / OT2 multipliers | 1.25 / 1.5 |
| HR overhead | 5% |
| Provisions per month: visa, air ticket, uniform, accommodation, medical | 132, 65, 30, 550, 65 |
| Gratuity days per year / leave salary divisor | 30 / 12 |
| Standard hours when none is set | 8 |
| Job unit day (for splitting job hours into days) | 9 hours |
| Default planned times: leave accommodation, first site, break, last site, return | 05:00, 06:00, 30 min, 15:30, 17:00 |
| Grace period | 10 minutes |
| Minimum visit | 10 minutes |
| Tracking-gap review threshold | 15 minutes |
| Maximum travel between boundaries | 90 minutes |
| Reassignment notice | 3 days |
| Draft payroll after month end | 5 days |
| Alarm before planned departure | 30 minutes |
| Geofence circle radius | 300 m |
| Phone location checks: approaching / on site | every 60 s / every 300 s |
| Days of schedule sent to phones | 30 |
| Document expiry warning | 30 days |
| Live map "active" window | 15 minutes |
| Pending-visit reminder | every 24 hours |
| Occurrences generated ahead | 13 months |
| Base Planner filled ahead | 4 weeks |
| Default password valid for | 7 days |
| Login lockout | 5 attempts, 15 minutes |
| Location accuracy limit | 100 m |
| Phone clock tolerance / future events / oldest event accepted | 120 s / 300 s / 7 days |
| No-activity alert after / silent phone after | 60 minutes / 24 hours |
| Google Maps soft limits per month: map loads / searches | 7,200 / 2,400 |
| Budget-only staff types | Chosen by Admin from the staff type list |
| Retention (proposal, to confirm with counsel) | Location events 13 months live, then encrypted yearly archive; attendance, payroll, reports and audit 7 years; leavers at least 2 years after end of service; phone change records 60 days |

## Appendix B: Attendance review reasons

| Reason | Meaning |
|---|---|
| Estimated exit | The exit was not recorded and was estimated from the last location inside. |
| Tracking off | Location was off for more than 15 minutes beyond the break. |
| Short hours | Worked less than required, beyond the grace period. |
| Other site | Visited a site that was not assigned that day. |
| Unscheduled work | Worked on a day with no assignment. |
| Device clock | The phone's clock differs from the server's. |
| Mock location | The phone reported a simulated location. |
| Weak location | A location near a boundary edge or of low accuracy. |
| No accommodation data | A driver's day without accommodation departure or return. |
| Midnight crossing | The shift crossed local midnight. |
| No attendance data | Planned work with no phone data (closed as absent). |
| Manual times | Times entered by hand by an Engineer or Admin. |
| Overtime | Overtime to approve before it is paid. |

## Appendix C: Owner confirmations since v1.0

| Date | Confirmation |
|---|---|
| 18–19 Nov 2026 | Transport removed; drivers measured camp to camp. No email. OT2 = public holiday or own weekly off only. Missed hours deducted at basic ÷ 208. Roles: Supervisor views and requests; Superintendent edits the plan and approves; Engineer approves and enters times by hand. One supervisor per worker. Breaks: company default, seasonal rule, crew break. Gratuity basic ÷ 365 × 30; leave salary basic ÷ 12. Salary and cost data Admin only. |
| 19–20 Nov 2026 | Visibility is worksite-based. The country on a record decides its rules, not who sees it. No push notifications in this version; no weekly scorecard. Login lockout after 5 attempts for 15 minutes. Import from the fixed template only. |
| 23 Nov 2026 | Only Admin creates worksites and employees, runs imports, adds groups and zones, and deactivates or reactivates. Staff types and grade codes are managed lists; grade codes come from salary revisions. |
| 25 Nov 2026 | Google Maps only. Base Planner filled 4 weeks ahead, public holidays scheduled as normal. Absent days at day close; manual times. Costs shared by approved attended minutes. |
| 30 Nov 2026 | Settings, holidays and consent notices changed by Admin only. Future-dated profile changes. Holiday changes reach phones at the next sync. A worker scheduled on a holiday gets a working day on the phone; the phone's times follow attendance's time rules and crew break. |
| 2 Dec 2026 | Time rule levels: company default, company season, worksites, drivers, employee (no team or outdoor/indoor rules). Mixed day: start from the first site, end from the last, the longest break. The crew break gives way to a longer season or worksite break. Who edits which level. |
