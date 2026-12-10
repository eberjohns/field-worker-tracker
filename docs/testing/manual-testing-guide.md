# Manual testing guide

A checklist for every feature as built on 25 Nov 2026 (v1.31), area by area: the steps and the result to expect. It uses the **mock demo people** from `tools/demo_data/` (invented names and Tally IDs), never client data. The phone side is tested with the mobile proxy (`tools/mobile-proxy/README.md`).

Mark each check Pass / Fail / Blocked and write the Tally ID, the date and what you saw for every failure.

## 0. Setup (once, about 10 minutes)

1. `docker compose up -d db` from the repo root, then start the backend and web (root `README.md`). Use a local scratch database (for example `fw_demo`), never one holding real people.
2. Load the demo, as in `docs/runbooks/07-demo-data.md`:
   - reset: `uv run --directory backend python ../tools/reset_database.py` (only `ADMIN001` / `ChangeMe123!` remains);
   - sign in as `ADMIN001`, import `tools/demo_data/FieldWorkerTracker_Demo_Import.xlsx`, check the preview has 0 errors, commit;
   - generate the activity: `uv run --directory backend python ../tools/seed_demo_activity.py` (about 4 minutes).
3. Serve the mobile proxy: `python -m http.server 8085 --directory tools/mobile-proxy`.

**Demo people used below** (all mock; everyone starts on the company default password set in Settings › Passwords, and must change it at first sign-in):

| Role | Tally ID | Notes |
|---|---|---|
| Admin | `ADMIN001` | standalone account, not an employee (ADR-023) |
| Engineer | 2901, 2902 | 2901 approves the generator's reviews |
| Superintendent | 2801, 2802 | |
| Supervisor | 2701, 2702, 2703, 2704 | 2701: ministries and Mirdif villas; 2702: La Mer and ENOC HO |
| Worker | 2001–2023 | 2001 is in crew 2701; 2010 has Tuesday off |
| Driver (worker) | 2024 | measured camp to camp |

Planted scenarios P1–P12 (late arrival, early leave, OT1, OT2 through a reassignment, pending visits, absence, tracking gap, late upload, leave, the driver, a cross-crew site) are listed in runbook 07 §4. Use them to check results without playing a whole day.

## 1. Sign-in, passwords and lockout (DEC-53, DEC-66)

| # | Steps | Expected |
|---|---|---|
| 1.1 | Sign in as 2701 with the company default password | Forced to the change-password screen; the default again is refused; after changing it, the Overview opens |
| 1.2 | As Admin, Users page | Every account with its username (Tally ID) **and the employee's name**; `ADMIN001` has no employee |
| 1.3 | Sign in as 2702 with a wrong password 5 times | The 5th attempt (and the next ones for 15 minutes) says the account is locked (`ACCOUNT_LOCKED`) |
| 1.4 | As Admin, Users → Unlock on 2702 | 2702 signs in at once with the right password; the audit log shows the failures, the lock and the unlock |
| 1.5 | As Admin, Employees → 2703 → Reset password | A confirm, then a message that 2703 is back on the company default. 2703 signs in with the default and must change it. After `default_password_max_days` (7) without a change, the account locks until another reset |
| 1.5a | As Admin, Settings › Passwords → change the default; then sign in as an account still on the default | The old default is refused, the new one works; someone who chose their own password is unaffected. Imports after a commit says how many accounts use the default |
| 1.6 | Local only: submit the login form with both fields blank | Signs in as `ADMIN001` (dev shortcut, `backend/README.md`); in any other environment it's rejected |

## 2. Roles, scope and Admin-only actions (DEC-57, DEC-61, DEC-47)

| # | Steps | Expected |
|---|---|---|
| 2.1 | Sign in as 2701 (Supervisor), open Worksites | Only the worksites assigned to 2701 (Worksite_Supervisors) |
| 2.2 | As 2701, open Attendance for a day of P12 (2008 at 22A15201) | 2701 does not see 2008 at 22A15201; 2703 (that site's supervisor) does: a site-day is visible to the supervisors of that site |
| 2.3 | As 2901 (Engineer) | Sees the worksites of every supervisor linked to them, and those crews |
| 2.4 | As 2901, look for Add Worksite, Import, Add Employee, Deactivate | None of them is offered (Admin only, DEC-61). Calling the API directly returns 403 |
| 2.5 | As 2901, Reports | No Payroll, Provisions & Staff Cost or Job Costing (Admin only, DEC-47); the salary columns are hidden on employees and job items |
| 2.6 | As 2701, Base Planner and Operational Planner | Read only: no add, move or remove; can request leave and reassignments |
| 2.7 | As 2801 (Superintendent), Operational Planner | Can add and move shifts in scope; can approve leave and reassignments in the Approvals inbox |
| 2.8 | As 2701, Leave → request a reassignment destination list | All active worksites are offered, not only 2701's (DEC-57 exception) |

## 3. Master data, import and managed lists

| # | Steps | Expected |
|---|---|---|
| 3.1 | As Admin, Imports → Download template | The 15 sheets plus README, Lists, SGD_Aliases and Field_Dictionary; header row 4, grey EXAMPLE rows; the Lists sheet holds the current staff types and grade codes |
| 3.2 | Upload the demo import again | Preview shows every row as UNCHANGED; commit changes nothing |
| 3.3 | Change one employee's phone in a copy of the file, upload | One UPDATED row; a blank cell keeps the old value, `_` clears it |
| 3.4 | Put an unknown staff type on an employee row | Error on that row, pointing at Settings → Managed Lists; no partial commit |
| 3.5 | Settings → Managed Lists: add a staff type | It appears in the employee and job item dropdowns; deactivating it hides it from new choices, existing rows keep it |
| 3.6 | Grade code dropdown on an employee | Only grade codes from active salary revisions |
| 3.7 | Commit an import, then Roll back on the import history | The batch's changes are reversed and the batch shows as rolled back; a batch that isn't committed can't be rolled back |
| 3.8 | Employees → 2001 | Profile, crew (supervisor 2701 and the inherited superintendent and engineer), documents, salary history (Admin only) |

## 4. Worksites, the wizard, boundaries and Google Maps (ADR-033)

| # | Steps | Expected |
|---|---|---|
| 4.1 | As Admin, Worksites → Add Worksite | A 3-step wizard: worksite, job items, review. Saving creates the worksite, its items and supervisors in one go; an error anywhere saves nothing |
| 4.2 | In the wizard, choose a country | The hint explains the country sets public holidays, payroll rules and salary revisions (03 §8.1) |
| 4.3 | Open worksite 12A15001 → Boundary | Google map with the polygon; draw or edit, save; the area is shown |
| 4.4 | Search for a place on the boundary map | Google geocoding finds it (needs Geocoding enabled on the key, runbook 08) |
| 4.5 | Boundaries (queue) | Sites and camps with no boundary; export CSV/JSON; Admin-only file import |
| 4.6 | As Admin, Settings → System → Map usage | Map loads and geocodes this month against the soft limits (`map_loads_soft_limit_month` 7200, `geocodes_soft_limit_month` 2400); the counter goes up when a map page opens |
| 4.7 | Copy a boundary as GeoJSON/WKT and paste it in the proxy (Paste Polygon) | Same shape on the proxy map |

## 5. Job items, budgets and planned vs actual (DEC-59, ADR-029)

| # | Steps | Expected |
|---|---|---|
| 5.1 | Worksite → Job items → edit an item's frequency, staff count or hours | Man-hours update live; Admin also sees the cost from the salary revision |
| 5.2 | Same as 2901 | Man-hours only, no amounts |
| 5.3 | An item with a grade missing from the revision | `MISSING_GRADE_RATE` warning, the save still works |
| 5.4 | As Admin, Worksite → Planned vs actual | Per item and month: planned hours and cost, actual hours and cost; budget-only lines show actual = planned |
| 5.5 | Worksite → Schedule tab | Occurrences month by month; the summary counts the whole schedule |

## 6. Time rules and settings (DEC-03, DEC-41)

| # | Steps | Expected |
|---|---|---|
| 6.1 | Settings → Time Rules | "Standard Company Day" 07:00–15:30, 30 min break |
| 6.2 | Settings → Resolver Check Tool, worker 2001, a date | Shows which rule wins and why (company → season → team → employee) |
| 6.3 | Add a seasonal rule with a 60 min break for a week | The resolver shows it for that week only; the phone's day plan changes after sync |
| 6.4 | Settings → Company Settings, change `pending_visit_reminder_hours` with a future date | A new effective-dated row; today's value unchanged |
| 6.5 | Settings → Public Holidays | AE and SA holidays from the import; add one |

## 7. Planning: Base Planner, materialised templates, Operational Planner

| # | Steps | Expected |
|---|---|---|
| 7.1 | Base Planner, crew 2701 | Each worker's weekly template, from `demo_assignments.json` |
| 7.2 | Change 2001's Wednesday template and save | Future `TEMPLATE` rows from tomorrow to 4 weeks ahead (`roster_materialise_weeks`) change; Operational Planner edits and covers don't |
| 7.3 | Operational Planner, this week | Today's column also shows template slots not yet materialised (merged as on the phone) |
| 7.4 | Add 2002 to a cell on 2002's weekly off | Warning (OT2); allowed with acknowledgement |
| 7.5 | Add a PERMANENT item to a worker who already has a job that day | Error: a PERMANENT job fills the day |
| 7.6 | Export Assignments for a week, then Import Assignments with that file | Check: all rows "already assigned", nothing to add. Add a new row (job number, sub item code, date, Tally ID) and check again: 1 to add; Import adds it and never changes or removes existing rows |
| 7.7 | Staffing gaps | Items short of staff; a worker on leave shows as "Extra Staff" to be covered until a cover exists |

## 8. Leave, reassignments and approvals (DEC-10)

| # | Steps | Expected |
|---|---|---|
| 8.1 | As 2701, request leave for 2001 next week | PENDING; it appears in 2901's and 2801's Approvals inbox, not in 2702's |
| 8.2 | As 2901, approve it and pick a cover | The cover dropdown hides people on leave, off that day or already full; the off-day warning only shows when the cover's weekly off falls in the dates |
| 8.3 | As 2701, request a temporary reassignment of 2002 to another site | Approved by 2901 or 2801; both workers' phones get the change at next sync |
| 8.4 | Leave → Admin import of a leave file | Validated like the master import (worker, type, dates, no overlap) |
| 8.5 | Approvals → each tab | Paged 50 at a time; the badge in the sidebar matches the counts |

## 9. A day in the field (mobile proxy)

| # | Steps | Expected |
|---|---|---|
| 9.1 | As Admin, Devices → reset 2001's `DEMO-2001` binding; in the proxy sign in as 2001 | Login works; a second device without a reset gives `DEVICE_MISMATCH` and an Admin dashboard alert |
| 9.2 | Full Sync | Today's plan, 30-day roster, profile, settings and boundaries |
| 9.3 | Load `route_2001_ravi_MWF_ministries.json`, today, play at 300x, Transmit Batch | Events accepted (0 refused) |
| 9.4 | Location OFF, wait, Location ON | `TRACKING_INTERRUPTED` alert on the dashboard, then cleared |
| 9.5 | Send an event dated 8 days ago | Refused `TIMESTAMP_TOO_OLD`; an event 10 minutes in the future is refused `TIMESTAMP_IN_FUTURE` |

## 10. Live map and dashboard

| # | Steps | Expected |
|---|---|---|
| 10.1 | Live Map while the proxy plays | 2001's pin moves within a few seconds (live stream); green while active, amber after `live_active_window_minutes` without contact, red when location is off |
| 10.2 | Click the pin | Position age vs contact age; today's trail |
| 10.3 | Overview | Cards for decisions pending, document expiry, cover needed, leave approvals and the boundary queue; numbers match the pages they link to |
| 10.4 | Documents | Expiring documents within `document_expiry_lead_days`; in-app only (no email, DEC-62) |

## 11. Attendance review, ABSENT and manual times

| # | Steps | Expected |
|---|---|---|
| 11.1 | Attendance, the P1 date, 2001 | Late at the first site beyond the grace: PENDING_REVIEW, shortfall shown |
| 11.2 | P7 (2011, no events, no leave) | ABSENT, pending review, missed hours = planned hours |
| 11.3 | A worker on leave or on their weekly off with no events | Not ABSENT |
| 11.4 | As 2901, open 2011's ABSENT day → Manual times, enter times and a reason | A new calculation version flagged "Manual times", still in review; earlier versions kept; audited |
| 11.5 | As 2701 | Can comment; can't approve or enter manual times |
| 11.6 | P4 (2013 stays late) and P5 (2010 on his Tuesday off) | OT1 for P4; OT2 for P5 |
| 11.7 | P11 (driver 2024) | Hours from leaving camp to returning, minus the break; no overtime (12-hour standard day) |
| 11.8 | P9 (2020, late upload) | A second calculation version; the day's pending visits closed as `VISIT_CONFIRMED_LATE` |
| 11.9 | Approve a reviewed day as 2901 | Locked for payroll; a payroll-approved month can't be recalculated |

## 12. Pending visits

| # | Steps | Expected |
|---|---|---|
| 12.1 | Pending Visits, P6 (2019 skipped 22A14107) | One OPEN visit on D-1, one escalated on D-9 (`pending_visit_escalation_days`) |
| 12.2 | As 2701, Explain | EXPLAINED with the comment |
| 12.3 | As 2901, Reschedule to another worker / Close with a reason | RESCHEDULED (a new shift) / CLOSED |

## 13. Month-end payroll (Admin only)

| # | Steps | Expected |
|---|---|---|
| 13.1 | Payroll → October 2026 draft (from the generator) | Every worker: standard hours, basic, allowances, OT1/OT2 hours and amounts, deductions (unpaid leave for 2017, approved ABSENT hours at basic/208), gross = net |
| 13.2 | Re-run the draft | Same totals; the issues list explains anything missing (no salary row, no weekly off) |
| 13.3 | Budget vs actual | Per worksite, from the job item budgets and the payroll cost allocation |
| 13.4 | Approve (only on a throwaway database) | October locked: attendance in October can't change; the month-end report package is generated |
| 13.5 | As 2001 in the proxy, Payroll | Own approved payslip only |

## 14. Reports and control

| # | Steps | Expected |
|---|---|---|
| 14.1 | Reports, as Admin | 15 reports (12-reports §2); each runs for October with filters (group, zone, worksite, supervisor, employee, SGD) and exports to Excel |
| 14.2 | Same as 2701 | Operational reports only, limited to the site-day rule |
| 14.3 | Generated Reports | Month-end files with name, period, country and version; nothing overwritten |
| 14.4 | Transportation Time report, P11 | The driver's days highlighted (camp to camp) |
| 14.5 | Audit log (Admin) | Sign-ins, lockouts, imports, approvals, manual times, password resets |
| 14.6 | Settings → Archive & Retention (Admin) | Archive, retention cleanup and anonymisation each ask for confirmation first; live events are never purged automatically (DEC-38) |
| 14.7 | Settings → Clear Database (Admin, local) | Asks for confirmation; leaves only `ADMIN001` and the defaults (as `tools/reset_database.py`). With `APP_ENV=production` the tab isn't shown and the API answers 403 `RESET_DISABLED` (DEC-81) |
