# Note for the mobile team: payslips of a joining or leaving month (16 Dec 2026)

> **Folded into [`handover-v2.md`](handover-v2.md) §11 (17 Dec 2026).** Read that; this note is kept for history.

**Does the app need a change? No.** No endpoint, field or error code changes; `openapi-mobile.json` and the contract (revision 1.5.2) are unchanged.

## What changes
A worker who joins or leaves during a month is now paid for the calendar days they were employed in it, from their join date up to their last working day (DEC-90). Before, the payroll draft paid every active worker a whole month and left out a worker deactivated before the draft.

So in an approved payslip (`GET /mobile/me/payroll`) for a joining or leaving month:
- `salary_portion` is the monthly fixed pay x days employed / days in the month. For example, a worker on 3,100.00 a month who joined on 10 September (21 of 30 days) gets `"2170.00"`.
- The hourly overtime rates are unchanged, so `ot1_amount` and `ot2_amount` are worked out as before.
- `gross_pay` and `net_pay` follow from those, as before.

Show the amounts as sent, as [`handover-v2.md`](handover-v2.md) §11 already says: never recalculate them from a monthly salary.

## Leavers
A leaver can't sign in once deactivated (`403 ACCOUNT_DISABLED` / `ACCOUNT_INACTIVE`), so they won't see the payslip for their last month in the app. Nothing for the app to do.
