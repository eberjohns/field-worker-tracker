# 10 - Web Dashboard: Views and Sections

React + Vite + TypeScript. Desktop-first (tablet usable). English first; layout must not block RTL/Arabic later. All times display in the **site's local time zone** with the zone shown on detail screens.
The scope and role rules in `02-roles-and-permissions.md` apply to every screen: hide what a role cannot do **and** rely on the API to enforce it.

## 1. Shell and shared patterns
- **Building blocks** (ADR-031): pages are built from `web/src/ui` only. That covers Modal, ConfirmDialog, toasts and AlertBanner, DatePicker, DateRangePicker, Calendar, ScrollArea, TextField, NumberField, Select, LookupSelect, Tabs, Menu, Tooltip, Badge, EmptyState, Skeleton and PageHeader.
  - **Tokens:** colours, spacing, radii, type and shadows are in `ui/tokens.css` (`fw-*` in Tailwind).
  - **Gallery:** `/dev/ui` shows every component and state (development builds only).
  - **Confirmations and messages:** `useDialogs().confirm/prompt` and `useToast()`, never `window.alert/confirm/prompt`. An error toast shows the server's message, and for a 422 one line per field.
  - **Dialogs, toasts, banners (Batch 10 C, `design/mockups/10c-dialogs-and-notifications.png`):**
    - Three dialog variants, all centred with an icon in a soft circle: **success** (`dialogs.success`: green check, title, text, an optional secondary action and a green "Done"), **confirm** (`dialogs.confirm`: warning icon; the destructive action is red and Cancel has focus) and **error** (`dialogs.error(err)`: red cross, the server's message, the field errors of a 422 in a red box, and a red "Try again").
    - **Type-to-confirm** only for irreversible actions: deactivating an employee, worksite, job item, time rule or reporting line (DEACTIVATE), the database reset (RESET), a Tally ID change (CHANGE), payroll approval (APPROVE) and the archive retention purge (PURGE). The action button stays disabled until the word is typed.
    - **Toasts** (`useToast`): success, info, warning, error; stacked bottom-right; success, info and warning leave after 5 s, errors stay until closed. Every "saved" message is a toast; pages no longer show inline success text.
    - **AlertBanner** for page-level messages that must stay: errors, read-only notices (for example Public holidays for non-Admins), the map usage limit.
    - **EmptyState** (icon, title, one line, optional action) on every list, table and report that can be empty; **skeletons** (SkeletonTable, SkeletonText, or a skeleton of the calendar) while data loads, never "Loading..." text.
    - **SidePanel**: a panel that slides in from the right (full width on a phone), used for a calendar day's details.
    - Status colours follow the mockups: green `#267947`, amber `#F58014`, red `#E02D33` (`--fw-success`, `--fw-warning`, `--fw-danger`), plus `--fw-success-muted` for "Covered".
  - **Dates:** one DatePicker. Dates show as "25 Nov 2026"; typing is day-first ("25/11/2026"); values are ISO.
  - **Scrolling:** one scrolling region per panel, so panels never scroll twice. Scrollbars blend in (owner, 1 Dec 2026): one global rule in `tokens.css` gives every scrolling element a thin thumb in the `--fw-scrollbar` colour (light and dark), no track and no arrows, invisible until the area is hovered, has keyboard focus or is scrolling (`installScrollActivity`). Horizontal strips (tab headers, chip rows) use `<HScroll>`: no scrollbar at all, a soft fade on the side that has more content, and scrolling by wheel, drag and arrow keys; `Tabs` and the Reports tabs use it (Settings has a side menu since v1.98.0). Inside a Modal only the body scrolls. Maps embedded in a scrolling page use cooperative gestures: the wheel scrolls the page, Ctrl/Cmd+wheel or two fingers zoom the map. An empty list shows an EmptyState, not an empty scroll box.
  - **Long tables** (release 1, client feedback 22 Dec 2026: sideways scrollbars only at the bottom of long tables): a `.fw-table-scroll` box scrolls both ways inside the window's height (`--fw-table-max-height`, default the window less 16rem), so its sideways scrollbar is always on screen and always shown. The header row stays at the top; `.fw-sticky-first` keeps the first column at the left, `.fw-sticky-check` the checkbox and the Tally ID (Employees), `.fw-head-block` keeps two header rows together (Attendance). Used by Employees, Attendance, the Reports results, Payroll (draft records and the two run tables), Pending Visits, Approvals (three tabs), Documents, Users, Devices and Audit Logs.
  - **The check:** `pnpm run lint` refuses new browser dialogs, native date inputs, hand-made overlays and direct imports of libraries the ui layer wraps. Since Batch 10 B the baseline (`web/scripts/ui-rules-baseline.json`) is empty: there are no exceptions.
- **Layout** (Batch 10 B): left navigation, top bar with the page title and the user. The logo (also the favicon: `web/public/favicon.svg`, a 32 px PNG and an apple-touch-icon) links to the dashboard and is never covered. The collapse button is in the sidebar footer, and the collapsed state is remembered in the browser. The browser tab shows "<page> · Field Worker Tracker".
- **Small screens** (Batch 10 B review): below 768 px the sidebar is a drawer opened from the top bar's menu button, and the page padding is smaller. Wide grids, such as the planner roster and tables, scroll sideways inside their card. Date fields in older forms use the DatePicker's `lg` size (36 px), so they line up with the inputs beside them; filter bars use `sm`.
- **Data freshness** (Batch 9 step 3): pages read through a client cache. A page visited in the last 30 s shows at once without asking the server; after that it shows the last data at once and updates it in the background. Your own changes show straight away (any save marks the cache stale), and other people's changes within 30 s (5 min for groups, zones, salary revisions and the supervisor list), or at once with the page's Refresh button or a reload. Signing out clears it. Pages load their code on first visit; hovering a menu item loads it ahead.
- **Menu groups** (`web/src/components/layout/nav.ts`): Overview (Dashboard, Live Map) · Planning (Base Planner, Operational Planner, Leave, Approvals, Staffing Gaps) · Workforce (Employees, Documents, Devices) · Sites (Worksites, Boundaries, Accommodations) · Time & Pay (Attendance, Pending Visits, Payroll, Salary Structures) · Reports (Reports, Generated Reports) · Admin (Master Data Import, Settings, Users & Security, Audit Logs, System). Items a role can't use are hidden, and a group with none left is hidden. Staffing Gaps opens the Operational Planner at its gaps banner (`#staffing-gaps`, all gaps listed); Accommodations opens the Worksites page on its tab (`?tab=accommodations`).
- **Lists**: server-side filtering, sorting and cursor pagination; saved filter chips; column chooser; CSV/XLSX export where the report catalog allows.
- **Detail pages**: header with key facts and status chips, tabs for sections, "History" tab showing audit entries for that record.
- **Times of an employee's day** (client feedback, 11 Dec 2026): always in the employee's own country time zone, never UTC or the viewing computer's zone. Where countries mix, the zone is named: the Attendance list puts "Dubai time" / "Riyadh time" under each date; the day's drawer says "Times in Riyadh time" and its comments and versions read "7 Dec 2026, 07:00 Riyadh"; the Live Map's trail replay shows "07:04:09 Riyadh". Reports open on **All countries** (money reports: one country, for the currency) and their time columns follow each row's employee, with a Time Zone column.
- **Forms**: inline validation from API error `errors[]`; optimistic-lock conflict shows "changed by someone else - reload".
- **Empty / loading / error states** are designed for every list (skeleton rows; a clear empty message with the next action).
- **Warnings pattern**: scheduling warnings appear in a confirmation dialog listing each warning; the user acknowledges to proceed.
- **Maps** (ADR-033): Google Maps only (Maps JavaScript API, advanced markers, Geocoding on a Search button), behind one map interface (`web/src/features/map/port.ts`); Terra Draw with its Google adapter for polygon editing; Turf for instant geometry checks. Every map opens on the road map; satellite and hybrid through Google's own control (the boundary editor stays on the road map by default until the legal question on drawing over imagery is answered). One map per page, created once and reused across tabs, dialogs and in-app navigation; markers and polygons update in place; the Live Map never reloads the map on refresh or stream reconnect. Lists and previews show a boundary as a small SVG outline; the real map opens on the Boundary tab, "Show on map" or a boundary dialog. Place search runs only when the user presses Search (no autocomplete, no reverse geocoding) and stores nothing. If the key is refused or over quota, the map area shows "Map unavailable today (usage limit reached)" and the rest of the page works. Worker coordinates are drawn from our API as markers in the browser, never sent to Google as data. The boundary editor's instant checks (`geo.ts`): at least 4 positions, coordinates in range, longitude/latitude not swapped, no self-crossing, a valid ring; PostGIS still decides on save.
- **Accessibility**: keyboard operable, visible focus, ARIA for the scheduler grid, colour never the only signal (icons/text on status chips), drag-and-drop always has a button alternative.
- **Status chips**: business status (PRESENT/PARTIAL/ABSENT) and review status (AUTO/PENDING_REVIEW/APPROVED/REJECTED) are always separate chips.

## 2. Navigation by role
| Section | Admin | Engineer | Superintendent | Supervisor |
|---|---|---|---|---|
| Overview | yes | yes | yes | yes |
| Documents (expiry) | yes | read (scope) | read (scope) | read (scope) |
| Live Map | yes | yes (scope) | yes (scope) | yes (scope) |
| Approvals inbox | yes | yes | - | - |
| Generated Reports | yes | yes | operational only | operational only |
| Pending Visits | yes | yes (manage) | read | read + explain |
| Employees | yes | yes (scope) | yes (scope) | yes (scope) |
| Worksites and Jobs | yes | yes | yes | yes (read) |
| Planner (roster, year plan) | yes | yes | read + reassignment request | read + reassignment request |
| Leave and Gaps | yes | yes | read | read |
| Attendance | yes | yes (+approve) | read | read + comment |
| Payroll and Cost | yes | read (scope) | - | - |
| Reports | all | scope | scope | operational only |
| Settings | yes | read | - | - |
| Imports | yes | - | - | - |
| Users and Devices | yes | - | - | - |
| Audit | yes | - | - | - |

## 3. Screens

### 3.1 Auth
Login with username (the Tally ID; `ADMIN001` for the Admin) and password. New, imported and reset accounts sign in with the company default password (DEC-74) and must change it at first login; an Admin can reset a password (back to the default) or unlock a locked account (DEC-53, DEC-66). There are no invite or reset emails (DEC-62). Session expiry returns to login with the return URL.

### 3.2 Overview (`/`)
Role-aware widgets (derived or cached, never editable):
- **Today** (management dashboard): attendance so far (PRESENT / PARTIAL / ABSENT / not yet started), **active vs offline workers**, **pending visits**, **late arrivals**, **overtime hours today** (provisional), entries logged, no-activity alerts, PENDING_REVIEW count.
- **Staffing**: understaffed occurrences this week, open staffing gaps, boundaries still to draw (n of m).
- **Devices**: stale devices, devices with sync lag, location-permission problems.
- **Documents**: expiring in the next N days.
- **Admin/Engineer only**: payroll run status, items blocking finalization.
- **Admin only: System needs attention** (red banner at the top; owner 16 Dec 2026, audit REL-2/3): the job runner has stopped, a timed job failed or hasn't succeeded for 26 hours, the last backup failed or is more than 26 hours old, the remote copy failed, no backup is recorded yet (servers), or a day close left worker-days open (with their Tally IDs). Each line ends with the time (*Last failure*, *Last success*…); the banner links to Settings › System. Nothing shows when all is well.
Each widget links to the filtered list.

**Pending actions & alerts** (Batch 10 B): one section per type, in this order, each with its count, the 5 most recent items and "View all". A role sees only the sections for pages it can use:
| Section | Source | View all | Roles |
|---|---|---|---|
| Document expiry | `DOC_EXPIRY` alerts | Documents | Admin |
| Cover needed | `COVER_NEEDED` alerts | Operational Planner, gaps | Admin, Engineer, Superintendent, Supervisor |
| Leave approval | approvals inbox, leave | Approvals, leave tab | Admin, Engineer, Superintendent |
| Reassignment approval | approvals inbox, reassignments | Approvals, reassignments tab | Admin, Engineer, Superintendent |
| Attendance review | approvals inbox, attendance | Approvals, attendance tab | Admin, Engineer, Superintendent |
| Pending visits | open pending visits (`?limit=5`) | Pending Visits | Admin, Engineer, Superintendent, Supervisor |
| Boundary queue | worksites and accommodations without a boundary | Boundaries | Admin, Engineer |
| Unassigned worksites | worksites with no supervisor (DEC-57) | Worksites | Admin |
| Device & tracking alerts | `TRACKING_INTERRUPTED`, `STALE_DEVICE`, `NO_ACTIVITY`, `CONSENT_WITHDRAWN` alerts | Devices | Admin, Engineer, Superintendent |

**Attendance decisions wait for the day to end** (release 1, client feedback 22 Dec 2026): until the scheduled end plus grace, in the employee's country time, the day's Review panel and the Approvals row say *Can be decided from HH:MM City time on …*, and Approve and Reject are disabled. Under *Review & Comments*, **Decisions** lists each decision (newest first): Approved or Rejected, by the approver's name · designation, the date and time in the employee's zone, and the decision comment. Comments show their author's name · designation.

### 3.3 Employees
**New employee** form: the *Role* limits the *Trade / Designation* dropdown to the designations for that role, and *Designated Driver* is disabled for an Engineer ("An Engineer can't be a designated driver."); changing the role clears a designation or driver flag that no longer fits (DEC-94). The profile's *Edit Role / Grade / Driver* dialog filters the designations the same way and disables *Yes* for an Engineer. *Assigned Accommodation* is required for a Worker ("Choose a camp or Self accommodation"; *Self accommodation* is an option) and marked *(optional)* for the other roles, blank by default (owner, 2 Jan 2027; client feedback 22 Dec 2026). *Join Date* is required ("Payroll pays from this date."). The Profile tab has a *Join date* field for the Admin (owner, 22 Dec 2026); when it is empty it says payroll drafts list the worker until it is set, and it can't be cleared.
**List** (`/employees`): the **search** (name or Tally ID) has its own full-width line above the filters, with a *Clear search* (x) button and Esc to clear (release 1, `ui/SearchField`). The staff type and grade filters list the values employees have, retired ones marked "(retired)" (v1.44.1). grouped by Supervisor (toggle to flat). Columns: Tally ID, name, role, SGD, grade code (Admin/Engineer), supervisor, superintendent, engineer, weekly off, accommodation, active. Bulk-select -> **Bulk update** dialog (accommodation, break minutes, weekly off day).
**Detail** (`/employees/:id`) tabs:
1. *Profile* - editable per role; weekly off day editable inline. **Deactivate** (Admin) asks for the **Last working day** (default today; DEC-90): saved as the employment end date, the leaving month is paid up to and including it, and schedules after it are cancelled (the impact preview counts them). A **deactivated** employee's page shows their **Last working day** (or "not set") with a date and *Save* (Admin): payroll leaves them out until it is set. **Country** (DEC-86): shown read-only with **Move to another country…** (Admin). The dialog asks for the new country, the month it starts (the 1st: this month only on the 1st, else the next twelve), the salary in the new country's currency (the Salary tab's fields) and a reason. *Move now* when dated today; otherwise *Schedule the move*, and the field shows "Moves to … on …" with **Cancel the move** (which removes its salary row too) until the date. The button is off while a move is pending. **Correct the country…** (Admin, DEC-87) is for a country entered by mistake: it is on only while the worker has no attendance, phone events, approved payroll or move (otherwise off, and its tooltip names what blocks it, e.g. "has 12 attendance days"). The dialog asks for the right country and a reason, lists the salary rows with their amounts in the new currency and a checkbox *These amounts are in <currency>* (required when there are rows), and lists the draft payroll runs to re-run (the ones the worker leaves and the new country's they join).
2. *Hierarchy* - supervisor, superintendent(s) and engineer(s) (several allowed), and team members.
3. *Schedule* - Mon-Sun **heatmap** (shade = number of assignments per weekday) and this week's ordered assignments.
4. *Attendance* - recent days with statuses.
5. *Documents* - visa/passport/ID/licence validity with expiry chips.
6. *Compensation* (Admin, Engineer-read) - Grade Code with history, salary line preview, provision overrides.
7. *Device* (Admin) - registered device, last seen, last acked cursor, sync lag, **Reset password** (Admin only: back to the company default password, after a confirm), **Reset device binding**.
8. *History* - audit.
**Hierarchy view** (`/employees/hierarchy`): tree Engineer > Superintendent > Supervisor > Workers.

### 3.4 Worksites and Jobs
**Worksite list** (`/worksites`): search by job number/name; filters group, zone, country, has-boundary, active. Warning chips: "No boundary".
**Worksite detail** (`/worksites/:id`) tabs: *Overview* (group, zone, dates, "Contract renewal no. (label only)" with a tooltip that it does not select the salary revision (BR-JB-08), **contract labour budget** (calculated from the job items, optional manual override) and a "boundary not set" warning), *Job Items* (table A/B/C...), *Boundary*, *Schedule* (Batch 10 C, replaces the Occurrences and Schedule views; see below), *Cost* (if authorized), *History*.
**Job Item editor**: structured frequency (unit + count + interval + weekday pattern), staff count, hours per worker, SGD (dropdown from the controlled list), planned grade, outdoor flag, break override. A **validation panel** shows declared vs computed activities/annual hours, expected occurrences count, and "N eligible employees for this SGD" (red if zero).
**Boundary setup queue** (`/boundaries`, Admin and Engineer): after an import every worksite and accommodation shows **"boundary not set"**. The queue lists them with progress (n of m done); "Draw" opens the boundary editor and returns to the next item. New sites can also be created directly in the UI.
**Boundary editor** (`/worksites/:id/boundary`): **search a place** (provider geocoding, query text only) to focus the map, then draw the polygon and save. search a job number, centre on the map (or current location), draw/edit a polygon, show area, validate (closed ring, no self-intersection), save -> sync fan-out notice ("will update N workers' phones").
**Groups / Zones / Accommodations** (`/settings/org` or under Worksites): simple CRUD tables; accommodation has its own boundary editor. **New Accommodation** (Accommodations tab, Admin and Engineer; owner 7 Dec 2026, DEC-74): code (pre-filled with the next free code, active or not, from `GET /accommodations/next-code`; editable), name and address. There is no location field: **Create and draw boundary** saves it and opens the boundary editor, which has its own map and place search, and the map point comes from the boundary. **Edit** uses the same form (the code can't change). Deactivate stays Admin only (DEC-61). **Active / Deactivated / All** (Admin; release 1, client feedback 22 Dec 2026): a switch above the list, each with its count; on Active a line says how many deactivated ones are hidden, with *Show deactivated*. Deactivated rows are greyed with a *Deactivated* badge and a **Reactivate** button; the confirmation says what it does. The page loads both lists, so the counts are always right; others see only active ones. An **Employees** column counts the active employees who live there; while it isn't 0, **Deactivate** is off and its tooltip says to move them to another accommodation first (owner, 1 Jan 2027).

**My Location** (boundary editor, owner 7 Dec 2026): the map moves to the device's position only when it is inside a covered country and accurate to 2 km. A desktop without GPS often reports a guess from its internet connection (another country); then a warning says why and suggests the place search instead.

**New worksite wizard** (DEC-74): no *Contract renewal no.* and no *Manual labour budget*; the budget is always calculated from the salary revision and job items. Both fields stay on the worksite (detail page, import columns) for existing data.

**Add employee**: *Trade / Designation* starts empty and offers only the managed list (Settings › Managed Lists), for every role.

**Country differs (DEC-73).** In both planners' worker pickers, workers from another country than the site's are listed after the site's own, with an amber *Country differs* line; adding one shows a warning toast but is allowed. The worksite wizard marks a supervisor from another country and repeats it on the review step. Every country picker and label comes from the central list (doc 16 §5).

**Worksite Schedule tab** (Batch 10 C, `design/mockups/10c-worksite-calendar.png`). One request per month or week shown (`GET /worksites/{id}/calendar`), cached like other pages. No money.
- **Header:** previous/next, a month picker and a Month | Week toggle.
- **Cards** for the period in view: Required hours, Planned hours, Gaps (days), Done (approved attended hours).
- **Month grid**, Mon–Sun; days outside the month are greyed. Each day shows its status (on a phone, a coloured dot):
  - *Not applicable*: nothing is required that day.
  - *Gap*: required, nothing planned; or a past day whose approved attendance has no hours (for example an approved ABSENT).
  - *Partly covered*: planned hours below required; or a past day whose approved attended hours are above 0 but below required.
  - *Covered*: planned ≥ required, today or later, or a past day without approved attendance yet.
  - *Done*: a past day whose approved attended hours reach the requirement.
  - A past day with approved attendance is judged by that attendance alone, not by the plan (owner, on PR #54). Each legend entry has a tooltip with its rule.
  - Weekly-off and leave covers count as planned; people on approved leave do not.
- **Monthly and longer items** with a window (8 days or more): once scheduled, the scheduled days carry the window's requirement (spread over them by planned hours). While a window is unscheduled, the days of the week it is due (the suggested due date, or today if later) get a small "due this week" marker; when the window has ended unscheduled, its last day is a Gap.
- **Right side:** the legend and a Job Items filter (checkboxes, all on). Unticking items recomputes the statuses and the cards in the browser from the per-item figures (`web/src/features/schedule/calendar.ts`, the same rule as `fw.rules.scheduling.day_status`). Attended hours with no plan that day count only when all items are shown.
- **Week view:** one row per job item with planned / required hours per day, coloured by status, and a row with the day's status.
- **Clicking a day** opens a side panel: each job item due that day with required vs planned staff and hours, who is planned (covers marked "Covers <Tally ID>"), attended hours, a "due this week" note for unscheduled windows, and "Open Operational Planner" on that date (Admin, Engineer, Superintendent, Supervisor).

### 3.5 Planners (`/operational-planner`, `/base-planner`)   (the old `/planner` page and its `/schedule/coverage` view were removed in v1.45.2; full design: `design/D1-rebuilt-planner-specification.md`, `design/D2-leave-and-reassignment.md`)
- **Roster** (default): workers down, days across (Mon-Sat plus Sunday), each cell a list of **site chips with hours** or a marker (SKIPPED holiday, WEEKLY_OFF, ON_LEAVE, TO_BE_COVERED, FREE). Row totals show allocated vs standard hours; filters by supervisor, engineer, group, staff type; compact and expanded modes; **export to Excel in the client's layout**.
- **Coverage** view: job-centred (worksite > item > day cells with assigned/required, TO_BE_COVERED slots).
- **Header** (Operational and Base Planner, owner 1 Dec 2026; `features/planner/PlannerHeader.tsx`): compact and sticky, about 90 px on a 1440×900 screen. There is no in-page title (the top bar names the page); the description is in an info tooltip. Row 1 is the toolbar: week navigation with Current Week, Coverage / Worker Roster, crew filter, search, sort, Undo/Redo as icon buttons. It stays one line and scrolls sideways on a phone. Row 2 holds the actions (Request Reassignment, Reassignments history, Export Roster, Export Assignments, Import Assignments), which collapse into a **More** menu below the md breakpoint, then status pills (draft mode, saving, view only) and a **Legend** popover. The Base Planner has no week or actions.
- **Extra staff on leave** (19 Nov meeting item 5): a worker added in the Operational Planner (not from a template) who is on approved leave shows the same **TO_BE_COVERED / Leave Gap** label as a base-planned worker, tagged "Extra Staff", and appears in Staffing Gaps until covered. The cover picker leaves out workers on leave and workers already on a conflicting job that day.
- **Export Assignments / Import Assignments** (Operational Planner header, Admin, Engineer, Superintendent; meeting item 6): export the week in view as .xlsx. The import takes the same file, runs **Check file** first (what would be added, what already exists, row errors), then **Import** adds only new assignments. Nothing existing is changed or removed. It replaces the old "Import Schedule" link to the Master Data Import, which has no assignments sheet.
- **Year plan**: standing assignments by job item with date range and weekday pattern; the **workers side panel** lists workers with allocated hours this week/month against standard hours and leave, ranked by grade group (exact staff type first).
- Assign by click or drag with a button alternative; warnings (over standard hours, weekly off, grade-group mismatch) in a confirmation dialog.
- **Leave** and **temporary reassignment** open from any cell or slot; requests go to the Approvals inbox.
- **Leave screen cover dropdowns** (record leave, bulk cover; 19 Nov meeting item 5): workers on leave, already covering another leave, or on a PERMANENT job in the dates are left out (`/leave-requests/cover-availability`). The **Off-Day Mismatch** warning shows only when the leave includes the cover's weekly off day; a different off day outside the leave dates doesn't matter.

### 3.6 Attendance   (daily table layout: `design/D3-time-rules-and-attendance-report.md`)
**List** (`/attendance`): date range, supervisor, employee, review status, business status, flags. Columns: date, employee, planned vs actual first entry/last exit, break, worked, variation (signed), OT, assigned/completed, business chip, review chip, flags.
**Exceptions queue** (`/attendance/exceptions`): PENDING_REVIEW items grouped by supervisor; filters by flag; bulk-open next.
**Planned Times** (detail drawer, v1.44.0; levels v1.45.0): the five planned points, each with the winning rule, its **Level** (Company default, Company season, Worksites, Drivers, Employee) and, for a Worksites rule, the **Site** (job number and name), or "Company default settings", or "Salary structure (crew break)". Calculations made before v1.44.0 show "Not recorded" until the day is recalculated with changed inputs; those made before v1.45.0 show the scope instead of the level.
**Detail / timeline** (`/attendance/:id`):
- Header: employee, date, chips, calculation version selector.
- **Planned vs actual** table (accommodation departure, first-site entry, break, last-site exit, accommodation return, total period, worked, variation).
- **Timeline + map**: events, worksite polygons, location points, visits, **tracking gaps**, accommodation departure/return; each item tagged OBSERVED or INFERRED; "show raw pings" toggle. Straight lines are labelled "estimated path".
- **Flags** panel explaining each flag in plain words.
- **Comments** (Supervisor can add) and **Approval history**.
- Decision bar (Engineer/Admin): Approve, or Reject with required reason.
- *Versions* tab: each calculation version with the reason it was created.

### 3.7 Alerts (`/alerts`)
No-activity, stale device, sync lag, document expiry, staffing gaps. Resolve with a note.

### 3.8 Payroll and Cost (`/payroll`)   (design: `design/D4-month-end-and-reports.md`)
- **Salary structures**: per-worker table (Tally ID, Worker Name, Hours / Break, then the amounts, Effective, Actions; owner, 2 Dec 2026). There is no Currency column: one line above the table says "All amounts in AED" (or each currency with its country when the filter shows both countries; then each row shows its country next to the Tally ID). History per worker; imported from the salary template.
- **Payroll runs**: Admin creates the **draft** for the previous month (manual (owner, 2 Dec 2026, audit H6)); from the 1st of each month the Dashboard shows Admin a "Payroll draft not created yet" banner until it exists. Run page: totals, **issues** (attendance still pending review, workers without salary (left out of the employer cost total, which says how many), missing standard hours, workers with no scheduled work this month with their Tally IDs; for information, the joiners and leavers with their Tally IDs, prorated by calendar days; inactive workers with no last working day, not in the draft: "set it, then re-run", DEC-90), records table (Std / Sched / Worked: a driver's Sched is their planned camp-to-camp hours, marked *camp to camp* (DEC-76); it shows **Not tracked** for a non-worker with no plan and no attendance; a record without a salary structure shows "—" for gross, net and staff cost with a *Missing salary structure* flag), **Re-run** (Admin), **Cancel Draft** (Admin, asks for an optional reason; the run stays in the list as CANCELLED, struck through), **Approve** (Admin). Approved and cancelled runs are read-only.
- **Generate dialog** (DEC-79): country (from the country list) and **payroll month** (month and year; it opens on the previous month). It shows the period (1st to the month's last day) and what the month already has: a draft (generating re-runs it), an approved run (Generate disabled) or another run covering part of the month (Generate disabled; cancel that draft first).
- **Generating a draft** (Batch 9 step 4): Generate and Re-run start a background job, and a progress bar shows "Calculating employees 120 / 580", then "Writing month-end reports 4 / 11". You can leave the page: the draft keeps going, and when you come back the bar is shown again. When it is ready, the new run is selected and a toast says so; if it fails, the toast gives the reason and nothing is saved. While a draft is being generated, Generate and Re-run are disabled; starting the same month from another tab shows the running job instead.
- **Record detail**: salary portion (for a joiner or leaver, a *Prorated: d of D days (from to to)* line under the monthly allowances, DEC-90), OT1/OT2 hours and amounts, gross/net pay (employee side) and, separately, provisions, per-month provision, total staff cost, HR OH 5% and **final total staff cost** (employer side).
- **Job budget** (revision file) with budget vs actual per job. The actual cost says how much of it is supervision and how much of that is unbudgeted (DEC-77). The issues panel counts non-workers costed by the overhead pool.
- **Planned vs actual** (worksite page, Admin): a budget-only line says whether its actual is the plan or the real supervision cost from payroll; supervision cost with no matching line is its own row, *Supervision, unbudgeted*; the worksite total says how much of the actual is supervision (DEC-77).

### 3.9 Reports (`/reports`)
Hub listing the reports available to the role (15 reports: daily attendance, monthly attendance, employee movement, site visits, employee utilization, job costing, payroll, provisions and staff cost, transportation time, late arrival / early departure, project attendance summary, pending visits, staffing gaps, document expiry); each opens a filter bar, results table, chart where useful, and **Export to Excel** (CSV/PDF where defined). See `12-reports.md`.

### 3.10 Settings (`/settings`)
**Side menu** (release 1, client feedback 22 Dec 2026: the tab strip scrolled sideways and Passwords was hard to find): every section is listed on the left, in groups: *Company & rules* (Company Settings, Time Rules, Resolver Check Tool, Public Holidays), *Lists & pay* (Budget-Only Roles, Managed Lists, Leave Types), *Access & privacy* (Passwords, Consent Notice) and, for the Admin, *System* (System, Archive & Retention, Clear Database). The menu stays in view while the section scrolls; in a narrow window it sits above the content in two columns. Opening a section sets `?tab=` in the address, so it can be linked and reloaded.
Sections: *Company* (settings by group, per-country values, every change effective-dated with history), **Time rules** (DEC-71: planned times and break by level: Company default, Company season, Worksites, Drivers, Employee), **Public holidays** (see below), **Budget-only staff types** (tick the types found in job items), **Leave types** (Admin only, DEC-78: Paid / Unpaid per leave type, effective from the as-of date, for the country in view or all countries; marked pending client confirmation), *Provision values*, **Default password**, **Consent notice** (versions per language).
Banner on every change: "affects dates from <start date>; earlier days and approved payroll are unchanged".
**Clear Database** tab (Admin): shown only when `GET /settings/reset-database` says it is allowed, so never in production (DEC-81); local and staging keep it.
**Company** tab (audit 2026-12-01 H2): non-Admins don't see the pay and cost settings (doc 16 §2.1). The **Passwords** tab (DEC-74) has **Company default password**: whether it is set and when, how many active accounts still use it, and a form to set or change it (typed twice; never shown). The tab opens directly with `/settings?tab=password`. A signed-in account that must change its password sees only the change-password form; the server refuses its other requests. **Add employee** says the new account signs in with the default (or warns that none is set); **Users** shows each account's password state (*Company default*, *Must change*, *Changed*) and **Reset password**; **Imports**, after a commit that made accounts, says how many sign in with the default, or links to Settings › Passwords when none is set.
**Managed lists** tab: staff types have a *Grade level* column (Admin: a dropdown of the levels the active grades have, or *Any grade*); a designation with a level filters the Grade Code dropdowns to that level and the adjacent ones, with a line under the dropdown ("Team Leader is G3: showing G2–G4."; client feedback 22 Dec 2026). Since v1.44.1, a line at the top explains that deactivate means retired (can't be chosen for new records; existing records keep it). Deactivate first shows how many active employees and job items use the value and whether it is a budget-only role; the last active staff type can't be deactivated. A worksite's Job Items tab has a staff type filter built from its items.
**Time rules** tab (v1.45.0, DEC-71): a line explains the levels (Employee > Drivers > Worksites > Company season > Company default), inheritance, the mixed-day rule and the crew break; filters by **Level** and by **Worksite** (Worksites rules covering it). The table shows each rule's level badge, what it applies to ("Everyone", "Every driver", the site count with the first job numbers, or the person), the dates with In effect / Upcoming / Ended, the five times (· = inherited) and the standard-hours change. **New rule** (Admin all levels; Engineers and Superintendents Worksites and Employee) opens one form: Name, Country, **Level**, **Applies to** (Worksites: a multi-select with job-kind chips A/B/C, group and zone selects and a search, "Select all shown"; Employee: a search by Tally ID or name; nothing for Company or Drivers), **Effective from / until**, the five times with a clear button each (blank = inherit; the company default needs all five), the standard-hours change and notes. **Edit** has "Changes take effect from" (default today; a later date splits the rule) and can clear a time or the end date; **End** sets the last day; **Remove** deactivates after a confirm. An amber warning names any active company default missing a planned time. The **check tool** resolves a worker's day with their scheduled sites (no outdoor/indoor toggle) and shows the level of each source.
**Worksite page > Overview** and **Employee page > Profile** (v1.45.0): a **Time rules** section with the rule in effect today, upcoming ones (ended on request), each with its level, dates and the times it sets, Edit / End / Remove for those who may, and **Add rule for this site** / **Add rule for this person** (the form opens with the level and target filled in).

**Public holidays** (Batch 10 C, `design/mockups/10c-public-holidays.png`). The page's own Country select (the configured countries, AE and SA) and Year select replace the Settings header's filters on this tab, with a Year | Month toggle.
- **Year view:** 12 mini month calendars with the holiday days highlighted (a lighter green when subject to moon sighting). Clicking a month name opens it in Month view.
- **List** on the right: consecutive days with the same name are one holiday shown as a range ("20–22 Mar", "30 Mar – 1 Apr"); a moon icon marks "subject to moon sighting"; the footer shows the total number of holiday days. The top-right chip shows the same count.
- **Month view:** one large month with the holiday names on the days.
- **Admin** (DEC-67): click a day or "Add holiday" to add one (first and last day, name, moon flag); click a holiday in the list or on the calendar to edit its days, name or flag, or remove it. Others read the page, with a read-only banner.
- A change on a date that has attendance inside an approved payroll is refused (`HOLIDAY_PAYROLL_LOCKED`), shown in the error dialog.
- **Empty year:** an empty state with "Add holiday" (Admin).

### 3.11 Imports (`/imports`)
Upload -> **Preview** (counts per sheet: create/update/unchanged, warnings, errors; filterable row table with stable codes) -> Commit -> Result summary; download error report; history of batches with rollback where allowed. Link to download the template. After a commit that corrected countries (DEC-87), a **Countries corrected by this import** panel lists each worker by Tally ID and name with "Country corrected from AE to SA. Salary now read in SAR, check it." and the draft payroll runs to re-run (or why a correction wasn't made).

### 3.12 Users, Devices and Audit (Admin)
Users list (invite, resend, deactivate). Each row shows the person's name with the username (Tally ID) under it (19 Nov meeting item 7). A **Locked** badge shows on an account locked after 5 wrong passwords (hover: until when), with an **Unlock account** button next to **Reset to Default** (Batch 7, DEC-66). Devices list with sync lag and last seen, revoke. Audit log with filters.
A mobile login refused with `DEVICE_MISMATCH` raises the Admin alert **Sign-in from another phone** (`DEVICE_MISMATCH_ATTEMPT`, one per worker per day, with the device model and the number of attempts), listed with the device and tracking alerts on the dashboard.

### 3.15 Documents (`/documents`)
Admin's expiry section (also visible read-only to other roles in scope): documents (Visa, Passport, Emirates ID, Labour Card, Driving Licence) by employee with expiry date, days left and status (OK / expiring within `document_expiry_lead_days` / expired), filters by type and supervisor, and a count tile on the dashboard. Dates are optional per employee and can be added or edited later here or on the employee's Documents tab. Since v1.44.1 the page opens on **Expired and expiring** with the company lead days (the same list as the dashboard's Document expiry section, expired first in red), and alerts appear as soon as a document is added, edited or imported.

### 3.13 Live Map (`/live`)
Near-real-time view of in-scope workers' **last known verified position** (not a continuous GPS stream; see `12-reports.md` section 4).
- **Place search** at the top left of the map (owner, 7 Dec 2026), as in the boundary editor: one geocode per Search press; it moves the map only.
- Map with streets/satellite toggle. Layers: worksite polygons and geofence circles (today's sites emphasised), accommodation polygons, **worker markers** coloured by state (ACTIVE / OFFLINE / tracking disabled) with a "last seen n min ago" label, accuracy circle on selection, clustering at low zoom.
- Side list with search and filters (supervisor, group, zone, state, SGD); click a worker to centre the map and open a card: name, supervisor, today's assignments, last event and age, tracking state, link to today's attendance timeline.
- **Scheduled** means scheduled work today, or a Base Planner template slot for today when no scheduled work exists for the worker that day (the phone does the same). Before 19 Nov meeting item 11 such workers showed as "Not Scheduled". The list refreshes from the live stream (debounced) as positions arrive.
- Updates arrive over the SSE stream with a polling fallback; a connection indicator shows "live" or "refreshing every 30 s".
- Each worker card shows **two ages**: the position's age (event time) and the device's last contact, so "last location 3 h ago, last contact 25 min ago" is distinguishable from a phone that has been offline for days (events may be uploaded a day or more later). Stale positions are visibly dimmed. Scope-filtered like everything else.
- **Ages read as people say them** (v1.42.0, one helper `dates.formatRelativeAge` for the card, the list and the marker tooltip): "just now" under a minute, "5 min ago", "3 h ago" up to 24 h, then "2 days ago", "3 weeks ago", months and years. Hovering shows the exact site-local date and time.
- **Polygons** come from `GET /live/boundaries` (scoped; drawn and imported boundaries alike). **Zoom to all boundaries** (top right of the map, clear of Google's map type switch at the top left) fits every loaded polygon.
- **Trail date picker:** days with recorded positions for the selected worker are shaded (one request per visible month, scoped like the trail); other days stay plain and selectable.

### 3.14 Pending Visits (`/pending-visits`)
The follow-up list from `12-reports.md` 3.10: filters by status, date, worksite, supervisor; rows show worksite, job item, assignee, due date, age, status and the latest explanation. Actions: Supervisor **Explain** (comment); Engineer **Reschedule** (opens the assign panel pre-filled, source FOLLOW_UP) or **Close** (reason required). Escalation badge once an OPEN visit is `pending_visit_escalation_days` (3) old; the **N+ Days Escalated Only** filter (N from the setting) asks the server for exactly those. Excel export.

### 3.16 Approvals inbox (`/approvals`)   (design: D2)
One list for Engineers (Admin sees all): **leave requests**, **temporary reassignment requests**, **overtime and variation rows** from attendance. Tabs with counts, bulk approve for attendance rows, reason required to reject, links to the cell or the attendance timeline. Badge in the top bar.
Since v1.19.0 the page fetches only the open tab, 50 rows at a time, with Prev/Next and "1–50 of N"; a new tab or status starts at page 1. The top-bar badge and the Dashboard read `GET /approvals/counts` (polled every 30 s) and never load the list; the Dashboard previews show the first 4 pending leave and reassignment requests, with the real counts in their headers.

### 3.17 Drivers and Transport
Removed: the client dropped transport (DEC-44). Drivers are ordinary employees with `is_driver`; their hours are measured camp to camp (DEC-49).

### 3.18 Generated Reports (`/reports/generated`)   (design: D4)
Every month-end and on-demand file with its name, period, country, version and generated time; filter and download again; shows who may see it. Month-end files appear automatically after the draft run.

## 4. Front-end stack (see ADR-002, ADR-006 and 13-architecture)
React, TypeScript, Vite; TanStack Router/Query/Table; Tailwind with our own component layer `web/src/ui` (ADR-031; shadcn/ui was not adopted); react-hook-form + zod; Recharts; API client generated from OpenAPI (`openapi-typescript`); maps: Google Maps JavaScript API behind a map interface, Terra Draw (Google adapter) and Turf modules (ADR-033). Exact versions are verified and pinned per `17-dependencies.md`; Leaflet is rejected.

## Settings > System (Admin, Batch 8)
- **Google Maps usage:** map loads and place searches per month for this environment, counted by the app (`GET /map-usage`), with bars against the soft limits (company settings `map_loads_soft_limit_month`, `geocodes_soft_limit_month`) and a warning when one is reached. Google's own quotas (runbook 08) are the hard stop.
