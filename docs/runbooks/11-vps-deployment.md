# Runbook 11: The client's server (fieldtracker.italianplanters.com)

**Site:** `https://fieldtracker.italianplanters.com/`. The phone app's API base URL is `https://fieldtracker.italianplanters.com/api` (`docs/mobile/note-2026-12-10-api-base-url.md`).
**Who runs it:** the operator, over SSH, as a user who may run commands as `fielddev` (`sudo -n -u fielddev …`). Steps marked **(sudo)** need someone with full sudo: they touch the host's nginx or system files.
**Environment:** `APP_ENV=staging` for now (DEC-84). Production waits for a second hostname (§6.4).

```
Internet ──443/80──► host nginx (not Docker; TLS by Certbot; other sites too: RMCS)
                        │  this site only: proxy to 127.0.0.1:18100     infra/host-nginx/fieldtracker.conf
                        ▼
   rootless Docker, user fielddev, Compose project "field-worker-tracker" (docker-compose.vps.yml)
     web (nginx)  127.0.0.1:18100 ── /api, /health ──►  api (uvicorn)  127.0.0.1:18101
     app files                                          worker (timed jobs)
                                                        migrator (runs once per start: migrations)
                                                        db (PostgreSQL 16 + PostGIS)
                                                        backup (daily, encrypted, to a host folder)
```

Every Docker command below is written in full, as the operator types it:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose ps
```

`fielddev`'s Docker socket is not reachable by other users, so a plain `docker …` shows nothing. Run the Compose commands **from the checkout folder**: Compose reads `.env` there, and `.env` names the file and the project.

---

## 1. What runs where

| | |
|---|---|
| Checkout | `/opt/landscape-sme/modules/field-tracker/field-worker-tracker`, a git checkout of `main`, owned by `fielddev` |
| Settings | `.env` in the checkout (from `.env.vps.example`), owned by `fielddev`, `chmod 600`, never committed |
| Compose | `docker-compose.vps.yml`, project `field-worker-tracker` |
| Services | `db`, `migrator`, `api`, `worker`, `web`, `backup` |
| Ports | `web` on `127.0.0.1:18100` (the host nginx's target), `api` on `127.0.0.1:18101` (checks on the server only). Nothing else is published |
| Volumes | `fieldtracker_dev_db` (database) and `fieldtracker_dev_storage` (uploads, archives). Declared `external`: Compose never creates or deletes them, so even `down -v` keeps the data |
| Backups | `/opt/landscape-sme/modules/field-tracker/backups` (`FWT_BACKUP_DIR`), owned by `fielddev` |
| Host nginx site | the file in `/etc/nginx/sites-enabled/` that serves `fieldtracker.italianplanters.com`; suggested content `infra/host-nginx/fieldtracker.conf` (§8) |

**On every start:**
1. `db` becomes healthy.
2. `migrator` runs `alembic upgrade head` as `fw_migrator`. Then `tools/grant_app_roles.py` gives `fw_app` (and `fw_readonly`, if it exists) their rights on every table. It exits 0.
3. Only then do `api` and `worker` start. A failed migration stops there, and the API is not started on the new version.

`worker` runs the timed jobs (`RUN_SCHEDULER_IN_API=false`). Every service has a health check; the worker's reads a heartbeat it writes every 30 s.

---

## 2. One-time update from the server's first setup (December 2026)

Before this, the server ran the teammate's `docker-compose.dev.yml`:
- the same project, service names, ports and volumes;
- no migration step;
- the database at migration `0034`.

This section moves it to `docker-compose.vps.yml` on `main`, keeping the data. Do it in one sitting, in this order. The site is down for a few minutes during §2.6 only.

### 2.1 Read-only checks

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
stat -c '%U:%G %a' .                     # who owns the checkout (used in §2.3 and §2.4)
git status --short; git log --oneline -1 # the teammate's edits, and the commit the server runs
getent passwd fielddev                   # the last field must be a real shell (/bin/bash), not nologin
loginctl show-user fielddev -p Linger    # Linger=yes: fielddev's Docker starts at boot
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock ps -a --format '{{.Names}}  {{.Image}}  {{.Status}}'
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock volume ls --format '{{.Name}}' | grep fieldtracker_dev
```

**Write down the container names.** §2.6 stops them by name.

The database's name and superuser, as the existing volume has them (no passwords are shown):

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock exec field-worker-tracker-db-1 sh -c 'echo "POSTGRES_USER=$POSTGRES_USER POSTGRES_DB=$POSTGRES_DB"'
```

(If the database container has another name, use the one from the list above here and in §2.2.)

The migration and who owns the tables:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock exec -i field-worker-tracker-db-1 sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT version_num FROM alembic_version;
SELECT tableowner, count(*) FROM pg_tables WHERE schemaname = 'public' GROUP BY 1;
SELECT rolname, rolsuper FROM pg_roles WHERE rolname LIKE 'fw\_%' ORDER BY 1;
SQL
```

What you should see:
- `0034_…` as the migration;
- the tables owned by `fw_migrator` (`spatial_ref_sys` may belong to the superuser);
- the roles `fw_app`, `fw_migrator` and `fw_readonly`.

**Stop and send us the output** if the tables belong to another role and `fw_migrator` is not a superuser (`rolsuper` = `f`). The migrations run as `fw_migrator`, and they would fail on tables it doesn't own.

### 2.2 A backup, before anything changes

The new backup service doesn't run yet, so this one is made by hand. The folder must belong to `fielddev`:

```bash
sudo -n -u fielddev mkdir -p /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch
# If that fails (fielddev may not write in /opt/landscape-sme/modules/field-tracker), (sudo):
#   sudo install -d -o fielddev -g fielddev -m 700 /opt/landscape-sme/modules/field-tracker/backups
```

The database (custom format), copied out of the container:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock exec field-worker-tracker-db-1 sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --compress=6 -f /tmp/before-vps-switch.dump'
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock cp field-worker-tracker-db-1:/tmp/before-vps-switch.dump /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch/db.dump
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock exec field-worker-tracker-db-1 rm /tmp/before-vps-switch.dump
```

The uploaded files:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock run --rm -v fieldtracker_dev_storage:/storage:ro -v /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch:/b postgis/postgis:16-3.5 tar -czf /b/files.tar.gz -C /storage .
```

Check that the dump reads back (it lists its contents), then make both copies owner-only:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock run --rm -v /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch:/b:ro postgis/postgis:16-3.5 pg_restore --list /b/db.dump | head -5
sudo -n -u fielddev chmod 600 /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch/*
```

These copies are **not encrypted**. Delete them once the first encrypted backup and its drill have passed (§2.8).

### 2.3 Save the teammate's edits on a branch

Run as the checkout's owner (§2.1). First, keep their settings file, which holds the passwords:

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
[ -f .env ] && cp -a .env /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch/env.old
git status --short        # their edits, plus untracked infra/init-db.sh and docker-compose.dev.yml
```

Then commit their edits on a local branch:

```bash
git switch -c vps-local-before-2026-12
git add -u
git add infra/init-db.sh docker-compose.dev.yml
git status --short        # check: no .env and no other file with passwords is staged
git commit -m "The server's local changes before docker-compose.vps.yml (runbook 11 §2.3)"
```

- The branch stays on the server, for reference and for the way back (§2.9). Don't push it if `docker-compose.dev.yml` has passwords written in it.
- **Send `infra/init-db.sh` to the developer.** It has no secrets. `main` uses `infra/db/init-roles.sh` for a new, empty volume; anything the teammate's file does beyond that gets folded in. The existing volume never runs either script again.

### 2.4 The checkout on `main`, owned by `fielddev`

The running containers don't need the files, so the site stays up. Still as the checkout's owner:

```bash
git fetch origin
git switch --detach origin/main
git log --oneline -1
```

Then hand the folder to `fielddev`. The deploy script runs as `fielddev`, and it must be able to update the checkout. **(sudo)** Skip this if `fielddev` already owns it:

```bash
sudo chown -R fielddev:fielddev /opt/landscape-sme/modules/field-tracker/field-worker-tracker
```

From now on, run git in this folder as `fielddev`, for example `sudo -n -u fielddev git log --oneline -1`.

### 2.5 The settings file

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev cp .env.vps.example .env
sudo -n -u fielddev chmod 600 .env
sudo -n -H -u fielddev nano .env
```

Fill it from the old settings. They are in `backups/before-vps-switch/env.old`, in the old `docker-compose.dev.yml` on the branch, or in the old containers' settings. To list a container's settings (this shows secrets, so use a private terminal):

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock inspect field-worker-tracker-api-1 --format '{{range .Config.Env}}{{println .}}{{end}}'
```

| In `.env` | Where the value comes from |
|---|---|
| `FWT_DB_NAME`, `POSTGRES_USER` | §2.1 (`POSTGRES_DB`, `POSTGRES_USER`) |
| `POSTGRES_PASSWORD` | the old db container's `POSTGRES_PASSWORD` |
| `FWT_DB_APP_PASSWORD` | the password in the old `DATABASE_URL` (`fw_app:<password>@…`) |
| `FWT_DB_MIGRATOR_PASSWORD` | the password in the old `DATABASE_MIGRATOR_URL`, or the one `infra/init-db.sh` set for `fw_migrator` |
| `JWT_SECRET`, `ARCHIVE_ENCRYPTION_KEY` | the old api container's values. **Reuse them:** a new `JWT_SECRET` signs everyone out, and a new archive key can't open the archives made before |
| `VITE_GOOGLE_MAPS_API_KEY`, `VITE_GOOGLE_MAPS_MAP_ID` | the old web build's values (§2.8 checks the key's referrers) |
| `BACKUP_PASSPHRASE` | **new**: `openssl rand -base64 48`. Store it in the password manager: no backup can be restored without it |
| `FWT_DOMAIN`, `APP_ENV`, `COMPOSE_*`, `FWT_BACKUP_DIR` | keep the example's values |

Check that every required value is set (it prints nothing when all is well):

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose config --quiet
```

### 2.6 Build, migrate, start

Build first, while the old site still runs (5 to 10 minutes):

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose build
```

Stop the old containers **by the names §2.1 listed**. Do this even when they have the same names as the new ones: two databases must never run on one volume. The site is down from here:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock stop <the names from §2.1>
```

Start the new stack. The `migrator` runs the migrations from `0034` to the latest, then `api` and `worker` start:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose up -d
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose ps
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose logs migrator
```

`compose ps` should show `db`, `api`, `worker` and `web` healthy, `backup` running, and `migrator` `exited (0)`. Its log ends with `grant_app_roles: rights checked for fw_app, fw_readonly`.

- **If the migrator fails,** `api` and `worker` don't start. Read its log and go to §2.9.
- **If the old containers had other names** (Compose reports orphans, or `ps -a` still lists them stopped), remove them once the site works. This never removes a volume:

  ```bash
  sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock rm <old names>
  ```

### 2.7 The host nginx (sudo)

Someone with sudo applies `infra/host-nginx/fieldtracker.conf` (§8). It adds:
- the security headers, one copy each, with a CSP that allows Google Maps;
- 12 MB uploads (today a workbook over 1 MB gets `413`);
- the live map's stream, unbuffered with a long read timeout;
- no version in the `Server` header.

1. Find this site's file and keep a copy:

   ```bash
   grep -l "fieldtracker.italianplanters.com" /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf 2>/dev/null
   sudo cp -a /etc/nginx/sites-available/<that file> /root/<that file>.before-fwt
   ```

2. Replace the file's two server blocks for `fieldtracker.italianplanters.com` with the ones in `infra/host-nginx/fieldtracker.conf`.
   - **Keep the lines marked `# managed by Certbot` exactly as the current file has them.**
   - Don't touch any other file or site.
3. Test, and reload only if the test passes:

   ```bash
   sudo nginx -t && sudo systemctl reload nginx
   ```

**The way back:** copy the saved file back, then run `sudo nginx -t && sudo systemctl reload nginx` again.

### 2.8 Check it

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev ./infra/smoke-test.sh
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec api sh -c 'test -w /app/storage && echo storage writable'
```

The smoke test must end with `Smoke test passed.`. Two of its lines are WARN until the first backup: "no backup yet" and "no off-server copy". From a PC, `./infra/smoke-test.sh --http-only https://fieldtracker.italianplanters.com` runs the HTTPS checks.

**Until §2.7 is applied,** the smoke test fails 7 checks: the five security headers, the CSP for Google Maps and 12 MB uploads. The deploy script runs the same test, so every deploy would end "FAILED: the smoke test". To show only those 7 as WARN, add this line to `.env`:

```
SMOKE_HOST_NGINX_PENDING=1
```

- Every other check still fails the run.
- The summary says "Host nginx pending (§2.7)".
- Once §2.7 is done, the summary reminds you to remove the line.

**If storage is not writable** (no `storage writable` line), the volume belongs to another user, for example root from an older setup. Uploads and exports then fail, and since v1.67.0 the `api` and `worker` health checks report it (`compose ps` shows them unhealthy). Give the volume to the user the containers run as:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec -T api id     # uid=10001(fwt) gid=999(fwt)
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock run --rm -v fieldtracker_dev_storage:/storage postgis/postgis:16-3.5 chown -R 10001:999 /storage
```

Use the uid and gid that `id` shows. On the client's server (11 Dec 2026) they were 10001 and 999, and the volume belonged to root.

Then:

1. **The first encrypted backup, and a restore drill:**

   ```bash
   sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup backup.sh
   sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup restore.sh drill
   ```

   When both pass, delete the unencrypted copies from §2.2:

   ```bash
   sudo -n -u fielddev rm -r /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch
   ```

   Keep `env.old` in the password manager first if you want it.
2. **The Google Maps key** (Google Cloud Console → Credentials, the browser key): its website restrictions must include `https://fieldtracker.italianplanters.com/*` (runbook 08). Then open **Live Map** in Chrome and press F12: the Console must show no `RefererNotAllowedMapError` and no `Content Security Policy` errors.
3. **Sign in as the Admin** and open **Settings → System → Scheduled jobs**: the jobs show recent runs.
4. **The live map** updates without reloading the page. That is the event stream through both nginx layers.

### 2.9 If it goes wrong

**Before §2.6's `up`:** nothing has changed for the site. Restart the old containers:

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock start <the names from §2.1>
```

**After the migrations ran:** the old code expects the database at `0034`. Go back to the old stack with the §2.2 copy. The current database is renamed and kept, not deleted:

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose down       # the volumes stay (external)
sudo -n -u fielddev git switch vps-local-before-2026-12
sudo -n -u fielddev cp /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch/env.old .env   # if §2.3 saved one
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose -f docker-compose.dev.yml up -d db
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock cp /opt/landscape-sme/modules/field-tracker/backups/before-vps-switch/db.dump field-worker-tracker-db-1:/tmp/db.dump
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock exec field-worker-tracker-db-1 sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "ALTER DATABASE \"$POSTGRES_DB\" RENAME TO fw_after_switch" -c "CREATE DATABASE \"$POSTGRES_DB\" TEMPLATE template0" && pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error /tmp/db.dump'
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose -f docker-compose.dev.yml up -d
```

Then tell us what failed. When the site works again, drop `fw_after_switch`.

---

## 3. Updating to a new version

**By release only (owner, 22 Dec 2026).** Merges to `main` no longer deploy here: they go to the Render demo (runbook 09). This server gets **tagged releases**, by hand: GitHub Actions › **Release to the client server**, with the client's release notes; the checklist is **runbook 13**. The workflow checks the tag, the notes and CI, then runs the deploy script through the gate (§6). The deploy script:
1. takes a backup (`predeploy/`);
2. checks the commit is on `main` and doesn't go back past a migration;
3. builds and starts; the migrator runs first;
4. waits for the health checks and runs the smoke test;
5. records the result in `.deploy/`.

**The deploy summary** (owner, 16 Dec 2026). After a successful deploy, the workflow (the shared steps in `deploy-server.yml`) asks the gate for `status staging` every 30 seconds until the worker's first scheduler pass after the deploy has finished, for up to 10 minutes. It then adds "Scheduled jobs after the deploy" to the run's summary (Actions › Release to the client server › the run):
- `scheduler_started`: when the worker container started;
- `first_pass`: `done` once a pass has ended after that. If it's still `waiting` after 10 minutes, the run shows a warning, but the deploy isn't failed;
- one line per scheduled job: `ok, last success <time>, <n> successful run(s)`, `FAILED at <time>` (the JOB_FAILURE alert has the details) or `never run`;
- one-off jobs, such as `recalc_paid_days_off_dec89` (DEC-89), also show their **counts**.

The summary has statuses, times and counts only: no names, IDs or error texts. `deploy.sh status` prints the same lines, read in the api container by `backend/tools/job_summary.py`, so you can also see them by hand with the status command below.

**By hand, with the same script:**

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev bash infra/deploy/deploy.sh deploy staging <full commit id on main>
sudo -n -u fielddev bash infra/deploy/deploy.sh status staging
```

**Without the script** (only if it can't run):

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev git fetch origin main
sudo -n -u fielddev git log --oneline HEAD..origin/main                      # what is coming
sudo -n -u fielddev git diff --stat HEAD origin/main -- backend/migrations   # database changes?
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup backup.sh predeploy manual-$(date +%Y%m%d)
sudo -n -u fielddev git rev-parse HEAD > /tmp/fwt-previous-commit
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock image tag field-worker-tracker-backend:current field-worker-tracker-backend:previous
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock image tag field-worker-tracker-web:current field-worker-tracker-web:previous
sudo -n -u fielddev git switch --detach origin/main
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose up -d --build
sudo -n -u fielddev ./infra/smoke-test.sh
```

- The API is down for a few seconds while its container is replaced, plus the time any migrations take.
- When the CHANGELOG says `infra/host-nginx/fieldtracker.conf` changed, apply it as in §2.7 (sudo).
- When it says `infra/deploy/fwt-deploy-gate` changed, install it again (§6.1, sudo).

---

## 4. Rollback

When a deploy fails, the script prints the way back. Nothing is rolled back by itself, so the database is never stepped back without a person deciding.

**A. The release added no migration.** Deploy the previous commit. The deploy summary names it, as does `.deploy/history`:

```bash
sudo -n -u fielddev bash infra/deploy/deploy.sh deploy staging <previous commit>
```

Without the script, use the images kept as `:previous`:

```bash
sudo -n -u fielddev git switch --detach "$(cat /tmp/fwt-previous-commit)"
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock image tag field-worker-tracker-backend:previous field-worker-tracker-backend:current
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock image tag field-worker-tracker-web:previous field-worker-tracker-web:current
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose up -d --no-build
sudo -n -u fielddev ./infra/smoke-test.sh
```

**B. The release added migrations that ran.** The script refuses to go back past them ("lacks N migration(s)"). Choose one, with the owner:
- **Restore the backup taken just before the deploy** (§5.5, the `predeploy/` file the summary names), then do A. Anything entered after that backup is lost.
- **Fix forward:** merge a fix to `main`. This is often the better choice when the problem is small.

---

## 5. Backups

### 5.1 What runs

The `backup` container runs daily at `BACKUP_CRON` (default 02:30, `FWT_TIMEZONE`). Each run:
1. dumps the database (`pg_dump`, custom format) and the uploaded files (`fieldtracker_dev_storage`);
2. encrypts both with gpg (AES-256, `BACKUP_PASSPHRASE`) and checks that the database copy reads back;
3. keeps **14 daily** copies in `<backups>/daily` and, on Sundays, a **weekly** copy (8 kept) in `<backups>/weekly`;
4. copies everything to `BACKUP_REMOTE` when it is set (§5.2);
5. writes `<backups>/status.json`, which the smoke test reads, and records the run in the app's `scheduled_job_runs` as the job `backup` (since v1.82.0): Settings → System and the deploy summary list it, and the Admin dashboard shows **System needs attention** when the last backup failed or none has succeeded for 26 hours. Recording never fails a backup; when the database is down the backup fails anyway and the dashboard shows it late.

`<backups>` is `/opt/landscape-sme/modules/field-tracker/backups`. The container runs as root, which rootless Docker maps to `fielddev`, so the files belong to `fielddev`.

**Before every deploy**, the script also runs `backup.sh predeploy <label>` (`FWT_PREDEPLOY_BACKUP=1`). It writes to `<backups>/predeploy/`, named after the version and commit, and keeps 5.

### 5.2 Off-server copies (optional)

A copy on this server alone is lost with the server. To add one:

1. Write the rclone configuration for the storage to `infra/backup/rclone/rclone.conf` in the checkout. That file is git-ignored. Make it owner-only:

   ```bash
   sudo -n -u fielddev chmod 600 infra/backup/rclone/rclone.conf
   ```

   Example for S3-compatible storage:

   ```ini
   [offsite]
   type = s3
   provider = Other
   endpoint = <provider endpoint URL>
   access_key_id = <key>
   secret_access_key = <secret>
   ```

2. Set `BACKUP_REMOTE=offsite:<bucket>/field-tracker` in `.env`.
3. Restart the backup service and run a backup. The last line must say `remote ok`:

   ```bash
   sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose up -d backup
   sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup backup.sh
   ```

The copies are encrypted before they leave the server.

### 5.3 Day to day

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup backup.sh          # a backup now
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup restore.sh list    # copies and the last status
```

**Owner-only copies.** The folders are 700 and the files 600, so only `fielddev` can read, replace or delete them. Since v1.68.0 `backup.sh` sets this itself. Before that, a backup run through `compose exec` came out 666 in 777 folders. The smoke test fails when anything there is writable by every user. To fix it by hand:

```bash
cd /opt/landscape-sme/modules/field-tracker/backups
sudo -n -u fielddev sh -c 'chmod 600 status.json */*.gpg && chmod 700 daily predeploy weekly'
```

### 5.4 Restore drill (monthly, and after any backup change)

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup restore.sh drill
```

- It restores the newest database copy into a scratch database, prints its row counts next to the live ones, then drops it.
- The live database is not touched.
- Write the date and the result in the operations log.

### 5.5 Restoring for real

The current database is renamed and kept, not deleted. `restore.sh` restores only into an empty database:

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose stop api worker
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup restore.sh list
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "ALTER DATABASE \"$POSTGRES_DB\" RENAME TO fw_db_before_restore"'
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup restore.sh database fwt-db-<date>.dump.gpg
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose up -d
sudo -n -u fielddev ./infra/smoke-test.sh
```

- For a `predeploy/` copy, give its file name; `restore.sh` looks in `daily/`, `weekly/` and `predeploy/`.
- Uploaded files: `restore.sh files fwt-files-<date>.tar.gz.gpg` unpacks into an empty storage volume only.
- When the result is confirmed, drop the old copy:

  ```bash
  sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE fw_db_before_restore"'
  ```

**Never delete the volumes** `fieldtracker_dev_db` or `fieldtracker_dev_storage`. Compose can't, because they are external; `docker volume rm` can.

---

## 6. Deploys from GitHub Actions

**Since 22 Dec 2026 only by release** (runbook 13): the **Release to the client server** workflow, run by hand. The automatic **Deploy staging (automatic)** workflow is off and kept for a future staging subdomain; it never uses this server's secrets (runbook 13, last section).

### 6.1 The gate and the key (once)

GitHub Actions connects as `fielddev` with its own key. The key may run one thing only: the gate. The gate accepts:
- `deploy staging <commit>`;
- `deploy production vX.Y.Z` (unused here, §6.4);
- `status staging|production`.

Anything else is refused and logged (`journalctl -t fwt-deploy-gate`).

1. **Install the gate (sudo).** It is owned by root, so a change in the repository can't widen what the key may do:

   ```bash
   sudo install -o root -g root -m 755 /opt/landscape-sme/modules/field-tracker/field-worker-tracker/infra/deploy/fwt-deploy-gate /usr/local/bin/fwt-deploy-gate
   ```

   **Without sudo** (the client's server, 11 Dec 2026), use a copy outside the checkout instead. Deploys never update it, so a merged change can't widen the key:
   - **The copy:** `/opt/landscape-sme/modules/field-tracker/deploy-gate/fwt-deploy-gate`, owned by `fielddev`, mode 500, in a 700 folder.
   - **The key line points there:** `command="/opt/landscape-sme/modules/field-tracker/deploy-gate/fwt-deploy-gate",restrict ...`.
   - **Weaker than root:** `fielddev` itself could edit it.
   - **When someone has sudo:** install it in `/usr/local/bin` as above and change the key line's path.
   - **When the gate changes in the repository** (the CHANGELOG says so), copy it again. Compare the two files' `sha256sum` first.

   ```bash
   G=/opt/landscape-sme/modules/field-tracker/deploy-gate
   sudo -n -u fielddev sh -c "umask 077 && mkdir -p $G && cp infra/deploy/fwt-deploy-gate $G/ && chmod 500 $G/fwt-deploy-gate"
   ```

2. **Make the key**, on any PC, with no passphrase (Actions can't type one):

   ```bash
   ssh-keygen -t ed25519 -N "" -C "github-actions-deploy" -f gha_deploy
   ```

3. **Put it on `fielddev`, behind the gate.** Paste the line that `gha_deploy.pub` prints, prefixed with `command="/usr/local/bin/fwt-deploy-gate",restrict `:

   ```bash
   sudo -n -H -u fielddev sh -c 'umask 077; mkdir -p ~/.ssh; cat >> ~/.ssh/authorized_keys'
   command="/usr/local/bin/fwt-deploy-gate",restrict ssh-ed25519 AAAA... github-actions-deploy
   ```

   Then press Ctrl-D.
   - `restrict` turns off forwarding and the terminal.
   - `command=` runs the gate whatever the client asks.
   - Paste the private key `gha_deploy` into the `DEPLOY_SSH_KEY` secret (§6.2), then delete both files from the PC.
4. **SSH must let `fielddev` in.** Its shell must be a real one (§2.1). If `sshd_config` has `AllowUsers` or `AllowGroups`, add `fielddev` there **(sudo)**, then `sudo sshd -t && sudo systemctl reload ssh`.

   If `fielddev` must not log in over SSH, use a separate user instead:
   - put the key on that user;
   - give it exactly this sudo rule. The gate then uses `sudo -n -u fielddev` by itself:

   ```
   <user> ALL=(fielddev) NOPASSWD: /usr/bin/bash /opt/landscape-sme/modules/field-tracker/field-worker-tracker/infra/deploy/deploy.sh *
   ```

5. **The server's host key**, for `DEPLOY_KNOWN_HOSTS`. On a PC:

   ```bash
   ssh-keyscan -t ed25519 <server address>
   ```

   On Windows, use Git Bash's `ssh-keyscan`: the Windows one can't agree a key exchange with this server ("unsupported KEX method").

   Compare its fingerprint with the one the server shows:

   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
   ```

6. **Test from a PC:**

   ```bash
   ssh -i gha_deploy fielddev@<server address> "status staging"   # running_commit=...
   ssh -i gha_deploy fielddev@<server address> "ls"               # refused by the gate
   ```

### 6.2 GitHub: secrets

Repository **Settings → Secrets and variables → Actions**:

| Secret | Value |
|---|---|
| `DEPLOY_HOST` | the server's address |
| `DEPLOY_USER` | `fielddev` (or the separate user of §6.1 step 4) |
| `DEPLOY_SSH_KEY` | the private key from §6.1 (the whole text) |
| `DEPLOY_KNOWN_HOSTS` | the `ssh-keyscan` line from §6.1 |
| `DEPLOY_PORT` | only if SSH is not on port 22 |

- These secrets are in the GitHub **environment `staging`** (the name of this server's stack), which the release workflow uses. Until `DEPLOY_HOST` is set there, the deploy only notes that it isn't set up.
- **Merges to `main` don't deploy here** (since 22 Dec 2026). Only *Release to the client server* does, by hand. Don't copy these secrets to the `staging-subdomain` environment.
- The repository is public, so its Actions logs are public too. They show versions, the hostname and the smoke test, nothing secret. The full log stays on the server, in `.deploy/logs/`.

### 6.3 On the server, by hand

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev bash infra/deploy/deploy.sh status staging
sudo -n -u fielddev bash infra/deploy/deploy.sh deploy staging <full commit id on main>
sudo -n -u fielddev cat .deploy/history     # every deploy: time, target, version, result
```

- The script refuses a checkout with local changes. It leaves the checkout on the deployed commit (a detached `HEAD`).
- Don't use `git pull` here.

### 6.4 Production: later

This server is staging (`APP_ENV=staging`, DEC-84) until a second hostname carries production. Until then:
- The **Deploy production** workflow stops at once and tags nothing. It runs only when the repository variable `FWT_PRODUCTION_DEPLOYS` is `on`.
- The production pieces stay in the repository for that day: `docker-compose.prod.yml`, `.env.production.example`, `infra/edge/`, and the release flow in the script and the workflow. The runbook for that layout (Caddy edge proxy, `/srv/fwt`) is this file at v1.61.0, in git history.

**Settings › Clear Database stays on with `APP_ENV=staging`** (DEC-81). Before real client data is kept here, decide with the owner:
- either move production to its own hostname now;
- or switch this server to `APP_ENV=production`. Then Clear Database is off, and the deploy script and gate must treat this folder as production.

---

## 7. Day to day

### 7.1 Logs and state

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose ps
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose logs -f --tail=200 api       # also worker, web, db, backup, migrator
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock stats --no-stream
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock system df
curl -s http://127.0.0.1:18101/health/ready    # the API directly, on the server
```

- Logs are rotated at 20 MB × 5 files per container.
- PostgreSQL logs every query slower than 2 seconds.
- In the app, **Settings → System** shows the scheduled jobs and their errors.

### 7.2 Emergency: the only Admin is locked out

```bash
cd /opt/landscape-sme/modules/field-tracker/field-worker-tracker
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec api python tools/admin_account.py reset              # type a new password
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec api python tools/admin_account.py reset --generate   # or a random one, shown once
```

The reset:
- sets the password and unlocks the account;
- signs out its sessions;
- makes the Admin choose a new password at the next sign-in;
- writes an `ADMIN_EMERGENCY_RESET` audit entry, without the password.

### 7.3 Changing a secret

| Secret | How |
|---|---|
| `JWT_SECRET` | Edit `.env`, then `compose up -d`. Everyone signs in again |
| `ARCHIVE_ENCRYPTION_KEY` | Move the old value into `ARCHIVE_ENCRYPTION_PREVIOUS_KEYS` (JSON list, newest first), set the new one, `compose up -d`, then **Verify** the archives (runbook 10). Never just replace it |
| `BACKUP_PASSPHRASE` | Edit `.env`, then `compose up -d backup`. Keep the old passphrase for 8 weeks: the older copies need it |
| Database passwords | `compose exec db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "ALTER ROLE fw_app PASSWORD '"'"'<new>'"'"'"'` (`fw_migrator` the same way), update `.env`, then `compose up -d` |

(`compose …` here means the full `sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose …`, from the checkout folder.)

---

## 8. The host nginx site

`infra/host-nginx/fieldtracker.conf` is the suggested content of this hostname's site file on the host's nginx. The host's nginx also serves other live sites (RMCS). The rules:

- Change only the two server blocks for `fieldtracker.italianplanters.com`. Never change `nginx.conf`, `conf.d/` or another site's file.
- Keep the `# managed by Certbot` lines as Certbot wrote them. `certbot renew` keeps working as before.
- **Always run `sudo nginx -t` before `sudo systemctl reload nginx`.** A failed test reloads nothing, and every site keeps running on the old configuration.
- Keep a copy of the file before each change (§2.7).

**What it does,** all inside this site's server blocks:

| Item | Setting | Why |
|---|---|---|
| Upload size | `client_max_body_size 12m` | workbooks of up to 10 MB (nginx's default is 1 MB) |
| Live map stream (`/api/v1/live/stream`) | `proxy_buffering off`, `proxy_read_timeout 1h`, no gzip | events arrive at once |
| Other requests | `proxy_read_timeout 300s` | month-end reports and payroll drafts |
| Security headers | HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and the CSP of `infra/edge` (Google Maps allowed) | the API's own copies are hidden first (`proxy_hide_header`), so each header appears once |
| Search engines | `X-Robots-Tag: noindex, nofollow` | keeps the sign-in page out of search results |
| `Server` header | `server_tokens off` | no nginx version shown |
| Proxy headers | `X-Forwarded-For`, `X-Forwarded-Proto https` | the app sees the real client address (audit log, sign-in limits) and knows the site is HTTPS |

The smoke test checks the result from outside: the headers, one copy each; an 11 MB upload reaching the API; the redirect to HTTPS.

---

## 9. Rootless Docker notes

- **Boot:** `fielddev`'s Docker starts at boot only with lingering on (`loginctl show-user fielddev -p Linger` → `yes`). Then the containers come back by themselves (`restart: unless-stopped`).
- **Ports:** only ports 1024 and up, bound to `127.0.0.1`. The host's nginx is the only way in from outside.
- **Client addresses:** rootless Docker's port forwarding hides the client's address from the containers. The host nginx sends it in `X-Forwarded-For`, and the web container trusts that header from private addresses only (`web/nginx.conf`). The published port listens on `127.0.0.1`, so nothing outside the server can fake it.
- **No CPU or memory limits** in `docker-compose.vps.yml`:
  - rootless Docker applies them only when systemd delegates the cgroup controllers to `fielddev`;
  - a limit it can't apply stops the container from starting.

  If limits are wanted later, check `cat /sys/fs/cgroup/user.slice/user-1002.slice/cgroup.controllers` first (it must list `cpu` and `memory`).
- **File ownership:** a container's root is `fielddev` on the host (the backup files). The app's own user (uid 10001 in the image) maps to one of `fielddev`'s sub-ids. That is why the storage check in §2.8 runs inside the container.

---

## 10. What was tested

**In CI** (`bash infra/deploy/check.sh`, job "Deploy files"):
- script syntax;
- the gate: allowed and refused requests;
- the deploy script against a stand-in GitHub, covering:
  - a staging deploy with a backup first;
  - a failed backup, which changes nothing;
  - going back past a migration, which is refused;
  - production's release checks;
- `docker-compose.vps.yml` with `.env.vps.example`:
  - the project, ports and external volumes;
  - the migrator before `api` and `worker`;
  - a health check on every service;
  - no resource limits;
- `nginx -t` on the host site file (with stand-in Certbot files) and on the web container's file;
- the host site's limits, the stream location, headers only at server level, and the same CSP as the edge proxy;
- the `api` and `worker` health checks are `fw.healthcheck` (storage writable, v1.67.0);
- the smoke test's `SMOKE_HOST_NGINX_PENDING` against a stand-in site (`test-smoke.sh`): without it the 7 host nginx checks fail; with it they are WARN while any other failure still fails; a reminder once they pass.

**On a PC, the whole stack** (10 Dec 2026):
- started under another project name, with stand-in volumes named like the server's;
- the backend image built from its Dockerfile. The web image used the Dockerfile's final stage with the app built on the PC, because the npm registry wasn't reachable from Docker there;
- a database at `0034` migrated to the latest by the `migrator` on `up`;
- `fw_app`'s and `fw_readonly`'s rights removed first, and given back by the grants tool;
- every service healthy;
- the host site file run as a real nginx in front, on a self-signed certificate;
- the full smoke test;
- a daily backup, a labelled pre-deploy backup, and a restore drill.
  - That database was small. **Every backup over 64 KB failed** until v1.67.0, which was found on the server.
  - **Since v1.67.0:** a 1.6 MB copy of the test database, backed up and drilled with the backup image. A truncated copy and a wrong passphrase are refused.
- the storage health check in the backend image, as uid 10001: on a volume owned by root it fails with the reason; after the `chown` it passes.

**On the server before the switch** (`--http-only`, 10 Dec 2026):
- the site and the API answer;
- `/health` returned the app page, because the old web container didn't pass it to the API;
- no security headers;
- an 11 MB upload got `413`;
- the `Server` header showed the nginx version.

§2 fixes all four.

**Not tested yet:** the switch on the server itself, and a deploy over SSH. Do the first deploy with **Run workflow** on the deploy workflow, after §2. (Done in December 2026; since 22 Dec deploys go through *Release to the client server*, runbook 13.)
