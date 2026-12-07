# Client demo run sheet (75 minutes)

A 75-minute demo on the mock demo data (`tools/demo_data/`): seven acts, from master data to month-end control. Everyone shown is a mock person; no client data appears on screen.

## The day before (about 30 minutes)

1. **Database.** A local scratch database (for example `fw_demo`, runbook 07 §1), or the demo server. Never the owner's `fw_db`.
2. **Reset and import:**
   - `uv run --directory backend python ../tools/reset_database.py`;
   - sign in as `ADMIN001`, import `tools/demo_data/FieldWorkerTracker_Demo_Import.xlsx`, preview (0 errors), commit.
3. **Activity:** `uv run --directory backend python ../tools/seed_demo_activity.py` (1 Oct to yesterday, about 4 minutes). Keep the summary it prints: it gives the date of each planted scenario (P1–P12).
4. **Passwords.** Before the import, set the company default password in Settings › Passwords. Then sign in once as each person you'll show (2901, 2801, 2701) with their Tally ID and that default, and choose a demo password. The default expires after 7 days for anyone who hasn't changed it.
5. **Phone.** Devices → reset 2001's `DEMO-2001` binding; in the proxy, sign in as 2001 and Full Sync. Keep `route_2001_ravi_MWF_ministries.json` (or the Tue/Thu/Sat route, to match the demo weekday) ready.
6. **Maps.** Open a worksite boundary once to check the Google key works (runbook 08), and that Settings → System shows the usage counter.
7. **Browser.** One window per role, already signed in: Admin, Engineer 2901, Supervisor 2701; plus the proxy at :8085. Zoom 110 %.
8. **Backup.** A screen recording of acts 4 and 5 from this rehearsal, in case the network fails.

## Run sheet

| Act | Time | Who is signed in | Show | Say |
|---|---|---|---|---|
| 1. Master data | 0–10 | Admin | Imports: template, the demo file's preview (0 errors, UNCHANGED rows), import history. Employees: 2001 with crew, documents, salary. Worksites: the Add Worksite wizard (cancel at review). Settings → Managed Lists | "One template, checked row by row before anything is saved; nothing is ever deleted by an import." |
| 2. Rules and settings | 10–20 | Admin | Time Rules and the Resolver Check Tool for 2001. Company Settings (effective-dated values). Public Holidays. A job item's live man-hours and cost; Planned vs actual on a worksite | "Every rule has a date it starts; changing it never rewrites the past." |
| 3. Planning | 20–32 | Superintendent 2801, then Supervisor 2701 | Base Planner for crew 2701. Operational Planner this week: add a shift, see a warning, Export Assignments. Leave: 2701 requests leave for a worker; 2801 approves it with a cover; staffing gaps | "Templates fill the roster four weeks ahead; the operational planner handles the exceptions. Supervisors request, superintendents and engineers decide." |
| 4. A day in the field | 32–45 | Proxy as 2001; Admin on Live Map | Proxy: today's plan, roster, play the route at 300x, Location OFF/ON, Transmit. Live Map: the pin moving, the trail, the tracking alert | "The phone works offline and uploads in batches; the server decides inside or outside from the site boundary." |
| 5. Attendance review | 45–57 | Engineer 2901 | Attendance on the P1 date (late), P7 (ABSENT), P5 (OT2 on a weekly off), P11 (driver camp to camp). Manual times with a reason on the ABSENT day. Pending visits (P6): explain, reschedule | "Only exceptions need a person: late, absent, overtime. Every correction is a new version with a reason." |
| 6. Month-end payroll | 57–66 | Admin | Payroll: the October draft, one worker's breakdown (OT1, OT2, unpaid leave for 2017, absence deduction), the issues list, budget vs actual | "The draft is built from approved attendance; approval locks the month." **Don't approve it** |
| 7. Reports and control | 66–75 | Admin, then 2701 | Reports: Daily Attendance, Late/Early Departure, Employee Utilization, Job Costing, Excel export. Generated Reports. As 2701: only operational reports and only their sites. Audit log | "Salary and cost reports are Admin only. Every action is in the audit log." |

Leave 5 minutes of questions inside act 7, or cut act 2 to 6 minutes.

## What to avoid on stage

- **Don't approve the October payroll**: it locks October and the month-end package can't be shown again as a draft.
- **Don't run Clear Database, Archive, retention cleanup or anonymisation.**
- **Don't import a client file** or show `docs/reference/client-files/`; use only the demo workbook.
- **Don't sign the proxy in as a worker still bound to `DEMO-`**: it shows `DEVICE_MISMATCH` (do the reset the day before).
- **Don't play a date older than 7 days or in the future** in the proxy: the server refuses it (by design, but it looks like a failure).
- **Don't type a wrong password five times**: the account locks for 15 minutes (unlock from Users if it happens).
- **Don't promise** transport, push or email notifications, the weekly scorecard, or mapping the client's own Excel columns: they're out of scope (DEC-44, DEC-62 to DEC-65).
- **Don't search places repeatedly** on the boundary map: each search counts against the geocoding quota.
