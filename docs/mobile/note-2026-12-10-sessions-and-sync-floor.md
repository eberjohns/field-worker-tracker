# Note for the mobile team: sign-in limit, reused refresh tokens, sync floor (10 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**Does the app need a change? Probably not, but please test the three cases below.** The endpoints,
request and response fields and error codes are unchanged; `docs/mobile/openapi-mobile.json` is
unchanged and the contract stays at revision 1.5.0. Points 2 and 3 are what the contract already
promised; the server now does them (audit 2026-12-01 H4 and M7).

## 1. A phone sign-in lasts at most 90 days (new)

A sign-in on the phone now ends 90 days after the login, however often the app refreshes. Each
refresh token still lasts up to 30 days, but never past that 90-day limit. After it,
`POST /mobile/auth/refresh` returns `401 TOKEN_EXPIRED` ("Session expired: sign in again.").

The app already handles this: "if refresh fails, redirect to Login" (contract §11). The device
binding is kept, so the worker signs in again on the same phone without the Admin. If the app shows
its own text for this case, "Your session has expired. Please sign in again." fits.

The 90 days are a server setting (`SESSION_MAX_DAYS_MOBILE`) and may change with the owner's
confirmation; the app shouldn't assume a number.

## 2. A reused refresh token ends the sign-in (as in contract §2 and §4.3)

Each refresh returns a new refresh token, and the old one stops working, as before. New: if an old
token is sent again **more than 60 seconds** after it was replaced, the server treats it as a
stolen copy and revokes every token of that sign-in, including the newest one. The next refresh
returns `401 TOKEN_EXPIRED` and the worker signs in again.

Within the 60 seconds (for example a retry after the network dropped) the old token is only
refused with `401 TOKEN_EXPIRED`; the newer token keeps working.

What this means for the app: store the new `refresh_token` as soon as the response arrives
(contract §4.3), and never refresh twice in parallel with the same token (one refresh at a time,
other requests wait for it).

## 3. `resync_required` can now happen (as in contract §7)

The server deletes sync changes older than 60 days once a day. It now also raises
`sync_cursor_floor` to the last deleted change. A phone that was off, or didn't sync, for more than
about 60 days gets `resync_required: true` from `GET /mobile/sync/changes`; it should then load
`GET /mobile/sync/snapshot`, persist it and ack its cursor (contract §7, scenario 5 in §10). Before this
change the floor never moved, so such a phone silently missed the deleted changes.

To test on staging: ask us to run the retention purge with a short window, or use a cursor of `1`
once the first purge has run.

## Nothing else

Login, logout, events, day plans and payroll are unchanged. API responses now also carry security
headers (`X-Content-Type-Options`, `Content-Security-Policy` and others); HTTP clients ignore them.
