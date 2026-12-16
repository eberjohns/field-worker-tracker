# Note for the mobile team: revoked phones and consent notice versions (15 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**Does the app need a change? Probably not, but please test the cases below.** No endpoint,
request or response field, or error code is new; `docs/mobile/openapi-mobile.json` is unchanged.
The contract goes to revision 1.5.1 (behaviour only). These are fixes from the pre-pilot audit
(MOB-2, MOB-3).

## 1. A revoked phone stays revoked (MOB-2)

**Before:** after an Admin reset a phone, it got `403 DEVICE_NOT_ACTIVE`, but as soon as the worker
bound a new phone, the old phone's tokens worked again, and its refresh token too.

**Now:**
- Access tokens from `/mobile/auth/login` and `/mobile/auth/refresh` name the phone they were
  issued to. A token for any phone other than the worker's bound one gets
  `403 DEVICE_NOT_ACTIVE`, on every mobile endpoint.
- An Admin reset or revoke ends that phone's sign-ins at once.
- `POST /mobile/auth/refresh` **can now return `403 DEVICE_NOT_ACTIVE`** (before, only `401`
  codes). It means the same as elsewhere (contract §11): stop tracking, clear the stored tokens,
  show the login screen. If the app treats every non-200 refresh as "sign in again", nothing changes.
- The bound phone is unaffected: it keeps working, refreshing and signing in again as before.
- Tokens issued before this release name no phone. They keep working on the bound phone until
  they expire (15 minutes); the next refresh issues a token that names it. Nobody has to sign in
  again.

**Please test:** sign in on phone A; Admin resets phone A in Settings › Devices; sign in on phone B.
Phone A must get `403 DEVICE_NOT_ACTIVE` on sync, upload and refresh, and go back to the login
screen. Phone B must work.

## 2. Consent notice versions (MOB-3)

**Before:** once Admin published a second version of the location notice,
`GET /mobile/policy/location` returned `500`, so a new phone could not get past the consent step.
`SETTINGS.location_policy_version` was always `1`, so phones were never asked to accept a new notice.

**Now:**
- `GET /mobile/policy/location` returns the current version (the highest published), in the
  requested language if Admin published that language's copy of it, otherwise in English.
- `SETTINGS.location_policy_version` is that current version, in the snapshot and in changes.
  The `SETTINGS` entity's `entity_version` is the same number.
- When Admin publishes a new version, every worker with a bound phone gets a `SETTINGS` `UPSERT`
  through `/sync/changes` (priority 1). As the contract already says (§5.1): when
  `location_policy_version` is higher than the version the worker last accepted, show
  `GET /mobile/policy/location` and require `POST /mobile/consent` with that `version` before
  tracking again.
- A withdrawal (`POST /mobile/consent/withdraw`) is now stored against the current version.

**Please test:** with the app installed and consented, Admin publishes a new notice version in
Settings › Consent Policies. After the next sync, the app shows the new notice and asks for
acceptance; after accepting, tracking resumes. A new phone signing in afterwards sees the new
notice at its first consent step.

## Not in this change

`GET /mobile/me/payroll` still uses the general sign-in check, not the phone one (audit MOB-8):
a revoked phone's token, while still valid (15 minutes), can read the payslip list. It is queued
as a separate fix and will come with its own note.
