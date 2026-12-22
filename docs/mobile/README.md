# Mobile team pack

Everything the mobile team (the separate team building the worker phone app) needs from this repo. The app itself is not in this repo and is never changed here; changes on our side reach the team as notes and contract revisions.

**Current contract:** API contract version `1` (`X-Contract-Version: 1`), document **revision 1.5.2** (16 Dec 2026).

## Files to send the mobile team

| File | What it is |
|---|---|
| [`handover-v2.md`](handover-v2.md) | **Start here.** The current state in one document (16 Dec 2026, revision 1.5.2): server address, sign-in and passwords, device binding and revoke, consent, sessions and sync floor, day plans and time rules, holidays and weekly offs, country move and correction, events, payslips, error codes, boundaries, the Maps key, what to check in the app, open questions. |
| [`sync-contract.md`](sync-contract.md) | The contract: auth, device binding, consent, sync (snapshot, changes, ack), event batches, error codes, security expectations, changelog (§14). **The reference for every endpoint and field.** |
| [`openapi-mobile.json`](openapi-mobile.json) | Machine-readable OpenAPI for the `/api/v1/mobile/*` endpoints, generated from the backend. |

Send these three, from the same commit. Don't send anything from `docs/reference/client-files/` or `docs/archive/`.

**Superseded by `handover-v2.md`, kept for history; don't send:** [`handover-v1.md`](handover-v1.md) and every dated `note-*.md` below. The team never received them; v2 merges them as the current state. From now on, a change for the team is a new dated note **and** an update of the handover (or a v3), so the handover stays the one document to read.

**Also here:** [`integration-guide.md`](integration-guide.md), a step-by-step build guide (older; the handover wins where they differ), and [`google-maps-key.md`](google-maps-key.md), the Maps key page that runbook 08 links (its content is in handover-v2 §14).

**Regenerating `openapi-mobile.json`:** from `backend/`, `uv run python ../tools/export_openapi.py --tag mobile --out ../docs/mobile/openapi-mobile.json`. CI regenerates it and **fails if it differs** from the committed file ("mobile contract changed: bump the contract revision and update docs/mobile"). Then bump the revision, add a row below and in §14, regenerate, and write a note for the team.

## Mobile proxy (a phone in the browser)

`tools/mobile-proxy/` simulates a worker's phone against the real API: login, forced password change, consent, snapshot and delta sync, route playback, ENTRY/PING/EXIT, location off/on, offline batches and a network log. Use it to check server behaviour before raising an app bug.

```bash
python -m http.server 8085 --directory tools/mobile-proxy
```

Then open http://localhost:8085 with the backend on :8000 (the backend must allow that origin; see [`tools/mobile-proxy/README.md`](../../tools/mobile-proxy/README.md), which also covers the demo routes and freeing a worker's device binding).

## Contract revisions

| Date | Revision | Change | Note (superseded by `handover-v2.md`) |
|---|---|---|---|
| 2026-11-08 | 1.0.0 | Baseline (Phase 07): auth, device binding, consent, sync, event batches | — |
| 2026-11-15 | 1.0.1 | `GET /mobile/me/payroll` (approved payslip) | — |
| 2026-11-16 | 1.0.2 | `POST /mobile/consent/withdraw`; `403 CONSENT_WITHDRAWN` on uploads | — |
| 2026-11-17 | 1.1.0 | Voluntary password change; all payslips when `period` is omitted | — |
| 2026-11-18 | 1.1.1 | Contract audit: schemas aligned with the backend, examples for every endpoint | — |
| 2026-11-25 | 1.2.0 | Lockout `403 ACCOUNT_LOCKED` (5 tries, 15 min), `429 RATE_LIMITED` removed; no silent push in v1; weekly scorecard removed; gzip; boundaries documented (DEC-62 to DEC-66) | [`handover-v1.md`](handover-v1.md) |
| 2026-11-30 | 1.3.0 | `DAY_PLAN.is_public_holiday` and `holiday_name`; scheduled work on a holiday is `WORKING`; planned times and break resolve like attendance (DEC-70) | [`note-2026-11-30-contract-1.3.0.md`](note-2026-11-30-contract-1.3.0.md) |
| 2026-12-02 | 1.4.0 | Behaviour only (no endpoint, field or code change): no company default password and no auto-provisioning; each account gets its own temporary password from Admin; first sign-in forces a change; 7-day expiry. **The app needs no change** (optional wording) | [`note-2026-12-02-contract-1.4.0-temporary-passwords.md`](note-2026-12-02-contract-1.4.0-temporary-passwords.md) |
| 2026-12-07 | 1.5.0 | Behaviour only (no endpoint, field or code change): one company default password again (set by Admin, hash only) for new, imported and reset accounts; first sign-in forces a change; 7-day expiry; no slips; no auto-provisioning. **The app needs no change** | [`note-2026-12-07-contract-1.5.0-default-password.md`](note-2026-12-07-contract-1.5.0-default-password.md) |
| 2026-12-15 | 1.5.1 | Behaviour only (no endpoint, field or code change): a revoked phone stays revoked (tokens name their phone; `/auth/refresh` can return `403 DEVICE_NOT_ACTIVE`); `SETTINGS.location_policy_version` is the real current notice version and a new version reaches bound phones; the notice no longer fails with two versions. **The app probably needs no change; please test** | [`note-2026-12-15-device-revoke-and-consent.md`](note-2026-12-15-device-revoke-and-consent.md) |
| 2026-12-16 | 1.5.2 | A phone's access token lasts 15 minutes, as `expires_in` (900) says (it lasted 60). Documentation only otherwise: §11 lists `TOKEN_EXPIRED`, `ACCOUNT_INACTIVE` and `FORBIDDEN`; `426 APP_VERSION_UNSUPPORTED` reserved, not sent yet; §7.5 planned times describe the time-rule levels. **The app needs no change** | [`note-2026-12-16-contract-1.5.2.md`](note-2026-12-16-contract-1.5.2.md) (handover-v2 updated to 1.5.2) |

Full details per revision: [`sync-contract.md` §14](sync-contract.md#14-contract-changelog). A change to the contract always needs the owner's approval, a new row here and in §14, and a note for the team.

## Notes without a contract change

The notes up to 15 Dec 2026 are superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026), which includes them. Later notes are also in handover-v2.

| Date | Note | What it is |
|---|---|---|
| 2026-11-30 | [`note-2026-11-30-holiday-day-plans.md`](note-2026-11-30-holiday-day-plans.md) | Public holiday add, move and remove now send `DAY_PLAN` changes on the next incremental sync, with the same payload as the snapshot; schedule-change day plans corrected the same way. Sent with 1.2.0; its scheduled-holiday rows are superseded by 1.3.0. |
| 2026-12-01 | [`note-2026-12-01-zero-minute-break.md`](note-2026-12-01-zero-minute-break.md) | A time rule's 0-minute break now reaches `DAY_PLAN.planned.break_minutes` as 0 instead of the company default; the other points are unchanged for phones. |
| 2026-12-02 | [`note-2026-12-02-time-rule-levels.md`](note-2026-12-02-time-rule-levels.md) | Planned times and break in `DAY_PLAN` follow the time-rule levels (Worksites rules: start from the first site, end from the last, longest break; the crew break gives way to a longer season or worksite break). Payload unchanged. |
| 2026-12-02 | [`note-2026-12-02-production-base-url.md`](note-2026-12-02-production-base-url.md) | Production base URL `https://<FWT_DOMAIN>/api` on the client's server (runbook 11): HTTPS only, no certificate pinning, set as the `FWT_API_BASE_URL` build setting, not a literal. Contract unchanged. |
| 2026-12-10 | [`note-2026-12-10-api-base-url.md`](note-2026-12-10-api-base-url.md) | The base URL is **`https://fieldtracker.italianplanters.com/api`** (the client's server, DEC-84). It runs as staging for now; production gets a second hostname later. HTTPS (Let's Encrypt), no pinning. Contract unchanged. |
| 2026-11-30 | [`note-2026-11-30-time-rules-and-standing-holidays.md`](note-2026-11-30-time-rules-and-standing-holidays.md) | Time-rule create, edit and deactivate now send the affected working `DAY_PLAN`s on the next incremental sync; standing work on a public holiday now arrives as a 1.3.0 working holiday day instead of `SKIPPED`. |
| 2026-12-10 | [`note-2026-12-10-sessions-and-sync-floor.md`](note-2026-12-10-sessions-and-sync-floor.md) | A phone sign-in ends after 90 days (`401 TOKEN_EXPIRED`, sign in again); a rotated refresh token reused after 60 s revokes the whole sign-in, as §2 promised; the daily purge now raises `sync_cursor_floor`, so `resync_required` can happen, as §7 promised. Endpoints, fields and codes unchanged. |
| 2026-12-11 | [`note-2026-12-11-country-move.md`](note-2026-12-11-country-move.md) | A worker can be moved to another country from the 1st of a month (DEC-86). When the move applies, the next sync sends a `PROFILE` change and the window's `DAY_PLAN`s for the new country; `SETTINGS.timezone` follows at the next snapshot. Late events land on the old country's day. Contract unchanged. |
| 2026-12-11 | [`note-2026-12-11-country-correction.md`](note-2026-12-11-country-correction.md) | A country entered by mistake can be corrected while the worker has no attendance or phone events yet (DEC-87). The next sync sends a `PROFILE` change and the window's `DAY_PLAN`s for the corrected country, as for an applied move. Contract unchanged. |
| 2026-12-16 | [`note-2026-12-16-joiners-leavers-payslips.md`](note-2026-12-16-joiners-leavers-payslips.md) (folded into `handover-v2.md` §11) | Payslips of a joining or leaving month: `salary_portion` is the monthly fixed pay prorated by the calendar days employed (DEC-90). No field or code change. **The app needs no change** |
