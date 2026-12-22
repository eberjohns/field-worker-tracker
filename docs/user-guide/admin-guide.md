# Admin guide

For the Admin account (`ADMIN001`). There is only one Admin; it is not an employee and never appears in plans, attendance or payroll.

Sign in at `https://fieldtracker.italianplanters.com/`. The menu groups are Overview, Planning, Workforce, Sites, Time & Pay, Reports and Admin.

## 1. Every morning (10 minutes)
1. **Dashboard.** Read the banners at the top first:
   - **System needs attention** (red): a timed job failed or is late, the job runner stopped, a backup failed or is more than 26 hours old, or a day close left some workers' days open. Each line says what and since when. Open **Settings › System** to see the jobs; *Run due jobs now* retries a failed job at once. If the job runner has stopped or a backup failed, tell the server operator (runbook 11).
   - **Payroll draft not created yet** (amber, from the 1st of the month): create last month's draft (section 6).
2. **Approvals** (badge in the top bar): leave requests, reassignment requests and attendance days with overtime, a variation or flags. Approve, or reject with a reason.
3. **Alerts:** no activity, a silent or stale phone, location turned off, sign-in from another phone, document expiry, staffing gaps. Resolve each with a note once handled.
4. **Attendance › exceptions:** yesterday's days waiting for review. A planned day with no phone events was marked **ABSENT** by the day close and waits for review.

## 2. People
- **Add an employee** (Employees › Add) or import them (**Master Data Import**). Each person gets an account: the username is the **Tally ID**.
- **The company default password** (Settings › Passwords): new, imported and reset accounts sign in with it once, then must choose their own. Set it before the first sign-ins; give it to people by hand. An account still on it after 7 days is locked; reset it.
- **Forgotten password:** Users (or the employee's Device tab) › **Reset password**: back to the default, signed out everywhere.
- **Locked after 5 wrong passwords:** it unlocks itself after 15 minutes, or **Unlock account** on Users.
- **New phone:** a worker is bound to the first phone they sign in on. On a new phone they get "contact Admin"; open the employee › **Device** tab › **Reset device binding**, then they sign in again. The old phone stops working.
- **Someone leaves:** Employee › **Deactivate**, with their **Last working day**. The leaving month is paid up to and including that day; their schedules after it are cancelled. If a deactivated employee shows "Last working day: not set", set it on their page, or payroll leaves them out and lists them in the draft's issues.
- **Moving a worker to another country:** Profile › *Move to another country…*, from the 1st of a month, with the salary in the new currency.
- **Documents:** visa, passport, ID, labour card and driving licence dates on the employee's Documents tab; the **Documents** page lists what is expired or expiring.

## 3. Sites
- **Worksites:** create with the wizard, or import. A new site shows "boundary not set".
- **Boundaries** (Sites › Boundaries): the queue of sites and camps without a boundary. *Draw* opens the map: search the place, draw the outline, save. Phones learn the new boundary at their next sync.
- **Job items** on the worksite page: frequency, staff count, hours and staff type. The validation panel warns when no employee has that staff type.
- **Supervisors** are assigned to worksites; a site without one is visible only to the Admin (the dashboard warns).

## 4. Planning
- **Base Planner:** the standing pattern (who works where, which weekdays). It fills the next weeks automatically.
- **Operational Planner:** the week as it will happen. Assign by click or drag; leave and reassignments open from a cell. *Coverage* shows each job against its requirement; gaps show as **TO_BE_COVERED**.
- **Leave:** record it on the Leave page and choose a cover; approve it in Approvals. Reassignments the Admin enters are approved at once.
- **Public holidays** (Settings › Public holidays) and **time rules** (Settings › Time rules: planned start, break and end by company, season, site, drivers or person) shape the plan and attendance. A change applies from its start date; approved payroll months never change.

## 5. Attendance
- Attendance is worked out from the phones' location events against the site boundaries. Open a day to see the timeline, the map and the flags explained.
- **Approve** or **Reject** (with a reason) days with overtime or a variation. Approved overtime is paid.
- **Recalculate** a day if its inputs were fixed (a boundary, a plan, a time rule). A phone that uploads late recalculates the day by itself.

## 6. Month end: payroll (Admin only)
1. Make sure last month's approvals are done: pending attendance shows in the draft's issues.
2. **Payroll › Generate**: country and month. A progress bar shows the work; you can leave the page.
3. Read the **issues**: attendance still pending review, workers without a salary, missing standard hours, workers with no scheduled work, joiners and leavers (prorated by calendar days), inactive workers with no last working day.
4. Fix what needs fixing, then **Re-run**. If anything changed after the draft (an approval, a leave, a deactivation), approving is refused with "out of date": re-run first.
5. **Approve.** The month is then locked, the month-end reports are stored (Reports › Generated Reports), and workers see their payslip in the app. An approved month can't be changed.

## 7. Reports
**Reports:** 15 reports (attendance, movement, site visits, utilisation, job costing, payroll, provisions and staff cost, late arrival, pending visits, staffing gaps, document expiry and more), each with filters and **Export to Excel**. Salary and cost reports are Admin only.

## 8. Settings and the system
- **Settings › Company:** company values per country, effective-dated with history.
- **Settings › Leave types:** paid or unpaid per type.
- **Settings › Consent notice:** the location notice workers accept on the phone; publishing a new version makes every phone ask again.
- **Settings › System:** each timed job (day close, reminders, retention, the yearly archive, the backup) with its last success and failure; *Run due jobs now*.
- **Audit Logs:** who changed what.
- **Clear Database** is never offered on a production server. Don't use it on the pilot server: it deletes everything.

## 9. When something goes wrong
- A worker can't sign in: check Users (locked? still on the default for more than 7 days?) and the Device tab (another phone?).
- A day looks wrong: open it in Attendance and read the flags and the timeline. Report it with the Tally ID and date (pilot plan §4).
- The site is down or very slow: tell the server operator. UptimeRobot (set up by the owner) also alerts the owner when `/health` stops answering.
