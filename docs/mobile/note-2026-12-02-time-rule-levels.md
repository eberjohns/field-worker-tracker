# Note for the mobile team: time rule levels (2 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**No contract change.** The `DAY_PLAN` payload and its fields are the same (contract 1.3.0). Only the values the server puts in `planned` can differ from before.

## What changed on the server
The planned times and break in a working `DAY_PLAN` now come from the time-rule levels (DEC-71): Employee > Drivers > Worksites > Company season > Company default. Attendance uses the same resolver, so the phone and the attendance record still agree.

- **Worksites rules** (new) set times for chosen worksites. A day's start times (`accommodation_start`, `first_site_start`) follow the rules of the day's **first** scheduled site, the end times (`last_site_end`, `accommodation_end`) the **last** scheduled site, and the break is the longest among the day's sites. "First" and "last" are the order of the day's schedule items (`sequence`).
- **Break:** the crew break from the worker's salary structure is still the break, unless a season or Worksites rule in effect that day has a longer one. A rule for the person or for drivers wins over both.
- **Crew (team) rules and outdoor-only/indoor-only rules no longer exist.** The server migrated them to Employee and Worksites rules with the same times, so workers keep their times.
- When a rule is created, edited, ended or removed, the affected workers' working day plans are re-sent on the next incremental sync (as before). For a Worksites rule those are the workers scheduled at its sites on its dates.

## What the app should do
Nothing new. Use `planned` as sent, as today. A worker's times can now differ between two days with the same crew when their sites differ.

## Why
Owner, 2 Dec 2026: rules by worksite (for example a summer midday break on outdoor sites only), one resolver for attendance, the phone and the planner, and the crew break giving way to a longer seasonal break.
