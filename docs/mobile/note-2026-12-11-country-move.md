# Note for the mobile team: a worker moved to another country (11 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**Does the app need a change? No.** The endpoints, request and response fields, entity types and
error codes are unchanged; `docs/mobile/openapi-mobile.json` is unchanged and the contract stays
at revision 1.5.0. This note only says what a phone sees when it happens (DEC-86).

## What happens on the server

An Admin can now move a worker from one country to another (for example from the UAE to Saudi
Arabia). The move always starts on the **1st of a month**. Days before it keep the old country;
from the 1st the worker follows the new country's time zone, public holidays, time rules and
currency.

## What the phone receives

When the move takes effect (straight away when it is dated today, otherwise early on the 1st,
when the server's daily job applies it), the next incremental sync carries:

- a `PROFILE` change, as for any other profile edit;
- `DAY_PLAN` changes for the whole sync window, resolved for the new country: its public holidays
  (`is_public_holiday`, `holiday_name`, `SKIPPED` days), its time rules (`planned`, `alarm_time`,
  `standard_hours`).

`SETTINGS.timezone` (for example `Asia/Dubai` → `Asia/Riyadh`) arrives with the next **snapshot**
(sign-in or resync), as before: `SETTINGS` is not sent in incremental sync, and this change does
not add it. `alarm_time` and the `planned` times are local wall-clock times, so they don't depend
on it.

A move dated later is not visible to the phone until it applies: until the 1st, day plans for
dates after it still use the old country, and they are all sent again when it applies.

## Events

Nothing changes for events. The server places each event on the worker's day by the country the
worker was in at that moment, so an event from before the move that is uploaded late still lands
on the right day.

## Please check (optional)

On a test account moved by the Admin, after the next sync the app's day plans show the new
country's holidays and times, and the morning alarm rings at the new `alarm_time`.
