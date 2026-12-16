# 06 - Salary, Month-end Payroll and Cost

Pure formulas: `backend/src/fw/rules/payroll/`; runs and history: `modules/payroll`. Month-end UX: `design/D4-month-end-and-reports.md`.

## 1. Where the numbers come from
| Purpose | Source |
|---|---|
| **Actual pay** (what the worker earns) | The worker's own **salary structure** (`employee_salary`, imported from the client's salary structure file), keyed by worker ID, effective-dated |
| **Provisions** (actual) | **Company settings**: visa, air ticket, uniform, accommodation, medical - one value for everyone |
| **Gratuity and leave salary** | Calculated by formula for everyone (exceptions in the client's file are ignored) |
| **HR overhead** | Company setting (5%) |
| **Job budget** (planning only) | **Salary revision file** (cost per grade, with its own provisions, as in the grade review file) |

## 2. Salary structure
`employee_salary`: worker, `effective_from`, `standard_hours`, `basic_salary`, `special_allowance`, `fixed_ot_amount`, `bonus`, `telephone_allowance`, `housing_transport_allowance`. A new row = a salary change; changes apply **from the next payroll month**. The system shows the last change date and the difference (new - previous fixed salary). Grade code is **not** used for pay.
```
salary_portion = basic + special_allowance + fixed_ot + bonus + telephone_allowance + housing_transport_allowance
```

## 3. Monthly formulas (per worker, per month)
```
gratuity        = basic / 365 * 30                             # client confirmed formula (basic / 365 * 30)
leave_salary    = basic / 12                                   # client confirmed formula (basic / 12)
provisions      = visa + air_ticket + uniform + accommodation + medical        # company settings
per_month_provision = provisions + gratuity + leave_salary
hourly_rate_ot1 = basic / 208 * 1.25          # divisor and multipliers from settings
hourly_rate_ot2 = basic / 208 * 1.50
ot1_amount = ot1_hours * hourly_rate_ot1
ot2_amount = ot2_hours * hourly_rate_ot2
shortfall_hours = sum over approved days of deductible(regular(day shortfall)) / 60   # DEC-75, DEC-85, DEC-88
unpaid_leave_hours = min(working leave days * standard_hours, 208)   # DEC-80: no weekly off or
                                                               # public holiday; at most the basic
missed_hours = unpaid_leave_hours + shortfall_hours
missed_hours_deduction = missed_hours * (basic / 208)           # paid leaves incur zero deduction
# paid or unpaid by leave type: the `paid_leave_types` setting (DEC-78; defaults ANNUAL, SICK)
gross_pay  = salary_portion + ot1_amount + ot2_amount
net_pay    = gross_pay - missed_hours_deduction
total_staff_cost       = gross_pay + per_month_provision
hr_oh                  = round(total_staff_cost * 0.05, 2)
final_total_staff_cost = total_staff_cost + hr_oh              # the "real total staff cost" shown in the reports
```
Example: basic 1100 -> OT1 rate (1100/208)*1.25 = 6.61, OT2 7.93.
**Overtime hours** come from attendance (see 05):
- **OT1**: hours worked beyond the worker's standard hours on normal assigned days, and ALL hours worked on an unassigned non-off day.
- **OT2**: ALL hours worked on public holidays and on the worker's own weekly-off day (DEC-01; owner confirmed 19 Nov 2026; Sunday default removed).
Only reviewed/approved overtime is paid (unapproved overtime is held in the Issues drawer). An ABSENT day (planned, nothing recorded; see 05 section 6b-2) adds its missed hours only once its review is APPROVED; absences pending review are listed in the Issues drawer (`PENDING_ABSENCE`) and not deducted. **A short day too** (DEC-85, owner 11 Dec 2026, pending client confirmation with C5): a shortfall beyond the grace puts the day in review, and it is deducted only once that review is approved. Until then the draft lists it as `PENDING_SHORTFALL` and keeps the minutes in the record's snapshot (`shortfall_minutes_pending`; the breakdown shows them as "pending review, not deducted"). A rejected day is not deducted. Approved leave days never add shortfall: they are paid or deducted only through the leave hours (v1.22.0; before, an unpaid leave day was deducted twice). **Paid or unpaid by leave type** (DEC-78, pending client confirmation, C6): the setting `paid_leave_types` lists the paid types (defaults: ANNUAL and SICK paid; EMERGENCY, UNPAID and OTHER unpaid). Admin changes it in Settings › Leave Types, effective-dated and per country if needed; the record's snapshot keeps the list used. The run option *treat leaves as paid* still pays every type. **A driver's scheduled hours** are their planned camp-to-camp days minus the break, resolved as attendance resolves the day's plan (DEC-76; owner, 8 Dec 2026), not the hours of the site jobs they drive to; a day without planned accommodation times keeps its site hours. The record's snapshot says which (`scheduled_hours_basis` DRIVER_PLAN or SITE_HOURS). **Deductible shortfall** (DEC-75, pending client confirmation), per day: 0 when `shortfall_grace_applies` (default true) and the shortfall is within the day's grace; otherwise the shortfall rounded down to whole blocks of `shortfall_rounding_minutes` (default 15; 0 = every minute). E.g. grace 10: 9 min -> 0, 37 min -> 30, an absent 480 -> 480. **Only the shortfall in regular hours** (DEC-88, owner 15 Dec 2026, audit PAY-1): a day is never paid overtime and deducted for the same hours. The plan counts only up to the standard day, since hours beyond it are overtime (OT1 when worked); a public holiday or weekly off worked in part deducts nothing, since every hour on it is OT2. `regular = min(shortfall, max(0, min(plan, standard) - worked))`, or 0 on a holiday or weekly off with hours worked. Worked examples, 8 h standard and a 10 h plan: 9 h worked -> 1 h OT1, 0 deducted; 7 h -> 1 h deducted; absent -> 8 h deducted (one standard day). 3 h worked on a weekly-off cover scheduled for 8 h -> 3 h OT2, 0 deducted. The record's snapshot keeps the measured and deducted minutes, the measured minutes in overtime hours (`shortfall_minutes_in_overtime_hours`) and the two settings used. Rounding: money half-up to 2 dp per line.

Provisions use **company settings**; the grade-review provisions are used only in the **budget**. The reports and UI state which basis each column uses.

## 4. Month-end flow
1. **Manual draft** (owner, 2 Dec 2026, audit H6): Admin creates the **DRAFT payroll run** for the previous calendar month from the Payroll page; creating it generates the month-end reports. Nothing creates it automatically. From the 1st of each month the Admin dashboard shows a reminder per country until that draft exists. `POST /payroll/auto-run-check` (Admin) remains as a manual shortcut that creates the missing drafts for months more than `payroll_auto_run_delay_days` past their end.
2. **Review**: Admin inspects the draft (payroll is Admin only, DEC-47). The issues list: overtime still pending review (`UNAPPROVED_OVERTIME`), absences pending review (`PENDING_ABSENCE`), workers without a salary structure or standard hours, job cost allocation fallbacks (`COST_BY_SCHEDULE`: no approved attended hours, costed by the plan; `COST_NOT_ALLOCATED`: no hours anywhere; `COST_BY_POOL`: a non-worker with no worksites, costed by the overhead pool, DEC-77), and workers with no scheduled work in the month (`NO_SCHEDULED_WORK`, owner 7 Dec 2026).
   - **Missing salary structure** (owner, 7 Dec 2026): the record has no real cost, so all its costs are zero (no provisions-only cost), it gets no job cost allocation, and it stays out of the run's totals (`missing_salary_structure_count`) until a salary exists and the draft is recalculated.
   - **No scheduled work** (client feedback, 10 Dec 2026; the rule is unchanged): a worker is paid the monthly salary less the planned hours missed (DEC-30, DEC-75) and approved unpaid leave, plus approved overtime. With no plan nothing can be missed, so the gross is the monthly salary. The screen says so: a line under Gross Pay ("No scheduled work: monthly salary"), the same explanation in the record's breakdown, and the `NO_SCHEDULED_WORK` issue lists the workers and states the rule.
   - **Not tracked** (owner, 7 Dec 2026; DEC-49 unchanged): a non-worker with no scheduled work and no attendance in the month. No shortfall is counted; approved unpaid leave is still deducted. The screen shows "Not tracked" instead of the worked hours.
   - **One calendar month per country** (owner, 9 Dec 2026, DEC-79): a run covers the 1st to the month's last day of one country; the Generate dialog asks only for the month. The server refuses any other period (422 `PAYROLL_PERIOD_NOT_MONTH`), a month that is approved (409 `PAYROLL_ALREADY_APPROVED`) and a period that shares days with another run of the country (409 `PAYROLL_PERIOD_OVERLAP`; a cancelled run doesn't count). So no day is ever paid twice. **A worker moved to another country** (DEC-86) is in the run of the country they were in that month: a move starts on the 1st, so the old country's run pays every month before it and the new country's run every month from it. Their attendance, leave and scheduled work are taken by the country of each day, approving a month locks only that country's days, and the salary entered with the move (in the new currency) applies from the same 1st. **A country entered by mistake** (DEC-87) is corrected instead, only while the worker has no attendance, phone events or approved payroll: every month then reads the corrected country, and the draft runs it changes are listed to be re-run (the old country's draft drops the worker, the new country's takes them).
3. **Re-run**: Admin can re-run the draft any number of times before approval; each re-run picks up everything uploaded so far and replaces the draft (`run_no` goes up). Generating a month that already has a draft is a re-run.
   - **Cancel** (DEC-79): Admin can cancel a draft instead (Payroll › Cancel Draft, optional reason, audited). It is kept with status CANCELLED for history, left out of reports and the dashboard reminder, and the month can be generated again. An approved run can't be cancelled.
4. **Approve** (Admin, in the dashboard): refused for a cancelled run, a run that isn't one calendar month (a draft saved before DEC-79: cancel it and generate the month) or one overlapping an approved run (DEC-79). **Refused for an out-of-date draft** (owner, 15 Dec 2026, audit PAY-3): if any of the month's attendance changed after the draft was run (a new calculation, a review decision such as overtime or an absence approved, manual times, any edit of the day), or leave overlapping the month was approved or changed, or a salary row effective by the month's end was added or edited (or removed by an import rollback), or a country move taking effect in the month or a country correction (DEC-86, DEC-87) involves the run's country, approval returns 409 `PAYROLL_DRAFT_STALE`. The message says how many days changed, with examples (Tally ID and date), and the Payroll page offers *Re-run draft*; re-run, check, then approve. Otherwise it freezes the run, records approver and time, writes immutable per-worker snapshots, locks the month's attendance versions, and stores the final reports.
5. **After approval**: events that arrive later are stored and visible but **ignored for that month's payroll** (workers are told to connect to the internet). No automatic adjustment.
6. **Abnormal cases** (mid-month joiners/leavers, special payments) are handled **outside the system**; the draft cannot be edited by hand.
Workers see their own payroll (salary components, OT hours and amounts, gross/net) for approved months - never provisions, overhead or cost.

## 5. Snapshots
Each approved `payroll_record` stores everything used: salary version, standard hours, settings values (OT divisor and multipliers, provisions, gratuity/leave formulas, HR OH rate), daily attendance calculation IDs with OT minutes, computed amounts, rounding rule, run number, approver. Changing settings or salaries later never alters an approved record.

## 6. Job budget and costing
**Budget** (per contract, for display): from the **salary revision file** and the job items:
```
monthly_cost(grade)      = revision line: salary portion + the line's six provisions
                           + gratuity (basic / 365 * 30) + leave salary (basic / 12)
planned_hourly_cost(grade) = monthly_cost * (1 + HR OH) / standard_ot_divisor_hours (208)     # DEC-59
item_cost(period)        = man-hours of the item in the period * planned_hourly_cost(item.planned_grade)
contract_budget          = sum over contract years, pro-rated by day   # manual override on the worksite wins
```
Revision lookup: for the worksite's country, the latest ACTIVE revision effective at the report date that contains the grade (a revision may list only changed grades); the year suffix of grade codes is ignored. Budget-only staff types are included in the budget. The report states that budget provisions come from the revision file while actual provisions come from company settings.
**Actual**: each worker's monthly `final_total_staff_cost` is allocated to worksites in proportion to their **approved attended minutes** at each (owner, 25 Nov 2026): site visits on approved days (review APPROVED, or not rejected with no review reasons), including days calculated from manual times. A worker with no approved attended minutes in the month is allocated by scheduled hours instead (`cost_allocation_basis` SCHEDULED, listed as `COST_BY_SCHEDULE` in the run issues); with neither, the cost isn't allocated (`COST_NOT_ALLOCATED`). The parts add up to the final cost exactly. **Supervision cost** (DEC-77, owner 7 Dec 2026): a supervisor, superintendent or engineer (any non-worker) with no attended or scheduled minutes of their own is costed by responsibility instead. A supervisor's cost goes to their assigned worksites, weighted by their crew's approved attended minutes there (an equal split when the crew attended none of them); a superintendent's or engineer's cost goes to the worksites of the supervisors who report to them, weighted the same way (`cost_allocation_basis` SUPERVISION). Someone with no worksites either way goes to the **overhead pool**: every worksite in the run, by its share of the run's worker (direct) cost (SUPERVISION_POOL, listed as `COST_BY_POOL` in the run issues). These allocations are marked `kind` SUPERVISION with the person's staff type. **In budget vs actual** a budget-only line (Supervisor, Superintendent, Engineer, ...) still counts actual = planned, unless payroll allocated supervision cost of the same staff type (ignoring case and spaces) to that worksite in that month: then that real cost replaces the line's actual, split over matching lines by planned cost, so it counts once. Supervision cost with no matching line is shown as *Supervision, unbudgeted* and is still in the worksite's actual. Budget-only lines with no real cost (for example Admin, or a PM not on payroll) keep actual = planned. Planned vs actual per item uses the same attended minutes. Approved runs are never recalculated; a draft changes when it is recalculated. Compare cumulative actual since contract start with the budget pro-rated by elapsed days; variance = actual - budget.

## 7. Report columns required by the client (payroll cost report)
Salary portion, gratuity, leave salary, each provision, per-month provision, total staff cost, HR OH 5%, **final total staff cost**; worker rows with last salary change date and difference.
