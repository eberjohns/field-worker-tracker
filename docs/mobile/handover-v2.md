# Field Worker Tracker: mobile handover v2 (16 Dec 2026, contract 1.5.2)

**Audience: the mobile app team.** Everything the worker phone app needs from the server, as it is today. Read it on its own; you don't need any earlier note.

- **Contract:** version `1` (send `X-Contract-Version: 1`), document revision **1.5.2** (16 Dec 2026).
- **The reference:**
  - [`sync-contract.md`](sync-contract.md): every endpoint, field, example and scenario;
  - [`openapi-mobile.json`](openapi-mobile.json): the machine-readable schema of the `/api/v1/mobile/*` endpoints, generated from the server.

  This handover summarises them and adds what the server does around them. At 1.5.2 the two agree; if you find a difference, the contract's payloads win, and please tell us. Send all three files from the same commit.
- **It replaces** `handover-v1.md` and every dated `note-*.md` in this folder. Those are kept for history only; you don't need them.
- **Rules that don't change:**
  - The app collects and shows. The server verifies every location again and calculates attendance and pay; **the app never calculates attendance or pay.**
  - Ignore unknown fields and unknown entity types. New optional fields can appear at any time, while breaking changes come under a new API path with at least 60 days' notice.

Contents:
1. [Server address](#1-server-address)
2. [Sign-in and passwords](#2-sign-in-and-passwords)
3. [Device binding and revoke](#3-device-binding-and-revoke)
4. [Location consent notice](#4-location-consent-notice)
5. [Sessions and tokens](#5-sessions-and-tokens)
6. [Sync and the sync floor](#6-sync-and-the-sync-floor)
7. [Day plans and time rules](#7-day-plans-and-time-rules)
8. [Public holidays and weekly offs](#8-public-holidays-and-weekly-offs)
9. [Country move and country correction](#9-country-move-and-country-correction)
10. [Location events](#10-location-events)
11. [Payslips](#11-payslips)
12. [Error codes the app must handle](#12-error-codes-the-app-must-handle)
13. [Worksite and camp boundaries on the map](#13-worksite-and-camp-boundaries-on-the-map)
14. [Google Maps key setup (Android)](#14-google-maps-key-setup-android)
15. [Not used in v1](#15-not-used-in-v1)
16. [What to check in your current app](#16-what-to-check-in-your-current-app)
17. [Open questions for you](#17-open-questions-for-you)

---

## 1. Server address

| | Value |
|---|---|
| **API base URL** | **`https://fieldtracker.italianplanters.com/api`**, with no trailing slash |
| An endpoint | base URL + the contract path without its `/api` prefix, e.g. `https://fieldtracker.italianplanters.com/api` + `/v1/mobile/auth/login` |
| Health check | `https://fieldtracker.italianplanters.com/health` returns `{"status":"ok", ...}` |

- **One server for now, run as staging.**
  - It is the client's own server, and every change to the server's code reaches it after its checks.
  - Production will get a second hostname later, sent in a new handover. That switch should be a build change only, so **keep the base URL a build setting** (below), not a literal in the code.
- **HTTPS only.**
  - Plain HTTP gets a redirect, which a POST must not follow.
  - The certificate is from Let's Encrypt, which Android trusts by default, and renews by itself every 60 to 90 days. **Don't pin the certificate or its key:** a renewal would lock every phone out. If pinning is a must, talk to us first.
- **Same origin as the web app:** there is no separate API host.
- **Its own data.** Workers sign in with accounts made on this server. Each phone binds and does a fresh snapshot sync on its first sign-in here.

**The base URL as a build setting**, read like `MAPS_API_KEY` (section 14):

```kotlin
// app/build.gradle.kts
android {
    buildFeatures { buildConfig = true }
    defaultConfig {
        val apiBaseUrl = (project.findProperty("FWT_API_BASE_URL") as String?)
            ?: System.getenv("FWT_API_BASE_URL")
            ?: error("Set FWT_API_BASE_URL, e.g. https://fieldtracker.italianplanters.com/api")
        require(apiBaseUrl.startsWith("https://") && !apiBaseUrl.endsWith("/")) {
            "FWT_API_BASE_URL must be https:// with no trailing slash"
        }
        buildConfigField("String", "API_BASE_URL", "\"$apiBaseUrl\"")
    }
}
```

```kotlin
// Retrofit wants a trailing slash on its base URL
Retrofit.Builder().baseUrl(BuildConfig.API_BASE_URL + "/")
```

- **Locally:** set `FWT_API_BASE_URL=...` in `~/.gradle/gradle.properties`.
- **On CI:** set a variable per build flavour or track.

**Compression:** responses of 1 KB or more are gzip-compressed when the request sends `Accept-Encoding: gzip`. OkHttp and Retrofit send the header and unpack the body by themselves. If the app sets `Accept-Encoding` by hand, it must unpack the body too, or leave the header out.

## 2. Sign-in and passwords

Contract §4.1 and §4.2.

**Who has an account:**
- Workers sign in with their **Tally ID** (their employee number) and a password.
- **Admin creates every account**, for a new employee or through the import. **The phone never creates one:** a Tally ID without an account gets `401 INVALID_CREDENTIALS`, the same reply as a wrong password, so the reply never shows whether an ID exists.

**The default password** (the temporary password):
- New, imported and reset accounts all start on **one company default password**. Admin sets it in the web app (Settings › Passwords), and the server keeps only its hash.
- The worker gets it from the Admin; there are no printed slips.
- If the Admin hasn't set a default yet, accounts on it can't sign in (`401 INVALID_CREDENTIALS`).

**The forced change:**
- A sign-in with the default returns `must_change_password: true`. Until the worker changes it, only `POST /mobile/auth/change-password` works, and every other endpoint returns `403 PASSWORD_CHANGE_REQUIRED`.
- Send `old_password` (the default the worker just typed) and `new_password`. On success the same access token unlocks every endpoint at once.
- **Rules for the new password**, each refused with a `400`:
  - at least 8 characters (`PASSWORD_TOO_SHORT`);
  - not the default or the old password (`CANNOT_REUSE_DEFAULT_PASSWORD`);
  - the old password must be right (`INVALID_CURRENT_PASSWORD`).

**Expiry:** an account still on the default 7 days after it was put on it (the company setting `default_password_max_days`) is locked at the next sign-in, with `403 ACCOUNT_LOCKED` and `reason: DEFAULT_PASSWORD_EXPIRED`. The Admin resets it.

**Other password changes:**
- **Voluntary:** the worker can change their password at any time from the app's profile screen (the same endpoint).
- **Admin reset** of a forgotten password: the account goes back to the default, its lock is cleared, every sign-in is ended, and the next sign-in forces a change again.

**Lockout:**
- After **5 wrong passwords in a row** for one Tally ID, the account is locked for **15 minutes**. Both numbers are company settings and may change, so don't hard-code them.
- The 5th wrong attempt already gets the lock reply. While locked, every sign-in gets `403 ACCOUNT_LOCKED`, even with the right password.
- A successful sign-in resets the count, and the Admin can unlock early. **The server never sends `429` or `Retry-After`.**

```json
{
  "type": "about:blank",
  "title": "Account Locked",
  "status": 403,
  "detail": "Too many failed sign-in attempts. Try again after 14:35 (25 Nov 2026, UAE time) or ask Admin to unlock the account.",
  "code": "ACCOUNT_LOCKED",
  "instance": "/api/v1/mobile/auth/login",
  "reason": "TOO_MANY_ATTEMPTS",
  "locked_until": "2026-11-25T10:35:00+00:00",
  "locked_until_local": "2026-11-25 14:35"
}
```

- **`reason`:**
  - `TOO_MANY_ATTEMPTS`: temporary; the worker can try again after `locked_until`.
  - `DEFAULT_PASSWORD_EXPIRED` or `LOCKED`: needs the Admin.
- **Show `detail` as it is.** It names the time zone, and `locked_until_local` is in that zone.
- For `TOO_MANY_ATTEMPTS` you may disable the Sign-in button until `locked_until`. The app's own short local lock can stay.

## 3. Device binding and revoke

Contract §2, §4.1, scenario 8.

**Binding:**
- **One phone per worker.** The first successful sign-in binds the account to `device.device_identifier`.
- A sign-in from any other phone gets `403 DEVICE_MISMATCH` until the Admin resets the binding in the web app (Settings › Devices). Show "Contact Admin to reset device binding". The server also raises an Admin alert, "Sign-in from another phone", once per worker per day.
- **`device_identifier` must stay the same** for the life of the install. If it changes, for example after an app update, the worker is locked out until the Admin resets the binding.

**A revoked phone stays revoked:**
- Access tokens name the phone they were issued to. A token for any phone other than the worker's bound one gets `403 DEVICE_NOT_ACTIVE` on every mobile endpoint, even after the worker's new phone is bound.
- An Admin reset or revoke ends that phone's sign-ins at once.
- **`POST /mobile/auth/refresh` can return `403 DEVICE_NOT_ACTIVE`**, as well as the `401` codes in section 5.
- On `DEVICE_NOT_ACTIVE`, wherever it comes from:
  1. stop tracking;
  2. clear the stored tokens. Unsent events belong to the worker who captured them: never upload them under another worker's sign-in;
  3. show the sign-in screen with "This phone was disconnected by Admin".
- The bound phone is unaffected: it keeps working, refreshing and signing in again as before.

**A phone swap:**
1. The worker signs in on the new phone and gets `DEVICE_MISMATCH`.
2. The Admin resets the old phone.
3. The new phone signs in and is bound.
4. The old phone gets `DEVICE_NOT_ACTIVE` on its next request.

**Device details:** send `PUT /mobile/device` when the app version, OS version or location permission changes (`ALWAYS`, `WHILE_IN_USE`, `DENIED` or `RESTRICTED`). Every authenticated request also updates the phone's last-seen time for the Admin.

## 4. Location consent notice

Contract §5, scenario 7.

**When to show the notice:**
- **Show it before any tracking.** On first use, after the password change, show `GET /mobile/policy/location?language=<code>` and record acceptance with `POST /mobile/consent` and `{"policy_version": <the version shown>, "consented_at_utc": ...}`.
- **Language:** the server returns the requested language's copy of the current notice, or the English one when there is none.
- **Only the shown version can be accepted.** A version that was never published is refused with `422 VALIDATION_ERROR`. With nothing published yet, the built-in notice is version 1.

**A new version:**
- `SETTINGS.location_policy_version` is the notice in force: the highest version the Admin has published.
- When the Admin publishes a new version, every worker with a bound phone gets a `SETTINGS` `UPSERT` through `/sync/changes` with `priority: 1`.
- When `location_policy_version` is higher than the version this worker last accepted, show the new notice and **stop tracking until it is accepted**.

**Tracking stops until the notice is accepted: that is the app's job.**
- **The server only refuses uploads after a withdrawal.** It doesn't check whether the latest version was accepted.
- So the app must not start geofencing or GPS polling, or queue events:
  - before the first acceptance;
  - while a newer version waits for acceptance;
  - after a withdrawal.
- Don't record events "for later" while waiting either.

**Withdrawal:**
- `POST /mobile/consent/withdraw` (optional `{"reason": ...}`) stores the withdrawal and alerts the Admin. Stop collecting and uploading at once.
- From then on, `POST /mobile/events/batch` returns `403 CONSENT_WITHDRAWN`.
- To resume, show the notice and call `POST /mobile/consent` again.

## 5. Sessions and tokens

Contract §2, §4.3, §4.4.

**Tokens:**
- **Access token:** send it as `Authorization: Bearer <token>`. It lasts **15 minutes**: `expires_in` is 900 seconds. Refresh when it runs out, or when a request gets `401 INVALID_TOKEN`; don't hard-code a lifetime.
- **Refresh token:** `POST /mobile/auth/refresh` returns a new access token **and a new refresh token**; the old one stops working.
  - **Store the new refresh token as soon as the reply arrives**, in Android Keystore-backed storage, before anything else.
  - **One refresh at a time.** Other requests wait for it; never send two refreshes with the same token.
  - **A reused token:** if an old refresh token is sent again more than 60 seconds after it was replaced, the server treats it as a stolen copy and ends the whole sign-in, the newest token included. Within the 60 seconds (a retry after a dropped connection), the old token is only refused with `401 TOKEN_EXPIRED`, and the newer one keeps working.
  - A refresh token lasts up to 30 days, so a worker who opens the app at least once a month never needs to sign in again, until the 90-day limit below.

**Limits:**
- **A phone sign-in lasts at most 90 days**, however often the app refreshes. After that, refresh returns `401 TOKEN_EXPIRED`, and the worker signs in again on the same phone without the Admin; the binding is kept. "Your session has expired. Please sign in again." fits. The 90 days are a server setting.
- **When a refresh fails:** for `401` and `403` replies, clear the tokens and show the sign-in screen, with the message for the code (section 12). For a network error or `5xx`, keep the tokens and try again later.

**Sign-out:** `POST /mobile/auth/logout` with the refresh token returns `204`. Then clear the tokens and stop tracking.

## 6. Sync and the sync floor

Contract §6.2 and §7, scenarios 4 and 5.

**The first sync:**
- `GET /mobile/sync/snapshot` returns everything for the next 30 days: `PROFILE`, `SETTINGS`, `ACCOMMODATION`, `JOB`, `SCHEDULE_ITEM` and `DAY_PLAN`, and the `cursor` to continue from.
- Store it all and the cursor in **one** local transaction. Then call `POST /mobile/sync/ack` with that cursor.

**Changes since then:**
- **Pull them** with `GET /mobile/sync/changes?cursor=<last committed>&limit=200`, and loop while `has_more` is true.
- **Apply each page** in one local transaction:
  - an `UPSERT` replaces `(entity_type, entity_id)` when `entity_version` is at least the stored one; its `payload` is always the whole entity;
  - a `DELETE` removes it, and deleting something you don't have is not an error.
- **After the commit,** store `next_cursor` and ack it.
- **`priority: 1`** means the change is for today or tomorrow. Apply it first, and if tracking is on, register today's geofences again.

**When to sync** (there is no push):
- **on app open**;
- **when the network comes back**;
- **every 15 minutes in the foreground**, with `POST /mobile/heartbeat`. Pull when its reply says `has_pending_changes: true`;
- **when a `POST /mobile/events/batch` reply's `latest_cursor`** is newer than yours;
- **just before the morning alarm.**

**The sync floor:**
- The server deletes sync changes older than 60 days once a day and raises its floor with them.
- A phone whose cursor is below the floor, for example one that was off for about 60 days, gets `resync_required: true`. Then:
  1. drop the stored synced data (**never the unsent events**);
  2. load the snapshot again;
  3. store it and ack its cursor.

**Housekeeping:** remove `SCHEDULE_ITEM` and `DAY_PLAN` rows more than 7 days old, and keep the 30 days ahead.

**`SETTINGS`** (`entity_id: "self"`) holds:
- the geofence margin (`geofence_circle_radius_m`);
- the polling intervals;
- `alarm_lead_minutes`;
- `location_policy_version`;
- `timezone`, for example `Asia/Dubai`.

**Which changes are sent:** `SETTINGS` reaches a phone in the snapshot, and as a change only when a new consent notice is published. A change to anything else in it, `timezone` for instance, arrives with the next snapshot, at sign-in or at a resync.

**`SCHEDULE_ITEM`:**
- **`status`:** `ACTIVE`, `CANCELLED`, `REASSIGNED` or `COMPLETED`. Track only `ACTIVE` items.
- **`source`:** `PLANNED`, `TEMPLATE`, `REASSIGNMENT`, `COVER` or `FOLLOW_UP`. Treat any value you don't know as `PLANNED`.
- **Planner templates:** they become real items with real ids, for the next 4 weeks. Template and planner changes arrive as normal `UPSERT` and `DELETE` changes.

## 7. Day plans and time rules

Contract §7.5 `DAY_PLAN`.

**One `DAY_PLAN` per date** in the window (`entity_id` is the ISO date), worked out by the server. Read the planned times, break, standard hours and alarm for a date only from it, never from `SETTINGS`.

```json
{
  "work_date": "2026-11-03",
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
  "is_public_holiday": false,
  "holiday_name": null
}
```

**`status`**, in this order when several apply:

| Order | Case | `status` | `marker` | `planned`, `alarm_time` |
|---|---|---|---|---|
| 1 | Approved leave | `LEAVE` | `null` | `null` |
| 2 | Scheduled work, **on a holiday or a weekly off too** | `WORKING` | `null` | set |
| 3 | Public holiday without work | `SKIPPED` | `PUBLIC_HOLIDAY` | `null` |
| 4 | The worker's weekly off without work | `OFF` | `WEEKLY_OFF` | `null` |
| 5 | Anything else | `FREE` | `null` | `null` |

On `WORKING` days, ring the alarm at `alarm_time` and track the day. On every other day, don't ring and don't track.

**Times:**
- `planned` times and `alarm_time` are **local wall-clock times** at the worker's site. `alarm_time` is `accommodation_start` minus `SETTINGS.alarm_lead_minutes`.
- **`planned` comes from the time rules**, the same ones attendance uses, so the phone and the attendance record agree. The levels, strongest first: **the employee, drivers, worksites, the company's season, the company default.**
  - A narrower rule sets only the times it names and inherits the rest from the wider levels.
  - **Worksite rules:** the day's start times (`accommodation_start`, `first_site_start`) follow the day's **first** scheduled site (by `sequence`), and the end times (`last_site_end`, `accommodation_end`) the **last**.
  - **The break** is the worker's crew break, unless a season or worksite rule in force that day has a longer one; across sites, the longest break counts. A rule for the person or for drivers wins over both.
  - **`break_minutes` can be `0`**, for example a Ramadan rule with a short day and no break. Show "no break", and don't schedule a break reminder.
  - So two workers in one crew, or one worker on two days, can have different times when their sites differ.
- **`standard_hours`:** the worker's standard day plus the rule's change, for example −2 h in Ramadan, rounded to whole hours.

**When day plans are sent again:** each of these sends `DAY_PLAN` upserts inside the window on the next incremental sync, with exactly what a snapshot would send for each date:
- **a schedule change;**
- **a time rule created, edited, ended or removed:** the **working** days it covers, including days a moved rule left. One company-wide edit can send up to 31 rows for one worker at once.
- **a public holiday added, moved, renamed or removed;**
- **a country move or correction** (section 9).

Replace the stored day plan, and **set that day's alarm again** from `alarm_time`. A `WORKING` day can turn back into `FREE` and back again.

## 8. Public holidays and weekly offs

- **`is_public_holiday`** (true or false) and **`holiday_name`** (for example "Eid Al Fitr") are set on every status when the date is a public holiday of the worker's country.
- **A holiday with scheduled work is a normal `WORKING` day** with times and an alarm. Track it like any working day. Showing "Eid Al Fitr, working day" is optional.
- **A holiday without work** is `SKIPPED`. A worker on approved leave keeps `LEAVE`. **Removing a holiday never marks anyone off:** the day goes back to `WORKING`, `OFF` or `FREE`.
- **The weekly off** is the worker's own day, `PROFILE.weekly_off_day`, Friday when not set. Without work it is `OFF`; with scheduled work, for example a cover, it is `WORKING`.
- **Pay (DEC-89, since 16 Dec 2026):** public holidays and weekly offs are **paid days off**.
  - Every hour worked on them is OT2 (overtime at the higher rate), paid once approved.
  - There are **no required hours** on them: a worker scheduled on one who doesn't turn up is **not absent** and loses no pay.
  - `standard_hours` on such a `WORKING` day still shows the normal day's length. If the app shows hours, don't present them as "required" or "short" on these days.
  - Nothing in the payload changed for this.
- **Holiday changes:** an Admin can add, move (moon sighting), rename or remove a holiday at short notice. The affected dates arrive as `DAY_PLAN` upserts; see section 7.

## 9. Country move and country correction

Nothing to build. This is what a phone sees.

**A move** (for example the UAE to Saudi Arabia):
- It always starts on the **1st of a month**. From that day the worker follows the new country's time zone, public holidays, time rules and currency.
- **When it takes effect** (straight away if it's dated today, otherwise early on the 1st), the next incremental sync carries:
  - a `PROFILE` change;
  - `DAY_PLAN` changes for the whole window, worked out for the new country.
- **Before then,** day plans after the move date still use the old country, and they are all sent again when it applies.
- **`SETTINGS.timezone`** follows at the next snapshot (sign-in or resync). Alarm and planned times are local wall-clock times, so they don't depend on it.
- **Events:** the server places each event on the day of the country the worker was in at that moment, so an event uploaded late still lands on the right day.

**A correction** (a country entered by mistake):
- It is allowed only while the worker has no attendance and no phone events yet, so in practice it happens before their first day.
- The next sync carries the same `PROFILE` and `DAY_PLAN` changes as a move. Most phones simply get the right country in their first snapshot.

## 10. Location events

Contract §8.

**Upload:**
- `POST /mobile/events/batch` takes up to **200 events**, oldest first.
- **Event types:** `ENTRY`, `EXIT`, `PING`, `LOCATION_DISABLED` and `LOCATION_ENABLED`.
- **`event_id`:** create a UUID when the event is captured and keep it for every retry; the server answers `DUPLICATE` for one it already has.
- **Never change a device timestamp.** Send `device_clock_utc` at upload; the server flags clock skew but never rewrites times.

**Each event's result:**
- **`ACCEPTED` or `DUPLICATE`:** delete it from the outbox.
- **`REJECTED`:** log it and delete it; don't retry. The reasons are `INVALID_SCHEMA`, `INVALID_COORDINATES`, `TIMESTAMP_IN_FUTURE` (more than 5 minutes ahead) and `TIMESTAMP_TOO_OLD` (more than 7 days old).

**When the whole batch fails:**
- **A network error or `5xx`:** retry the same events, with backoff from 5 s up to 1 h, with jitter.
- **`401 INVALID_TOKEN`:** refresh, then retry.
- **`403 CONSENT_WITHDRAWN` or `403 DEVICE_NOT_ACTIVE`:** stop tracking (section 12).

**Location services:**
- When location is turned off during tracking, upload `LOCATION_DISABLED` at once, with the last known fix, then `PUT /mobile/device` with the new permission state.
- When it comes back, upload `LOCATION_ENABLED` at once. The supervisor gets an alert in between.

**How the server checks:** every position is checked again against the real boundaries. The phone's `ENTRY` and `EXIT` are hints; the server's verdict drives attendance. Contract §8.3 lists the verdicts and flags.

## 11. Payslips

Contract §9.1.

- **`GET /mobile/me/payroll`:** every **approved** payslip, newest first (`[]` when none).
- **`?period=YYYY-MM`:** one month, or `404 PAYROLL_NOT_FOUND` until it is approved. Show "Payslip not available yet for this month".
- **Amounts and hours are exact decimal strings,** for example `"1156.19"`. Parse them as decimals and show them; never recalculate totals.
- **A joining or leaving month** (DEC-90, 16 Dec 2026; no contract change):
  - `salary_portion` is the monthly fixed pay × days employed ÷ days in the month, so it is less than the monthly salary. Example: 3,100.00 a month, joined on 10 September (21 of 30 days), gives `"2170.00"`.
  - The hourly overtime rates are unchanged, so `ot1_amount` and `ot2_amount` are worked out as before; `gross_pay` and `net_pay` follow from these.
  - Show the amounts as sent; never recalculate them from a monthly salary.
  - A leaver can't sign in once deactivated (`403 ACCOUNT_DISABLED` / `ACCOUNT_INACTIVE`), so they won't see their last month's payslip in the app. Nothing for the app to do.
- **Known gap,** being fixed on the server (audit MOB-8): this endpoint checks the sign-in but not yet the phone, so a revoked phone's access token can read the list until it expires (at most 15 minutes). Nothing for the app to change; a short note will follow when it's fixed.

## 12. Error codes the app must handle

**The error body:**
- Every error is RFC 7807 JSON (`application/problem+json`), with `type`, `title`, `status`, `detail`, `code` and `instance`.
- **Branch on `code`, and show `detail` to the worker.** There is no `message` key.
- Some errors add fields: `ACCOUNT_LOCKED` adds `reason` and `locked_until`, and a `422` adds `invalid_params`.

| HTTP | `code` | Where | The app must |
|---|---|---|---|
| 400 | `INVALID_CURRENT_PASSWORD` | change-password | Mark the current-password field |
| 400 | `PASSWORD_TOO_SHORT` | change-password | "At least 8 characters" |
| 400 | `CANNOT_REUSE_DEFAULT_PASSWORD` | change-password | "Choose a password of your own: it can't be the default password" |
| 400 | `NO_EMPLOYEE_LINKED` | payslips | Show `detail`; contact Admin |
| 401 | `INVALID_CREDENTIALS` | login | "Wrong Tally ID or password" (also an unknown ID, or no default password set yet) |
| 401 | `UNAUTHENTICATED` | any endpoint with a token | Send the token. If you have none, show sign-in |
| 401 | `INVALID_TOKEN` | any endpoint with a token; refresh | Endpoint: refresh, then retry once. Refresh: clear tokens, show sign-in |
| 401 | `TOKEN_EXPIRED` | refresh | The 90-day limit, a revoked sign-in or a reused token: clear tokens, show sign-in ("Your session has expired") |
| 401 | `USER_NOT_FOUND` | any endpoint with a token | Clear tokens, show sign-in |
| 403 | `PASSWORD_CHANGE_REQUIRED` | every endpoint but change-password | Open the change-password screen |
| 403 | `DEVICE_MISMATCH` | login | "This account is bound to another phone. Contact Admin to reset device binding" |
| 403 | **`DEVICE_NOT_ACTIVE`** | **every mobile endpoint, refresh included** | Stop tracking, clear tokens, show sign-in with "This phone was disconnected by Admin" (section 3) |
| 403 | `ACCOUNT_LOCKED` | login | Show `detail`. `reason: TOO_MANY_ATTEMPTS`: retry after `locked_until`; otherwise "contact Admin" |
| 403 | `ACCOUNT_DISABLED` | login and mobile endpoints | The worker was deactivated: stop tracking, clear tokens, "Contact Admin" |
| 403 | `ACCOUNT_INACTIVE` | refresh, payslips | The same case as `ACCOUNT_DISABLED`; handle it the same way |
| 403 | `FORBIDDEN` | mobile endpoints | The account has no worker profile (an office account): "This account can't use the app" |
| 403 | `CONSENT_WITHDRAWN` | events batch | Stop tracking; offer the notice again (section 4) |
| 404 | `PAYROLL_NOT_FOUND` | payslips with `period` | "Payslip not available yet for this month" |
| 404 | `EMPLOYEE_NOT_FOUND` | mobile endpoints | Show `detail`; contact Admin |
| 422 | `VALIDATION_ERROR` | any | A bug in the request: log `invalid_params`, don't retry it unchanged. On consent: the version wasn't published |
| 426 | `APP_VERSION_UNSUPPORTED` | any | **Reserved, not sent yet.** If it ever comes, force an update |
| 5xx, network | none | any | Keep the tokens and the outbox; retry with backoff |

- **`min_app_version`** in the heartbeat reply is `1.0.0` today. If your version is lower than it, ask the worker to update.

## 13. Worksite and camp boundaries on the map

Where they come from:

| Entity | Field | Also |
|---|---|---|
| `JOB` (one per worksite in the 30-day schedule) | `boundary` | `geofence_circle`, `boundary_missing` |
| `ACCOMMODATION` (the worker's camp) | `boundary` | `geofence_circle` |

When the Admin redraws a boundary, the app gets an `UPSERT` of that `JOB` or `ACCOMMODATION`.

**Format:**
- **A GeoJSON `Polygon` object, not WKT.** Positions are **`[longitude, latitude]`**, not lat/lng; getting them backwards puts Dubai sites in the sea off Somalia.
- `coordinates[0]` is the outer ring, and any further rings are holes.
- Each ring is closed: its last position repeats the first. Don't rely on the order of the corners.
- **`boundary_missing: true`** (with `boundary` and `geofence_circle` `null`): show the site in the schedule, but register no geofence and draw no polygon.
- **`geofence_circle`** is `{"center": {"lat": ..., "lng": ...}, "radius_m": ...}`, the trigger for the phone's geofence. The polygon is the real boundary for the inside/outside check.

```kotlin
/** GeoJSON ring [[lng, lat], ...] -> LatLng list, dropping the closing repeat. */
fun ringToLatLng(ring: List<List<Double>>): List<LatLng> {
    val points = ring.map { (lng, lat) -> LatLng(lat, lng) }   // swap: GeoJSON is lng, lat
    return if (points.size > 1 && points.first() == points.last()) points.dropLast(1) else points
}

fun drawBoundary(map: GoogleMap, coordinates: List<List<List<Double>>>): Polygon {
    val options = PolygonOptions()
        .addAll(ringToLatLng(coordinates[0]))
        .strokeWidth(4f)
        .strokeColor(0xFF2563EB.toInt())
        .fillColor(0x332563EB)
        .clickable(false)
    coordinates.drop(1).forEach { hole -> options.addHole(ringToLatLng(hole)) }
    return map.addPolygon(options)
}
```

**Using it:**
- **Updating:** keep the `Polygon` and set `points` and `holes` again on an `UPSERT`. Remove it on a `DELETE`, or when `boundary_missing` becomes true.
- **Inside or outside:** `PolyUtil.containsLocation(point, outer, true)` from `com.google.maps.android:android-maps-utils`; a point inside a hole is outside.
- **No geocoding:** the phone never turns positions into addresses, or the reverse.

## 14. Google Maps key setup (Android)

**Why there's a key:** the app shows the worker's sites and camp with the **Maps SDK for Android**, which needs an API key to load the map. The key only shows the map; inside/outside checks use the polygon itself.

**Who does what:**

| Who | Does |
|---|---|
| The client | Owns the Google Cloud project and its billing. |
| Our side (the owner) | Creates and restricts the Android key in that project, sends it to you privately (never in email text, a ticket or a repository), sets the alerts and rotates the key. |
| You | Send us the package name and SHA-1 fingerprints, read the key from a build variable, test debug and release builds, and never commit the key. |

**How the key is restricted:**
- **Its own key,** named `fwt-android-app`, never the web dashboard's key.
- **Application restriction: Android apps.** It lists the package name with:
  - the **App signing key** SHA-1 from Play Console › App integrity (with Play App Signing on);
  - the upload key SHA-1 and the debug SHA-1 (`./gradlew signingReport`) for testing. A separate test key, `fwt-android-test`, restricted the same way, works too.
- **API restriction:** Maps SDK for Android only.

**Cost and limits:**
- **No Map ID.** Without one, Google doesn't charge for map loads from the Android SDK. A Map ID (cloud-based styling) moves the app onto a billed SKU.
  - Don't set `mapId`, and don't use cloud styling.
  - Use the SDK's normal `Marker` and `Polygon`.
  - For a custom look, use a local JSON style (`MapStyleOptions`).
- **No other Google API,** with this key or from the app: no Places, Geocoding, Directions, Routes, Roads or Distance Matrix.

**Putting the key in the app:** through the `MAPS_API_KEY` build variable, never as a literal.

```xml
<!-- AndroidManifest.xml, inside <application> -->
<meta-data
    android:name="com.google.android.geo.API_KEY"
    android:value="${MAPS_API_KEY}" />
```

```kotlin
// app/build.gradle.kts
android {
    defaultConfig {
        manifestPlaceholders["MAPS_API_KEY"] =
            (project.findProperty("MAPS_API_KEY") as String?)
                ?: System.getenv("MAPS_API_KEY")
                ?: ""
    }
}
```

- **Locally:** `MAPS_API_KEY=...` in `~/.gradle/gradle.properties`, outside the repository.
- **On CI:** a `MAPS_API_KEY` secret passed as an environment variable. The Secrets Gradle Plugin with a git-ignored `secrets.properties` works as well.
- **Never write the key in logs, crash reports or analytics.**

**Send us (to the owner):**
1. the package name of each build flavour that shows a map;
2. the SHA-1s of the app signing key, the upload key and the debug key;
3. confirmation that the key is read from `MAPS_API_KEY` and isn't in your repository;
4. the release check below, with the build number and phone model.

When the package name or a signing key changes, send them again **before** the release, because the key's restriction has to change first.

**Release check:**
- [ ] The release build reads `MAPS_API_KEY` from CI secrets.
- [ ] On a real phone, the release build shows the map. Logcat has no `Authorization failure` or `API key not authorized`, which would mean a wrong SHA-1 or package name.
- [ ] No `mapId` is set anywhere.
- [ ] A known site is drawn in the right place, and a site with `boundary_missing: true` has no polygon and no geofence.

## 15. Not used in v1

- **No push:**
  - the server sends none;
  - don't register for push and don't set up Firebase Messaging;
  - don't ask for notification permission for push.

  `push_token` is still accepted on sign-in and `PUT /mobile/device`, but never used, so send `null` or leave it out. Local notifications (the morning alarm, arrival and departure) stay.
- **No weekly scorecard:** `GET /mobile/me/scorecard` returns `404`, and the `SCORECARD` entity is never sent. Don't build a scorecard screen.
- **Reserved:** ignore the `PAYROLL_SUMMARY` entity type.
- **Not sent yet:** handle `TRANSPORT_RUN` as the contract describes when it arrives, and ignore it until then.

## 16. What to check in your current app

Please run these against `https://fieldtracker.italianplanters.com/api`, using the test accounts and phones agreed with the owner (question 1 in section 17), and send us the results. Where the app does something else, tell us before changing it.

**Prepare** (ask the owner to do the Admin steps in the web app):
- two test workers with Tally IDs on the default password;
- two phones, A and B;
- a worksite with a boundary on the workers' schedules for the next days;
- one weekly off and one public holiday in the window, the holiday with scheduled work for one worker only.

You can also compare the server's replies with our browser simulator, [`tools/mobile-proxy/`](../../tools/mobile-proxy/README.md), in the same repository.

| # | Area | Steps | Expected |
|---|---|---|---|
| 1 | Address | Build with `FWT_API_BASE_URL` set to the URL above. Open `/health` in the phone's browser | Builds without the URL in the code; `{"status":"ok"}`; no pinning errors |
| 2 | First sign-in | Phone A, worker 1, default password | `must_change_password: true`, and the app opens the change-password screen. Any other call before the change gets `403 PASSWORD_CHANGE_REQUIRED` |
| 3 | Password rules | Try a 7-character password, then the default again, then a wrong current password, then a good one | `PASSWORD_TOO_SHORT`, `CANNOT_REUSE_DEFAULT_PASSWORD`, `INVALID_CURRENT_PASSWORD`, each shown on the right field; then success with no new sign-in |
| 4 | Unknown ID | Sign in with a Tally ID that has no account | `401 INVALID_CREDENTIALS`, shown like a wrong password. No account is created |
| 5 | Lockout | 5 wrong passwords, then the right one | The 5th gets `403 ACCOUNT_LOCKED`, `reason: TOO_MANY_ATTEMPTS`, and the right password is also refused. The app shows `detail` and handles no `429` |
| 6 | Consent first | After the password change, before accepting the notice | The notice is shown. Before **Accept** there is no geofence, no GPS polling and no event in the outbox. After it, `POST /mobile/consent` with the version shown, and tracking can start |
| 7 | Snapshot | The first sync after consent | One local transaction, the cursor stored, `POST /mobile/sync/ack` sent. Tomorrow's alarm is set from `DAY_PLAN.alarm_time` |
| 8 | Second phone | Sign in as worker 1 on phone B | `403 DEVICE_MISMATCH`, "Contact Admin to reset device binding" |
| 9 | Revoke | Phone A signed in and tracking. The Admin resets phone A in Settings › Devices; worker 1 signs in on phone B | Phone A gets `403 DEVICE_NOT_ACTIVE` at once on sync, upload **and refresh** (force one), stops tracking, clears its tokens and shows sign-in. Phone B works |
| 10 | New notice | The Admin publishes a new notice version in Settings › Consent Policies; phone B syncs | A `SETTINGS` change with the higher `location_policy_version`. The app stops tracking and shows the new notice; after **Accept**, tracking resumes |
| 11 | Withdrawal | Withdraw consent in the app, then force an upload of a queued event | Tracking stops at once. An upload gets `403 CONSENT_WITHDRAWN`. Re-consenting brings tracking back |
| 12 | Refresh | Keep the app open past `expires_in` (15 minutes) and use it. Then turn on airplane mode in the middle of a refresh and turn it off again | A request with a token older than 15 minutes gets `401 INVALID_TOKEN`; the app refreshes once and retries. One refresh at a time; the new refresh token is stored at once. After the dropped refresh, the app recovers without signing out, or at worst asks for a sign-in; it never loops |
| 13 | Holidays and weekly offs | Look at the test holiday and weekly off in the app | The worker with work on the holiday: `WORKING` with an alarm and `is_public_holiday: true`. The other worker: `SKIPPED`, no alarm. The weekly off: `OFF`, no alarm. No "required hours" or "short" on any of them |
| 14 | Time-rule change | The Admin edits a time rule covering tomorrow (for example the start time, or a 0-minute break) | The next sync brings tomorrow's `DAY_PLAN`; the alarm moves to the new `alarm_time`; a 0 break shows as "no break" |
| 15 | Mid-day change | A supervisor reassigns worker 2 to another site for today | The heartbeat shows `has_pending_changes`; the app pulls and applies the `priority: 1` changes and registers the new site's geofence at once |
| 16 | Offline | Walk into the site with mobile data off; turn it on later | Events are queued with their original times and sent oldest first, up to 200 per batch. `ACCEPTED` and `DUPLICATE` are removed from the outbox, and nothing is sent twice after a retry |
| 17 | Location off | Turn location off during tracking, then on again | `LOCATION_DISABLED` uploaded at once with the last fix, then `PUT /mobile/device`; `LOCATION_ENABLED` uploaded when it's back |
| 18 | Map | A release build on a real phone | The map shows, the site's polygon is in the right place, and a site with `boundary_missing` shows in the list without a polygon |
| 19 | Resync | Ask us for a test where the phone's cursor is below the floor | `resync_required: true`; the app loads the snapshot again and keeps its unsent events |
| 20 | Deactivated | The Admin deactivates worker 2 while phone A is signed in | The next request gets `403 ACCOUNT_DISABLED`, or `ACCOUNT_INACTIVE` on refresh. Tracking stops, the tokens are cleared, and the app says to contact the Admin |
| 21 | Payslips | Open payslips with none approved, then ask for a month that isn't approved | `[]` shown as "no payslips yet"; `404 PAYROLL_NOT_FOUND` shown as "not available yet" |
| 22 | Unknown data | (Code review) | Unknown fields, entity types and `source` values are ignored or treated as `PLANNED`, and nothing crashes |

## 17. Open questions for you

Please answer to the owner, who passes the answers on.

1. **Test setup:** which phones, and how many test workers, do you want on the server? Who on your side may ask the Admin to reset a phone during tests?
2. **Your baseline:** which contract revision is your current build made against? We assume 1.1.1 or earlier, since you've had no handover. Which of the checks in section 16 already pass?
3. **Consent:** does the app start tracking, or keep events, before the notice is accepted, or while a newer version waits? The server doesn't stop that (section 4).
4. **Refresh:** does any non-200 refresh lead to the sign-in screen? Is refresh one at a time, and is the new refresh token stored before anything else?
5. **Phone identity:** what is `device_identifier` on your side, and does it survive an app update or reinstall? A change locks the worker out until the Admin resets the binding.
6. **Address:** is the base URL already a build setting, and does the app pin certificates anywhere?
7. **Push and scorecard:** does anything in the app still register for push or call the scorecard?
8. **Maps key:** what are your package name(s) and SHA-1 fingerprints, and who holds the Play Console account?
9. **Hours on screen:** does the app show required or remaining hours on a day? If so, how will it show holidays and weekly offs, which have none (section 8)?
10. **Languages:** which `language` codes does the app ask the notice for? The Admin publishes a copy for each.
11. **iOS:** is an iPhone version planned? The contract accepts `platform: "IOS"`, but this handover covers Android only.
12. **App version:** do you want the server to require a minimum app version (`min_app_version`, `426 APP_VERSION_UNSUPPORTED`)? Today it requires none.
