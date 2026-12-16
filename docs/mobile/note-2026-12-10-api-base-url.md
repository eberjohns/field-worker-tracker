# Note for the mobile team: the API base URL (10 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**No contract change.** Endpoints, payloads and errors stay as in `sync-contract.md` 1.5.0. This note gives the real hostname that the note of 2 Dec (`note-2026-12-02-production-base-url.md`) left as `<FWT_DOMAIN>`.

## The address

| | Value |
|---|---|
| `FWT_API_BASE_URL` | **`https://fieldtracker.italianplanters.com/api`**, no trailing slash |
| Full endpoint URLs | base URL + the contract path without its `/api` prefix, e.g. `https://fieldtracker.italianplanters.com/api` + `/v1/mobile/auth/login` |
| Health check | `https://fieldtracker.italianplanters.com/health` returns `{"status":"ok", ...}` |

- **One URL for now, used as staging.** This is the client's server (DEC-84). For now it runs as **staging**: every merge to main deploys there. Production will get a second hostname later; we will send it in a new note. Keep the base URL a build setting, as the note of 2 Dec shows, so that switch is a build change only.
- **HTTPS only, Let's Encrypt.** Plain HTTP gets a redirect, which a POST must not follow. The certificate is from Let's Encrypt (Certbot on the server), which Android trusts by default, and it renews by itself. **Don't pin it.**
- **Same origin as the web app.** The same nginx serves the web app at `https://fieldtracker.italianplanters.com/`. There is no separate API host.
- **gzip works as before** (OkHttp handles it).
- **Its own data.** The data on this server is not the Render pilot's. Workers sign in with the accounts made on this server, and each phone binds again and does a fresh snapshot sync on its first sign-in here.

Questions: reply to the owner, who passes them on.
