# Note for the mobile team: contract revision 1.5.2 (16 Dec 2026)

**Does the app need a change? No**, if it refreshes when `expires_in` runs out or on `401 INVALID_TOKEN`, and treats every refused refresh as "sign in again". No endpoint, request or response field, or error code is new; `openapi-mobile.json` is unchanged. [`handover-v2.md`](handover-v2.md) is updated to 1.5.2 and stays the one document to read.

## 1. A phone's access token lasts 15 minutes
The login and refresh replies always said `expires_in: 900`, and the contract said 15 minutes, but the server let a phone's access token live 60 minutes. It now lasts 900 seconds, as stated. An app that refreshes at `expires_in` sees no difference. An app that kept using a token past `expires_in` now gets `401 INVALID_TOKEN` after 15 minutes: refresh, then retry once. Web tokens are unchanged.

## 2. The error table (contract §11) is complete
Three codes the server already sent are now listed, with when each is sent:
- `401 TOKEN_EXPIRED`, from `POST /mobile/auth/refresh` only: the refresh token or the sign-in has ended (30-day refresh token, 90-day sign-in limit, logout, an Admin password reset, a replaced refresh token sent again). Sign in again.
- `403 ACCOUNT_INACTIVE`, from refresh and `GET /mobile/me/payroll`: the account was deactivated, the same case as `ACCOUNT_DISABLED` elsewhere. Stop tracking, clear the session, "contact Admin".
- `403 FORBIDDEN`: the account has no worker profile (an office account). "This account can't use the app."

`426 APP_VERSION_UNSUPPORTED` is marked **reserved, not sent yet**: no request is refused for its app version today (`min_app_version` is `1.0.0`).

## 3. Planned times: the wording matches the server
§7.5 now describes the time-rule levels the server has used since 2 Dec (employee, drivers, worksites, the company's season, the company default; worksite rules by the day's first and last site; the crew break unless a season or worksite rule has a longer one). The values the phone receives don't change.
