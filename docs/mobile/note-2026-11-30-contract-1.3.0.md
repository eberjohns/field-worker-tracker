# Note for the mobile team: contract revision 1.3.0 (30 Nov 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**What changes:** two new optional fields on `DAY_PLAN`, and new values on scheduled holidays. A worker with scheduled work on a public holiday now gets a normal working day. No endpoint changes. Contract version header stays `1`.

## 1. New fields on `DAY_PLAN` (additive)

| Field | Type | Meaning |
|---|---|---|
| `is_public_holiday` | boolean, default `false` | The date is a public holiday in the worker's country. Set on any status. |
| `holiday_name` | string or `null` | The holiday's name (for example "Eid Al Fitr"), when `is_public_holiday` is true. |

An app built for 1.2.0 that ignores unknown fields keeps working.

## 2. Scheduled work on a public holiday: `WORKING`

Holidays are worked as normal when a worker is scheduled, and the hours are paid as OT2. Until now the phone received `SKIPPED` for every holiday. So there was no alarm, and the app may not have started tracking.

| Worker on a public holiday | Before (1.2.0) | Now (1.3.0) |
|---|---|---|
| Has scheduled work | `SKIPPED`, marker `PUBLIC_HOLIDAY`, no `planned`, no alarm | `WORKING` with `planned` and `alarm_time`, `marker: null`, `is_public_holiday: true`, `holiday_name` |
| No scheduled work | `SKIPPED`, marker `PUBLIC_HOLIDAY` | the same, plus `is_public_holiday: true` and `holiday_name` |
| On approved leave | `LEAVE` | `LEAVE`, plus `is_public_holiday: true` and `holiday_name` |

Example:
```json
{
  "work_date": "2026-03-20",
  "status": "WORKING",
  "marker": null,
  "planned": {
    "accommodation_start": "05:00",
    "first_site_start": "06:00",
    "break_minutes": 30,
    "last_site_end": "15:30",
    "accommodation_end": "17:00"
  },
  "standard_hours": 8,
  "alarm_time": "04:30",
  "is_public_holiday": true,
  "holiday_name": "Eid Al Fitr"
}
```

**What the app should do:**
- Treat a `WORKING` day the same whether or not it is a holiday: ring the alarm and track the shift.
- Optionally show the holiday name, for example "Eid Al Fitr, working day".

## 3. Planned times now follow the worker's own time rules

`planned`, `standard_hours` and `alarm_time` on working days now resolve the same way attendance resolves them:
- the time rule for the worker, their team, drivers or the company (season, outdoor or indoor);
- the company defaults for anything a rule leaves open;
- the break: the crew break first, then the time rule's break, then the company default.

`standard_hours` includes the rule's change, for example −2 h in Ramadan.

Before, the phone got the first rule that covered the date, whoever it was for. Seasonal and team values, such as a summer midday break or a crew break, can now differ from what was sent before. The field shapes are unchanged.

This applies to the snapshot and to every `DAY_PLAN` change.

## 4. Holiday renames now reach the phone

The holiday name is in the payload, so renaming a holiday re-sends the `DAY_PLAN` of its dates. Changing only the moon-sighting flag still sends nothing.

See [`note-2026-11-30-holiday-day-plans.md`](note-2026-11-30-holiday-day-plans.md) for how holiday add, move and remove reach the phone. That note's "SKIPPED for a scheduled worker" rows are superseded by section 2 above.
