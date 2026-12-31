# Runbook 09: Render setup and the Blueprint (`render.yaml`)

The current Render deployment (owner, 25 Nov 2026):

| Part | Render service | URL | Plan |
|---|---|---|---|
| Web dashboard (static site) | `field-worker-tracker-1` | its `onrender.com` URL | static |
| Backend API (Docker web service) | `field-worker-tracker-2` | `https://field-worker-tracker-2.onrender.com` | **free** |

**What Render is for (owner, 22 Dec 2026): our internal test environment, demo data only.**
- **Every merge to `main` deploys here.** Render deploys main by itself (the services' auto-deploy; set it to *After CI checks pass* so a red main isn't deployed). The **Render demo check** workflow (after each merge and every 20 minutes) checks that the demo runs main's version, the database answers and the site's `/api` rewrite works, and warns if `APP_ENV` isn't `staging`. **It never waits for the deploy:** its run is one of the commit's checks, which Render waits for. For the first 60 minutes after a merge it only reports ("deploy pending"); after that a demo still behind main, or a broken site, fails it.
- Releases are checked here before they go to the client (runbook 13 step 2).
- **The client's server** (runbook 11) gets tagged releases only, by hand (runbook 13).
- **Never import real client data here.** Refresh the demo data as in section 9.
- `APP_ENV` is `staging`, so Settings › Clear Database stays on. It is off only in production.

`render.yaml` at the repository root describes this setup as a Blueprint. Nothing in the repository calls Render.

**The Blueprint is for new environments** (a fresh staging, or a second deployment). The owner does **not** apply it to the two existing services; those are set by hand (section 2). The client's server is set up by runbook 11.

## 1. What `render.yaml` contains
- **Static site `field-worker-tracker-1`:**
  - build: `npm install -g pnpm@12.16.1 && cd web && pnpm install --frozen-lockfile && pnpm run build`, the same steps as CI;
  - Node 22 for that build, from `.node-version` at the repository root. Vite 6's React plugin needs Node 20.19+ or 22.12+ (ADR-035). If the build log shows another version, set the variable `NODE_VERSION` to `22` on the static site;
  - publish directory `web/dist`;
  - two rewrites, `/api/*` → `https://field-worker-tracker-2.onrender.com/api/*`, then `/*` → `/index.html` (section 4);
  - variables `VITE_GOOGLE_MAPS_API_KEY` and `VITE_GOOGLE_MAPS_MAP_ID`;
  - six security headers on `/*` (audit 2026-12-01 M7), the same values as the VPS edge proxy (`infra/edge/sites/fwt-app.conf`): `Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`. The API sends its own headers on its responses.
- **Docker web service `field-worker-tracker-2`:**
  - built from `backend/Dockerfile` with context `backend`, on `plan: free`, with health check `/health/liveness`;
  - start command `python tools/render_start.py` (`backend/tools/render_start.py`): it migrates first, because the free plan has no pre-deploy command (section 5), then starts uvicorn;
  - it's a Python file, not `sh -c "alembic upgrade head && uvicorn ..."`: Render ran that form without a shell, alembic got the `&&` as arguments, and every deploy failed (30 Dec 2026);
  - the paid-plan `preDeployCommand` is kept as a comment.
- **Variables:** every one is `sync: false` with no value. Render asks for each value when the Blueprint is created and never reads one from the file. Never put a value in `render.yaml`.
- **Not included:** push, email, MapTiler or Nominatim (DEC-62, DEC-64, ADR-033), and `VITE_API_URL` (section 4).

## 2. The existing services: set by hand
Apply these once in the Render dashboard. Nothing here needs the Blueprint.

**Backend `field-worker-tracker-2`: migrations on every deploy (free plan)**
1. Render → `field-worker-tracker-2` → **Settings → Build & Deploy → Docker Command**.
2. Set it to exactly this (no quotes, no `sh -c`, no `&&`):
   ```sh
   python tools/render_start.py
   ```
   - The script runs in the image's `/app` folder, which holds `alembic.ini` and `migrations/`.
   - **Without it** the image's own start runs uvicorn only and never migrates: the demo stayed on migration 0035 from 10 to 30 Dec 2026, and every sign-in failed with a 500.
3. Save. Render redeploys. In the logs, the start must show `render_start: migrating`, the `alembic.runtime.migration` lines, then `render_start: starting the API` and uvicorn.
   - The *Render demo check* reports the database's migration beside the code's (`/health/ready`) and fails when they differ.
4. **If you move to a paid plan later:**
   - put `alembic upgrade head` in **Pre-Deploy Command**;
   - clear the Docker Command to use the Dockerfile's CMD.

   The pre-deploy command is better: if it fails, the old version keeps serving.
5. **Set `APP_ENV` = `staging`** (Environment): Render is the staging / demo site. **Add `RUN_SCHEDULER_IN_API` = `true`** (Environment). Without it the timed jobs never run on Render (section 8).
6. **Delete leftover variables**, none of which is read any more: `PUSH_BACKEND`, `FCM_CREDENTIALS`, `EMAIL_BACKEND`, `SMTP_HOST`, `SMTP_PORT`, `MAP_STYLE_STREETS_URL`, `MAP_STYLE_SATELLITE_URL`, `MAP_API_KEY`.

**Static site `field-worker-tracker-1`**
1. **Settings → Redirects/Rewrites.** Two rules, in this order (section 4):

   | # | Source | Destination | Action |
   |---|---|---|---|
   | 1 | `/api/*` | `https://field-worker-tracker-2.onrender.com/api/*` | Rewrite |
   | 2 | `/*` | `/index.html` | Rewrite |

2. **Environment:**
   - set `VITE_GOOGLE_MAPS_API_KEY` and `VITE_GOOGLE_MAPS_MAP_ID` (runbook 08);
   - delete `VITE_API_URL` if it is set, along with any `VITE_MAP_*` or MapTiler key;
   - then **Manual Deploy → Clear build cache & deploy**.
3. **Build command and publish directory:** compare them with section 1. They only need to produce `web/dist` with the same steps.
4. **Settings → Headers** (audit 2026-12-01 M7, v1.62.0). Add six rules, each with **Path** `/*`, copying name and value from the `headers:` list in `render.yaml`:
   - `Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`;
   - `Content-Security-Policy`, copied exactly (one line). It allows `connect-src 'self'` and Google Maps only, so the site must call the API through the `/api/*` rewrite: **`VITE_API_URL` must not be set** (step 2), or every API call is blocked.

   Save, then open the site in a private window: sign in, open Live Map and a worksite map. In the browser's developer tools, the Console must show no `Content-Security-Policy` errors, and the page response (Network → the document) must list the six headers. If the map stays blank, check the CSP was copied whole.

## 3. A new environment from the Blueprint
1. **Edit `render.yaml` on a branch first.** Rename both services, for example `fwt-staging-web` and `fwt-staging-api`, and point the `/api/*` rewrite at the new backend's URL (`https://<new-api-name>.onrender.com/api/*`). If the names still match the existing services, Render would take those services over instead of creating new ones.
2. Render → **New → Blueprint** → this repository and that branch.
3. **Read the preview.** It must say *create* for both services, not *update*. Enter each `sync: false` value when asked.
4. Create the database separately, and set `DATABASE_URL` and `DATABASE_MIGRATOR_URL` to it.
5. The first start runs every migration on the empty database. Then sign in as `ADMIN001` (runbook 05).

## 4. Why the rewrite order matters
**The first matching rule wins**, and `/*` also matches `/api/...`. If the catch-all came first, every API call would get `index.html` (status 200, HTML instead of JSON). Sign-in and data loading would fail with JSON parse errors, while the page itself still loads.

Because of rule 1, the browser calls its own origin (`/api/...`), and Render forwards the call to the backend:
- the web build needs **no `VITE_API_URL`** (the app treats it as an optional prefix; leave it unset);
- CORS doesn't come into play for the dashboard.

(`web/vercel.json` held the same rules for Vercel. Vercel isn't used, so it was deleted on 25 Nov 2026.)

## 5. Environment variables and redeploys
- **`VITE_` variables** are written into the built files at build time.
  - After changing one, run **Manual Deploy → Clear build cache & deploy** on the static site; a restart isn't enough.
  - Keys, restrictions and quotas are in runbook 08.
- **Backend variables** apply on the next deploy or restart.
- **Migrations run on every start (free plan).** A start with nothing new to migrate is a quick no-op.
  - If a migration fails, uvicorn never starts and the deploy fails.
  - Free instances also start after sleeping, so a broken migration shows up on the next wake-up too.
  - Migrations are written to be additive.

## 6. If a deploy fails
1. Render → `field-worker-tracker-2` → **Logs**. Find the start output: an Alembic traceback means the migration failed.
2. **See where the database is.** `/health/ready` on the API shows `migration` (the database's) and `migration_head` (the code's). For more, the free plan has no Render shell, so run these locally from `backend/`:
   ```sh
   uv run alembic current        # revision the database is at
   uv run alembic heads          # revision the code expects
   uv run alembic history -r -3:head
   ```
   Point them at the Render database with its **external** connection string, set as **both** `DATABASE_MIGRATOR_URL` and `DATABASE_URL` in that shell session only, never in a file. Setting both matters: alembic prefers `DATABASE_MIGRATOR_URL`, and the repo-root `.env` sets it to your local database, so an `unset` sends alembic there (30 Dec 2026). On a paid plan, use **Shell** on the service instead.
3. **`current` is behind `heads`:** the migration failed partway or didn't run. Fix the cause shown in the log (for example a missing permission for the migrator role, or data that breaks a new constraint), then redeploy.
4. **`current` equals `heads` but the app fails:** the migration isn't the problem. Check the uvicorn part of the log and the environment variables.
5. Don't run `alembic downgrade` on the hosted database without the owner's go-ahead (runbook 01 §4).
6. **The demo is behind main but no deploy failed:** Render deploys a commit only once all its GitHub checks have passed ("After CI Checks Pass"). A failed check on main's latest commit (the *E2E* run on 22 Dec) means Render skips it; the *Render demo check* names the failed checks. Re-run the failed check from its run page (**Re-run failed jobs**), or deploy anyway: Render → `field-worker-tracker-2` → **Manual Deploy → Deploy latest commit**.

## 7. Not in the Blueprint
- **The database:** managed separately, and referenced through `DATABASE_URL`.
- **The background worker** (`python -m fw.worker` in docker-compose): not needed on Render, because the API runs the jobs (section 8). A paid plan may add it as a `type: worker` service instead; then set `RUN_SCHEDULER_IN_API` to `false` (or leave it: the lock keeps one runner).
- **Local file storage** (`LOCAL_STORAGE_PATH` for generated reports and archives) is on the instance's disk. On Render's free plan that disk is wiped on every deploy and restart; a persistent disk needs a paid plan.

## 8. Scheduled jobs on Render (`RUN_SCHEDULER_IN_API`)
The timed jobs normally run in the separate worker process (`python -m fw.worker`): future-dated profile changes, no-activity and silent-phone alerts, day close, pending visits, the Base Planner roster fill, document expiry, retention clean-up and the yearly archive. Render's free plan runs only the API, so:

- **`RUN_SCHEDULER_IN_API=true`** (set by `render.yaml`) makes the API process run the same scheduler, every 60 seconds.
- **One runner at a time.** Every runner takes a PostgreSQL advisory lock before a pass. A second API instance, a worker container, or the Admin button simply skips while another pass is running.
- **Catch-up on wake.** A free instance sleeps after about 15 minutes without requests and wakes on the next one. Each job's last successful run is stored in the database (`scheduled_job_runs`), so the first pass after waking runs what was missed:
  - day close and pending visits for **every missed site day**, oldest first, at most 31 days back;
  - the other daily jobs once;
  - the alerts if 15 minutes have passed.
- **While the instance sleeps nothing runs.** Day close for yesterday happens at the first request of the morning, not at midnight. That is fine for attendance (the data is the same), but the no-activity alert can only fire while the instance is awake. A paid plan without sleeping, or an outside uptime ping, avoids this.
- **Check it:** Settings → System → **Scheduled jobs** shows each job's last success, the last day done and what is due. **Run due jobs now** runs what is due at once (Admin; refused while a pass is running).
- **The client's server** (runbook 11) keeps the separate worker container and leaves `RUN_SCHEDULER_IN_API` false. With `uvicorn --workers 3` each worker process would start a scheduler; the lock keeps them to one at a time, but the worker container is the cleaner setup.

## 9. Refresh the demo data (Neon)

**Demo data only:** the mock people in `tools/demo_data/`. **Never import real client data into Render or Neon.** The client's data lives only on the client's server (runbook 11).

### 9.1 The workflow (owner, 31 Dec 2026)
**Actions › Refresh Render demo › Run workflow**, branch `main`, type `REFRESH`. It takes about 15 minutes.
- **What you get:** exactly the E2E run's data (`.github/actions/demo-stack`, shared by both workflows):
  - the demo workbook (34 mock employees);
  - activity from the first day of last month to yesterday, with no payroll run;
  - **ADMIN001** and the engineer **2901**, superintendent **2801** and supervisor **2701** sign in with `RENDER_DEMO_ADMIN_PASSWORD`, with no forced change;
  - workers sign in on the phone with `RENDER_DEMO_DEFAULT_PASSWORD`, which is also the company default, and must change it.
- **How:** the data is built on the runner, then copied to Neon **in one transaction** (`tools/render_demo/wipe_public.sql`, then the dump). Either all of it is replaced or nothing is. The generator over the internet would take hours.
  - PostGIS stays as it is.
  - Every sign-in session is cleared, so everyone signs in again.
  - Uploaded files on Render's disk aren't touched; the demo data has none.
- **It refuses** unless:
  - the input is `REFRESH`;
  - `https://field-worker-tracker-2.onrender.com` answers `environment: staging`;
  - the demo runs the same migration head as `main`. Wait for a deploy to finish first;
  - the database secret is a Neon host (`*.neon.tech`). The client's server never uses Neon.
- **Afterwards:** the run's summary shows the migration, the Admin sign-in check and the employee count.

**Setting it up (once; the passwords never go through chat):**
1. GitHub › the repository › **Settings › Environments › New environment**, named `render-demo`.
   - Optional: under *Deployment protection rules*, add yourself as a required reviewer, so every run waits for your click.
2. In `render-demo`, under **Environment secrets › Add secret**, add three:

   | Secret | Value |
   |---|---|
   | `RENDER_DEMO_DATABASE_URL` | Copy it from Render › `field-worker-tracker-2` › **Environment** › `DATABASE_URL` (the same role the API uses). The `-pooler` host is fine: the workflow uses the direct one. |
   | `RENDER_DEMO_ADMIN_PASSWORD` | A password you choose, for ADMIN001 and the three role users (at least 8 characters; the site is public, so use 16 or more). |
   | `RENDER_DEMO_DEFAULT_PASSWORD` | A different one: the company default and the workers' phone password. |
3. **After rotating the Neon password:** update `RENDER_DEMO_DATABASE_URL` too.

### 9.2 By hand (if the workflow can't be used)
1. **Clear.** Sign in as the Admin on the Render site, then **Settings → Clear Database**.
   - It is on here (`APP_ENV=staging`); it is off only in production.
   - It leaves `ADMIN001` and the default settings.
2. **Default password and import.**
   - Set the company default password: Settings → Passwords.
   - Imports → upload `tools/demo_data/FieldWorkerTracker_Demo_Import.xlsx`.
   - Check the preview (0 errors), then commit (runbook 07 §3).
3. **Pause the timed jobs.** The API runs them itself (section 8). Render → `field-worker-tracker-2` → **Settings → Suspend service**. The generator doesn't need the API: it writes to the database directly.
4. **Run the activity generator from your PC**, in Git Bash, against Neon.
   - Use the **app role's** connection string from Neon, written as `postgresql+asyncpg://…?ssl=require`.
   - Put it in this shell session only, never in a file.
   - The generator refuses any database that isn't on your PC, unless `APP_ENV=staging` and `--remote-staging <Neon host>` name it on purpose.
   - The two keys below are throwaway values: the generator needs them only to start, because staging refuses development keys.

   ```bash
   export APP_ENV=staging
   export DATABASE_URL='postgresql+asyncpg://<app role>:<password>@<host>.neon.tech/<db>?ssl=require'
   export JWT_SECRET=$(openssl rand -base64 48) ARCHIVE_ENCRYPTION_KEY=$(openssl rand -base64 48)
   uv run --directory backend python ../tools/seed_demo_activity.py --remote-staging <host>.neon.tech --dry-run
   uv run --directory backend python ../tools/seed_demo_activity.py --remote-staging <host>.neon.tech --from 2026-11-25
   ```

   - Every query crosses the internet, so this is much slower than on a local database. Use a short range (two or three weeks) for a demo.
   - The options are in runbook 07 §4.
5. **Resume the service** (Render → Resume). Check that Settings → System → Scheduled jobs shows the jobs running.

After step 5, close the Git Bash window, so the connection string and keys go with it.
