# Note for the mobile team: time-rule changes and standing work on holidays (30 Nov 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**No contract change.** The payloads, endpoints and contract version (1.3.0) stay the same. Two kinds of change now reach the phone through the incremental sync (`GET /mobile/sync/changes`), as `DAY_PLAN` upserts the app already handles:

1. **Time-rule changes.** When an Admin or Engineer creates, edits or deactivates a time rule (or one is imported), each affected worker gets a `DAY_PLAN` upsert for every **working** day the rule covers inside the sync window (today to today + 30). The payload is exactly what the snapshot would send for that date: new planned times, break, `standard_hours` and `alarm_time`. When a rule's dates move, both the days it left and the days it now covers are re-sent. Days without work (`FREE`, `OFF`, `LEAVE`, `SKIPPED`) are not re-sent, because time rules don't change them.
   - The app should replace the stored day plan and re-arm that day's alarm from `alarm_time`, as for any other `DAY_PLAN` upsert.
   - A company-wide rule can produce many rows for one worker at once (up to 31). These are normal change rows; `priority = 1` marks today and tomorrow.

2. **Standing assignments on public holidays.** Standing assignments now schedule public holidays like Base Planner templates do (worked as OT2). A worker with standing work on a holiday therefore gets the contract-1.3.0 day plan: `WORKING` with times and alarm, `is_public_holiday: true` and `holiday_name`. Before this, such days arrived as `SKIPPED` / `PUBLIC_HOLIDAY`.

Nothing for the app to change if it already applies `DAY_PLAN` upserts by `entity_id` (the ISO date) and reschedules the alarm.
