# Note for the mobile team: production base URL (2 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**No contract change.** Endpoints, payloads and errors stay as in `sync-contract.md` 1.3.0. Only the server address changes when the client's own server goes live (runbook 11).

> **Update, 10 Dec 2026:** the hostname is `fieldtracker.italianplanters.com`, so the base URL is `https://fieldtracker.italianplanters.com/api`. That server runs as staging for now. See [`note-2026-12-10-api-base-url.md`](note-2026-12-10-api-base-url.md).

## The address

| | Value |
|---|---|
| Base URL (production) | `https://<FWT_DOMAIN>/api`, no trailing slash. We send the real hostname when the client confirms it (for example `tracker.<client domain>`) |
| Full endpoint URLs | base URL + the contract path without its `/api` prefix, e.g. `https://<FWT_DOMAIN>/api` + `/v1/mobile/auth/login` |
| Pilot (Render) | the current Render URL, unchanged until the switch |

- **HTTPS only.** Plain HTTP gets a redirect, which a POST must not follow. The certificate comes from Let's Encrypt, which Android trusts by default, and renews every 60 to 90 days.
  - **Don't pin the certificate or its key.** A renewal would lock every phone out. If pinning is a must, talk to us first.
- **Same origin as the web app.** There is no separate API host. gzip responses work as before (OkHttp handles them).

## Make it a build setting, not a literal

Read the base URL from a Gradle property or environment variable, the same way as `MAPS_API_KEY` (`google-maps-key.md`). That way the pilot, test and production builds differ only in their build settings:

```kotlin
// app/build.gradle.kts
android {
    buildFeatures { buildConfig = true }
    defaultConfig {
        val apiBaseUrl = (project.findProperty("FWT_API_BASE_URL") as String?)
            ?: System.getenv("FWT_API_BASE_URL")
            ?: error("Set FWT_API_BASE_URL, e.g. https://<FWT_DOMAIN>/api")
        require(apiBaseUrl.startsWith("https://") && !apiBaseUrl.endsWith("/")) {
            "FWT_API_BASE_URL must be https:// with no trailing slash"
        }
        buildConfigField("String", "API_BASE_URL", "\"$apiBaseUrl\"")
    }
}
```

```kotlin
// where the HTTP client is built (Retrofit wants a trailing slash on its base URL)
Retrofit.Builder().baseUrl(BuildConfig.API_BASE_URL + "/")
```

Where to set it:

- **Locally:** `FWT_API_BASE_URL=...` in `~/.gradle/gradle.properties`.
- **CI:** a variable per build flavour or track: pilot, then production.
- Product flavours work too (`productFlavors { create("prod") { buildConfigField(...) } }`), as long as the hostname isn't hard-coded in more than one place.

## At the switch

- The production server starts with its own database. Unless the pilot data is carried over:
  - workers sign in again with their Tally ID and the default password;
  - each phone binds again on its first sign-in;
  - each phone does a fresh snapshot sync.

  We will say which applies before the switch.
- Ship the production build only after we confirm the hostname answers. `https://<FWT_DOMAIN>/health` returns `{"status":"ok", ...}`.
- Events queued on a phone still on the pilot build go to the pilot server. Ask workers to sync before updating the app.

Questions: reply to the owner, who passes them on.
