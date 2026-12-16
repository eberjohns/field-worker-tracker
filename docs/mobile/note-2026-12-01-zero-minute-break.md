# Note for the mobile team: a time rule's 0-minute break (1 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**No contract change.** The `DAY_PLAN` payload and its fields are the same (contract 1.3.0).

## What changed on the server
`planned.break_minutes` in a working `DAY_PLAN` can now be `0` when a time rule sets the break to 0, for example a Ramadan rule with a shorter day and no break. Before, a rule's 0 was treated as "not set" and the phone got the company default break (usually 30).

The other four planned times are unchanged for the phone. They already fell back to the company defaults one by one.

## What the app should do
Nothing new, provided the app already handles a 0 break: show "no break" instead of a 0-minute break window, and don't schedule a break reminder.

## Why
Owner, 1 Dec 2026: a narrower time rule (season, crew, driver, employee) overrides only the times it sets, and inherits the rest from the company default rule. A rule that sets the break to 0 has set it.
