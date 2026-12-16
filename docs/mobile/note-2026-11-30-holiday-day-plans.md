# Note for the mobile team: public holidays in incremental sync (30 Nov 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

> **Superseded in part by revision 1.3.0** ([`note-2026-11-30-contract-1.3.0.md`](note-2026-11-30-contract-1.3.0.md)): a worker with scheduled work on a holiday now gets `WORKING` with `is_public_holiday: true`, and a rename re-sends the day plan. The rest of this note still applies.

**No contract change.** The contract stays at revision 1.2.0. No endpoint, field, value or `openapi-mobile.json` change. The app needs no code change if it already applies `DAY_PLAN` changes from `/sync/changes` as the contract says.

## What changes on the server

When an Admin adds, moves or removes a public holiday (on the web or through the import), the server writes a `DAY_PLAN` change (`op: "UPSERT"`, `entity_id` = the date) for every active worker of that country, for each date whose holiday status changed. The phone gets it on its **next incremental sync** (`GET /mobile/sync/changes`). There is no push.

- Only dates inside the sync window (today to today + 30) are sent. Later dates arrive with the snapshot, as before.
- The payload is exactly what a full snapshot would send for that date. The order of precedence is: approved leave (`LEAVE`), then the public holiday (`SKIPPED`, `marker: "PUBLIC_HOLIDAY"`), then scheduled work (`WORKING`, with `planned` and `alarm_time`), then the weekly off day (`OFF`, `WEEKLY_OFF`), otherwise `FREE`.

## Examples (worker scheduled on 21 and 22 Mar, weekly off Friday)

| Admin action | `DAY_PLAN` changes the phone receives |
|---|---|
| Adds a holiday on 21 Mar | `2026-03-21`: `status: "SKIPPED"`, `marker: "PUBLIC_HOLIDAY"`, `planned: null`, `alarm_time: null` |
| Moves it to 22 Mar (moon sighting) | `2026-03-21`: `status: "WORKING"` with `planned` and `alarm_time` again; `2026-03-22`: `SKIPPED` / `PUBLIC_HOLIDAY` |
| Removes it | `2026-03-22`: `status: "WORKING"` with `planned` and `alarm_time` |
| Renames it, or changes only the moon-sighting flag | nothing (the day plan doesn't change) |

A worker on approved leave on the date keeps `LEAVE`. A worker with no work that day gets `FREE` back, or `OFF` on their weekly off day. **Removing a holiday never marks anyone off.**

## Also corrected

`DAY_PLAN` changes written when a worker's schedule changes now use the same rule. Before, they always sent `WORKING` with fixed times, even on a holiday, a leave day or under a seasonal time rule. Now they send what the snapshot sends.

## What the app should check

- Apply `DAY_PLAN` upserts by `entity_id` (the date), replacing the stored day. A `WORKING` day that comes back after a removed holiday should re-arm the morning alarm from `alarm_time`.
- A `SKIPPED` day can still have `SCHEDULE_ITEM`s. Holidays are scheduled as normal and paid as OT2. Nothing about this changes here.
