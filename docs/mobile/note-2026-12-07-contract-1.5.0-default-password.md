# Note for the mobile team: the company default password is back (contract rev 1.5.0, 7 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**Does the app need a change? No.** The endpoints, request and response fields and error codes are
the same as in rev 1.4.0. The first-login flow you already have (`must_change_password: true`, then
`POST /mobile/auth/change-password` with the password the worker just typed) works unchanged.
If you changed labels to "temporary password" for 1.4.0, "default password" is right again.

## What changed on the server (owner, 7 Dec 2026)

1. **One company default password** replaces the per-account temporary passwords of rev 1.4.0.
   The Admin sets it in the web app (Settings › Passwords). The server keeps only its hash.
2. **New employees, imported accounts and Admin resets** sign in with their Tally ID and that
   default, on the web and on the phone. There are no printed slips any more.
3. **First sign-in:** the reply has `must_change_password: true`, as before. The worker chooses their
   own password. It can't be the default: `400 CANNOT_REUSE_DEFAULT_PASSWORD`. That is the code's
   original meaning again.
4. **Expiry:** an account still on the default after `default_password_max_days` (7) is locked at
   the next sign-in: `403 ACCOUNT_LOCKED`, `reason: DEFAULT_PASSWORD_EXPIRED`, as before. The Admin
   resets it.
5. **No auto-provisioning**, unchanged from 1.4.0: a Tally ID without an account gets
   `401 INVALID_CREDENTIALS`.
6. **If the Admin hasn't set a default yet**, accounts on it can't sign in (`401
   INVALID_CREDENTIALS`) until it is set.
7. **Lockout message:** the `detail` of a `TOO_MANY_ATTEMPTS` lock now names the time zone
   ("UAE time") instead of "site time". `locked_until_local` is in the same time zone. Show
   `detail` as is.

## Nothing else

No change to sync, events, day plans or payroll. `docs/mobile/openapi-mobile.json` is unchanged.
