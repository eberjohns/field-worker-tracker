# Runbook 12: A server of our own, with an edge proxy (not in use)

> **Not in use (DEC-84, 10 Dec 2026).** The client's server is set up differently: host nginx, rootless Docker as `fielddev`, one stack run as staging. Its runbook is [runbook 11](11-vps-deployment.md).
>
> This runbook is the layout kept for later, when production gets a second hostname or a server of its own. It is runbook 11 as it was at v1.62.0 (DEC-82, with #81's edge proxy note), with section numbers unchanged. It uses:
> - `docker-compose.prod.yml`, `.env.production.example` and `.env.staging.example`;
> - the Caddy edge proxy (`infra/edge/`) and the server files in `infra/server/`;
> - folders `/srv/fwt` and `/srv/fwt-staging`, and a `fwt-deploy` user.
>
> **Before using it**, check what DEC-84 changed in the shared scripts:
> - `infra/deploy/fwt-deploy-gate` now runs the deploy as `fielddev` and expects staging in `/opt/landscape-sme/...`. On such a server, set `FWT_RUN_AS`, `FWT_STAGING_DIR` and `FWT_PRODUCTION_DIR` in the key's `command=`, for example:
>
>   ```
>   command="FWT_RUN_AS=fwt-deploy FWT_STAGING_DIR=/srv/fwt-staging /usr/local/bin/fwt-deploy-gate",restrict ssh-ed25519 ...
>   ```
>
> - `infra/deploy/deploy.sh` now expects staging in that `/opt` folder, as project `field-worker-tracker`.
>   - Set `FWT_STAGING_DIR=/srv/fwt-staging` and `FWT_STAGING_PROJECT=fwt-staging` in the same `command=`.
>   - The gate passes them on when the key's user runs the deploy itself (`FWT_RUN_AS` is that user). `sudo` would drop them.
> - The **Deploy production** workflow runs only when the repository variable `FWT_PRODUCTION_DEPLOYS` is `on`.

**Server:** Contabo, Ubuntu 24.04, Docker and Compose installed, 6 vCPU / 12 GB / 200 GB, shared with future modules.
**Who runs it:** the operator, over SSH. Every command below runs on the server unless it says otherwise.
**What you get:**

```
Internet ──443/80──► edge proxy (Caddy, /srv/edge)   one per server: HTTPS for every module
                        │  Docker network "edge"
                        ▼
                     fwt-web (nginx)  ── /api, /health ──►  api (uvicorn, 3 workers)
                     static web app                          worker (timed jobs)
                                                             db (PostgreSQL 16 + PostGIS)
                                                             backup (daily, encrypted)
                     project "fwt", network fwt_internal: no ports on the host
```

- Web app: `https://<FWT_DOMAIN>/`. API, which is also the phone app's base URL: `https://<FWT_DOMAIN>/api`.
- **Staging** runs on the same server as a second stack (`/srv/fwt-staging`, `staging.<domain>`, demo data only). GitHub Actions deploys every merge to main there and promotes releases to production: section 17. Render + Neon (runbook 09) is a separate **staging / demo** site, demo data only.
- Files in the repository:
  - `docker-compose.prod.yml`, `.env.production.example`, `.env.staging.example`;
  - `infra/edge/` (the shared proxy), `infra/backup/`, `infra/db/`, `infra/server/`;
  - `infra/smoke-test.sh`, `infra/deploy/` (the deploy script and the SSH gate);
  - `.github/workflows/deploy-staging.yml`, `.github/workflows/deploy-production.yml`;
  - `backend/tools/admin_account.py`.

---

## Information we need from the client

Collect these before starting. Items 1 to 5 block the first deploy.

- [ ] **1. Hostname.** The hostname for the tracker, for example `tracker.<their domain>`, and who manages DNS for the domain. They create an **A record** for it pointing at the server's IPv4 address. If the server has IPv6, they also create an **AAAA record** for its IPv6 address.
- [ ] **2. Server access.** The server's IP address and the first root login. Contabo sends the root password by email. After step 1 only key logins remain.
- [ ] **3. Certificate email.** An email address for certificate notices from Let's Encrypt. Use an address someone reads.
- [ ] **4. Password manager.** Where the secrets are kept (a password manager), and who besides the operator can open it. The backup passphrase and the archive key must survive the loss of the server.
- [ ] **5. Off-server backups.** Where off-server backups go: the provider (any S3-compatible storage, for example the same provider's Object Storage, Backblaze B2 or Wasabi, or an SFTP server), the bucket or folder, and the access keys. Or a written decision to keep local copies only (not recommended: a lost server loses them too).
- [ ] **6. Google Maps.** Access to the Google Cloud project that holds the Maps browser key, so it can be restricted to the new hostname (step 8). Or a new key and Map ID for production.
- [ ] **7. Country and time zone.** `DEPLOYMENT_COUNTRY` (AE or SA) and the time zone for the backup schedule.
- [ ] **8. Starting data.** Start empty and import the master workbook, or carry over the pilot data from Render? Moving the Render data needs a separate one-off script: ask for it.
- [ ] **9. The Admin.** The person who receives the Admin account (ADMIN001).
- [ ] **10. Maintenance.** A maintenance window for updates, and whether automatic security reboots at 04:00 (server time) are acceptable.
- [ ] **11. Other modules.** Other modules planned on this server: their hostnames and rough size, for section 15.
- [ ] **12. Mobile app.** When the mobile team will ship a build pointing at `https://<FWT_DOMAIN>/api` (`docs/mobile/note-2026-12-02-production-base-url.md`).
- [ ] **13. Staging hostname.** A second A record, for example `staging.<their domain>`, for the staging stack (section 17).

---

## 1. Server hardening (once)

### 1.1 First login and updates

From your PC:

```bash
ssh-copy-id root@<server-ip>      # your public key; uses the root password once
ssh root@<server-ip>
```

On the server:

```bash
apt update && apt full-upgrade -y
timedatectl set-timezone UTC      # the server clock in UTC; the app uses each site's own time
```

### 1.2 Deploy user

```bash
adduser --disabled-password --gecos "" deploy
usermod -aG sudo,docker deploy
passwd deploy                     # a password for sudo only (it can't be used to log in)
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy
```

Membership of the `docker` group is as powerful as root. Give the deploy account only to people who would also get root.

### 1.3 SSH: keys only, no root login

```bash
curl -fsSL https://raw.githubusercontent.com/<github-owner>/field-worker-tracker/main/infra/server/sshd-hardening.conf \
  -o /etc/ssh/sshd_config.d/99-fwt-hardening.conf   # or paste the file's contents
sshd -t && systemctl restart ssh
```

**Before closing the root session**, open a second terminal on your PC and check:

- `ssh deploy@<server-ip>` works;
- `ssh root@<server-ip>` is refused.

From now on, work as `deploy` and use `sudo` where shown.

### 1.4 Firewall: only 22, 80 and 443

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 443/udp            # HTTP/3
sudo ufw enable
sudo ufw status verbose
```

### 1.5 Stop Docker bypassing the firewall

A port that a container publishes is opened by Docker's own rules and skips ufw. Our stack publishes nothing; only the edge proxy publishes 80 and 443. This step makes sure an accidental `ports:` line in a future module can't open a port to the internet:

```bash
sudo cp /etc/ufw/after.rules /etc/ufw/after.rules.bak
cat infra/server/ufw-docker-after.rules | sudo tee -a /etc/ufw/after.rules   # after step 3's clone
sudo ufw route allow proto tcp from any to any port 80
sudo ufw route allow proto tcp from any to any port 443
sudo ufw route allow proto udp from any to any port 443
sudo ufw reload
```

This needs the repository (step 3). Come back to it then, before the first deploy.

**Check it after the first deploy (step 6).** From your PC:

- `curl -I https://<FWT_DOMAIN>` works;
- `nc -zv -w 3 <server-ip> 5432` and `nc -zv -w 3 <server-ip> 8000` time out.

On the server, a test container must not be reachable from outside either:

```bash
docker run --rm -d --name porttest -p 8081:80 nginx:1.27-alpine
#   from your PC: curl -m 5 http://<server-ip>:8081  -> must time out
docker stop porttest
```

### 1.6 Automatic security updates, fail2ban, Docker logs

```bash
sudo apt install -y unattended-upgrades fail2ban
sudo dpkg-reconfigure -plow unattended-upgrades          # answer Yes
sudo tee /etc/apt/apt.conf.d/52fwt-reboot <<'EOF'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:00";
EOF
sudo cp infra/server/fail2ban-jail.local /etc/fail2ban/jail.local   # after step 3
sudo systemctl enable --now fail2ban && sudo fail2ban-client status sshd

# Log rotation and live-restore for every container on the server (other modules too):
sudo cp infra/server/docker-daemon.json /etc/docker/daemon.json     # after step 3
sudo systemctl restart docker
```

- Every container has `restart: unless-stopped`, so the stack comes back by itself after a reboot.
- Leave out the reboot file if the client didn't accept automatic reboots (item 10). Then reboot by hand when `/var/run/reboot-required` exists.

---

## 2. DNS check

From your PC, both must print the server's IP address:

```bash
dig +short <FWT_DOMAIN>
dig +short <FWT_DOMAIN> @1.1.1.1
```

Wait until they do before step 6. Let's Encrypt checks the hostname from outside, and repeated failures are rate-limited for an hour.

---

## 3. Get the code (read-only deploy key)

As `deploy`:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/fwt_deploy -N "" -C "fwt deploy key"
cat ~/.ssh/fwt_deploy.pub
```

1. On GitHub, open the repository's **Settings → Deploy keys → Add deploy key**.
2. Paste the public key. **Leave "Allow write access" unticked.**
3. Then, on the server:

```bash
cat >> ~/.ssh/config <<'EOF'
Host github-fwt
  HostName github.com
  User git
  IdentityFile ~/.ssh/fwt_deploy
  IdentitiesOnly yes
EOF
sudo mkdir -p /srv/fwt && sudo chown deploy:deploy /srv/fwt
git clone github-fwt:<github-owner>/field-worker-tracker.git /srv/fwt
cd /srv/fwt && git log --oneline -1
```

Now finish steps 1.5 and 1.6, which need the files in `infra/server/`.

---

## 4. Settings and secrets

```bash
cd /srv/fwt
cp .env.production.example .env
chmod 600 .env
nano .env
```

The file explains each value. Generate every secret on the server, one per variable:

| Variable | How |
|---|---|
| `POSTGRES_PASSWORD`, `FWT_DB_MIGRATOR_PASSWORD`, `FWT_DB_APP_PASSWORD` | `openssl rand -hex 32` (letters and digits only: safe inside the database URL) |
| `JWT_SECRET` | `openssl rand -base64 48` |
| `ARCHIVE_ENCRYPTION_KEY` | `openssl rand -base64 48`. Any text of 32+ characters; the app derives the AES-256 key from it with SHA-256 |
| `BACKUP_PASSPHRASE` | `openssl rand -base64 48` |

- **Copy every secret into the client's password manager now.** Without `BACKUP_PASSPHRASE` no backup can be restored. Without `ARCHIVE_ENCRYPTION_KEY` no archive can be read.
- The app refuses to start (`APP_ENV=production`) when `JWT_SECRET` or `ARCHIVE_ENCRYPTION_KEY` is empty, shorter than 32 characters or a development value. Compose refuses when any required value is missing and names it.
- `.env` sets `COMPOSE_FILE=docker-compose.prod.yml`. Inside `/srv/fwt`, a plain `docker compose …` therefore uses the production stack.

---

## 5. Edge proxy (once per server)

The proxy serves every module on this server, so it runs from its own folder, not from inside this repository. That way an update of one module never moves it.

```bash
docker network create edge
sudo mkdir -p /srv/edge && sudo chown deploy:deploy /srv/edge
cp -r /srv/fwt/infra/edge/. /srv/edge/
cd /srv/edge
cp .env.example .env && chmod 600 .env && nano .env      # ACME_EMAIL, FWT_DOMAIN, FWT_STAGING_DOMAIN; EDGE_TLS=acme
docker compose up -d
docker compose logs -f caddy      # wait for "certificate obtained successfully" for FWT_DOMAIN
```

- Until the tracker stack runs (step 6), the site answers `502`. That is expected.
- Certificates live in the `edge_caddy_data` volume and renew by themselves.
- **After an update of this repository**, check whether the tracker's site file changed: `diff -r /srv/fwt/infra/edge /srv/edge -x .env`. The CHANGELOG mentions every change.
  - To apply a change: copy the changed files (`Caddyfile` to `/srv/edge/`; `sites/fwt.caddy`, `sites/fwt-staging.caddy`, `sites/fwt-app.conf` to `/srv/edge/sites/`) from `/srv/fwt/infra/edge/`, then `docker compose -f /srv/edge/docker-compose.yml exec caddy caddy reload --config /etc/caddy/Caddyfile`. A change to the edge `docker-compose.yml` or `.env` needs `docker compose up -d` in `/srv/edge` instead.
  - v1.62.0 changed `Caddyfile` and `sites/fwt-app.conf`: the security headers are now applied as the response is written (`defer`), replacing the copies the API sends itself, so each header appears once. Check with `curl -sI https://<FWT_DOMAIN>/health/liveness | grep -ci x-content-type-options` (prints `1`).

---

## 6. First deploy

```bash
cd /srv/fwt
sudo mkdir -p /var/backups/fwt             # FWT_BACKUP_DIR
docker compose up -d --build               # builds, migrates, starts (5 to 10 minutes the first time)
docker compose ps                          # db, api, web: healthy; worker, backup: running
```

- On an empty database, the database container creates the `fw_migrator` and `fw_app` roles and PostGIS (`infra/db/init-roles.sh`).
- Then `migrator` runs every migration once and stops (state `exited (0)`). `api` and `worker` start only after it succeeds.

Then run the smoke test (section 10) and finish step 1.5's check.

---

## 7. The first Admin

```bash
docker compose exec api python tools/admin_account.py create --generate
```

- It prints a temporary password **once**. Hand it to the Admin (item 9) through the password manager.
- At the first sign-in the Admin must choose their own password.
- Without `--generate`, you type the password twice, hidden. It needs at least 12 characters.
- The tool refuses when an Admin already exists. The system has one standalone Admin, ADMIN001.

---

## 8. Google Maps key for the new hostname

In Google Cloud Console → **APIs & Services → Credentials**, open the browser key (or make a production key, which is better: runbook 08):

1. **Application restrictions → Websites:** add `https://<FWT_DOMAIN>/*`. A production-only key should list nothing else.
2. **API restrictions:** Maps JavaScript API and Geocoding API only.
3. In `/srv/fwt/.env`, set `VITE_GOOGLE_MAPS_API_KEY` and `VITE_GOOGLE_MAPS_MAP_ID`, then rebuild the web app (the values are built into it):

   ```bash
   docker compose up -d --build web
   ```

4. Check: open **Live Map** in Chrome, press F12 → Console. There must be no `RefererNotAllowedMapError` and no `Content Security Policy` message. The edge proxy's CSP allows Google Maps' scripts, WebAssembly, tiles, fonts and workers. A CSP message names what was blocked; report it, and don't loosen the policy by hand.

The Android key is separate: `docs/mobile/google-maps-key.md`.

---

## 9. Import the data

Sign in as the Admin at `https://<FWT_DOMAIN>/`:

1. **Settings:** check the company settings and the time rules. In **Settings › Passwords**, set the **company default password** (DEC-74). Every new and imported account signs in with it and must change it. Keep it in the password manager.
2. **Imports:** upload the master workbook, read the preview (errors block the commit; warnings don't), then commit. Runbook 05 covers the details. Import the pilot crew, sites and time rules first. An old workbook's `default_password` row is skipped with a warning.
3. **First sign-in:** tell the supervisors the default password; each person signs in with their Tally ID and the default and chooses their own. It expires after 7 days (`default_password_max_days`) for anyone who hasn't changed it: then **Reset password** on their profile puts them back on the default.
4. **Settings → System → Scheduled jobs:** the jobs show their last run. **Run due jobs now** runs what is due.

To carry over the pilot data from Render instead (item 8), ask for the one-off migration script. Don't import over it.

**No Clear Database here (DEC-81).** With `APP_ENV=production`, Settings has no Clear Database tab and the API refuses it (403 `RESET_DISABLED`); `tools/reset_database.py` refuses too. To start over, restore a backup (§13.5).

---

## 10. Smoke test (after every deploy)

```bash
cd /srv/fwt && ./infra/smoke-test.sh
```

It checks:

- health and database over HTTPS;
- the running API version against this checkout's `version.json`;
- the sign-in page and its security headers (CSP with Google Maps);
- the API on the same origin, and HTTP → HTTPS;
- every container's state;
- the worker's last job run, and the last backup with its off-server copy.

Each line is PASS, WARN or FAIL, and the script exits 1 on any FAIL. Right after a deploy, "still starting" and "no backup yet" are WARN: run it again a minute later, or make a backup now (section 13).

---

## 11. Updating to a new version

**Normally the Deploy production workflow does this** (section 17.6): backup, build, migrations, smoke test, and a record in `.deploy/`. On the server the same is `bash infra/deploy/deploy.sh deploy production vX.Y.Z`. The steps below are the manual way, for when the script can't run:

```bash
cd /srv/fwt
git fetch && git log --oneline HEAD..origin/main         # what is coming
git diff --stat HEAD origin/main -- backend/migrations   # does it change the database?
docker compose exec backup backup.sh                     # a backup just before the update
git rev-parse HEAD > ~/fwt-previous-commit
docker tag fwt-backend:current fwt-backend:previous
docker tag fwt-web:current fwt-web:previous
git pull --ff-only
docker compose up -d --build        # migrations run first, automatically; then api/worker restart
./infra/smoke-test.sh
docker image prune -f               # removes untagged old images; :previous is kept
```

- The API is down for a few seconds while its container is replaced.
- If the migration fails, `docker compose up` stops with an error, and `api` and `worker` are not started on the new version. Read `docker compose logs migrator`, then go to section 12.
- If the release notes say the edge proxy changed, see section 5.

---

## 12. Rollback

With the deploy pipeline, start at section 17.7. This section is the manual way.

**A. The release did not change the database** (section 11 showed no `backend/migrations` change):

```bash
cd /srv/fwt
git checkout "$(cat ~/fwt-previous-commit)"
docker tag fwt-backend:previous fwt-backend:current
docker tag fwt-web:previous fwt-web:current
docker compose up -d --no-build
./infra/smoke-test.sh
```

Fix forward later, then return with `git checkout main && git pull --ff-only && docker compose up -d --build`.

**B. The release changed the database.** Old code on a newer database may fail. Choose one:

- **Restore the backup made in section 11** (section 13.5). This is the safe choice when little has been entered since. Anything entered after the backup is lost.
- **Step the database back** with the developer's guidance. Some migrations only change data and can't be undone exactly:

  ```bash
  docker compose run --rm migrator alembic downgrade <revision before the update>
  ```

  Then do A.

---

## 13. Backups

### 13.1 What runs

The `backup` container runs daily at `BACKUP_CRON` (default 02:30, `FWT_TIMEZONE`). Each run:

1. dumps the database (`pg_dump`, custom format, compressed) and the uploaded files (`storage` volume, tar.gz);
2. encrypts both with gpg (AES-256, `BACKUP_PASSPHRASE`) and checks that the database copy reads back;
3. keeps **14 daily** copies in `/var/backups/fwt/daily`, and on Sundays a **weekly** copy (8 kept) in `/var/backups/fwt/weekly`;
4. mirrors both folders to `BACKUP_REMOTE` with rclone, when it is set (and `predeploy/`, below);
5. writes `/var/backups/fwt/status.json`, which the smoke test reads. Failures go to `docker compose logs backup`.

Before each production deploy, the deploy script also runs `backup.sh predeploy <release>`: the same backup, into `/var/backups/fwt/predeploy/` with the release in the name (`fwt-db-<time>-before-v1.57.0.dump.gpg`), 5 kept (`BACKUP_KEEP_PREDEPLOY`). The daily copies are not touched. `restore.sh` finds these files by name too.

### 13.2 Off-server copies (rclone)

1. Write the rclone configuration for the client's storage (item 5) to `/srv/fwt/infra/backup/rclone/rclone.conf`. That file is git-ignored. Example for S3-compatible storage:

   ```ini
   [offsite]
   type = s3
   provider = Other
   endpoint = <provider endpoint URL>
   access_key_id = <key>
   secret_access_key = <secret>
   ```

2. Run `chmod 600 infra/backup/rclone/rclone.conf`.
3. Set `BACKUP_REMOTE=offsite:<bucket>/fwt` in `.env`.
4. Run `docker compose up -d backup && docker compose exec backup backup.sh`. The last line must say `remote ok`.

The copies are encrypted before they leave the server: the storage provider can't read them.

### 13.3 Day-to-day

```bash
docker compose exec backup backup.sh          # a backup now
docker compose exec backup restore.sh list    # the copies and the last status
sudo cat /var/backups/fwt/status.json
```

### 13.4 Restore drill (monthly, and after any backup change)

```bash
docker compose exec backup restore.sh drill
```

- It restores the newest database backup into a scratch database (`fw_restore_drill`), prints its row counts next to the live ones, then drops it.
- The live database is not touched.
- Write the date and result in the operations log.
- Also restore one copy from the off-server storage once a quarter: `restore.sh fetch <file>`, then `restore.sh drill <file>`.

### 13.5 Restoring for real

**On the same server** (for example, a bad update or a wrong import). The current database is renamed and kept, never deleted:

```bash
cd /srv/fwt
docker compose stop api worker
docker compose exec backup restore.sh list
docker compose exec db psql -U postgres -c 'ALTER DATABASE fw_db RENAME TO fw_db_before_restore'
docker compose exec backup restore.sh database fwt-db-<date>.dump.gpg
docker compose up -d
./infra/smoke-test.sh
```

- Restore only into an empty database: the script refuses one that has tables.
- When the result is confirmed, remove the old copy: `docker compose exec db psql -U postgres -c 'DROP DATABASE fw_db_before_restore'`.

**On a new server** (the old one is lost):

1. Do steps 1 to 5. Use the **same** `.env` from the password manager.
2. Start only the database and the backup service:

   ```bash
   docker compose up -d --build db backup
   ```

3. Get the backups from the off-server storage:

   ```bash
   docker compose exec backup restore.sh fetch fwt-db-<date>.dump.gpg
   docker compose exec backup restore.sh fetch fwt-files-<date>.tar.gz.gpg
   ```

4. Restore the database and the files:

   ```bash
   docker compose exec backup restore.sh database fwt-db-<date>.dump.gpg
   docker compose exec backup restore.sh files fwt-files-<date>.tar.gz.gpg
   ```

5. Start everything and check it:

   ```bash
   docker compose up -d --build
   ./infra/smoke-test.sh
   ```

Phones keep their bindings, and users keep their passwords: everything is in the database.

**Never run `docker compose down -v`**: `-v` deletes the database and files volumes.

---

## 14. Logs and day-to-day checks

```bash
cd /srv/fwt
docker compose ps
docker compose logs -f --tail=200 api       # also: worker, web, db, backup, migrator
docker compose -f /srv/edge/docker-compose.yml logs -f --tail=100 caddy
docker stats --no-stream                    # CPU and memory per container
df -h / && docker system df                 # disk
```

- Logs are rotated at 20 MB × 5 files per container.
- PostgreSQL logs every query slower than 2 seconds.
- The app's own **Settings → System** page shows the scheduled jobs and their errors.

### Emergency: the only Admin is locked out

```bash
cd /srv/fwt
docker compose exec api python tools/admin_account.py reset              # type a new password
docker compose exec api python tools/admin_account.py reset --generate   # or a random one, shown once
```

The reset does the following:

- sets the password;
- unlocks and re-activates the account;
- signs out every session of it;
- makes the Admin choose a new password at the next sign-in;
- writes an `ADMIN_EMERGENCY_RESET` audit entry. The entry never contains the password.

### Changing a secret later

| Secret | How |
|---|---|
| `JWT_SECRET` | Edit `.env`, then `docker compose up -d`. Everyone signs in again |
| `ARCHIVE_ENCRYPTION_KEY` | Move the old value into `ARCHIVE_ENCRYPTION_PREVIOUS_KEYS` (JSON list, newest first), set the new one, `docker compose up -d`, then **Verify** the archives (runbook 10). Never just replace it |
| `BACKUP_PASSPHRASE` | Edit `.env`, then `docker compose up -d backup`. Keep the old passphrase in the password manager for 8 weeks: the older copies still need it |
| Database passwords | `docker compose exec db psql -U postgres -c "ALTER ROLE fw_app PASSWORD '<new>'"` (`fw_migrator` the same way; `postgres`: `ALTER ROLE postgres …`), update `.env`, then `docker compose up -d` |

---

## 15. Adding another module behind the edge proxy

Each module is its own Compose project, with its own database and volumes, and publishes **no** ports.

1. In the module's compose file, join its web container to the shared network under a unique name:

   ```yaml
   services:
     web:
       networks:
         default:
         edge:
           aliases: [<module>-web]
   networks:
     edge:
       external: true
   ```

2. Point a DNS record for its hostname at the server (section 2).
3. In `/srv/edge`:
   - add `<MODULE>_DOMAIN=<hostname>` to `.env`;
   - add the same name under `environment:` in `docker-compose.yml`;
   - create `sites/<module>.caddy`:

   ```caddy
   {$<MODULE>_DOMAIN} {
   	import /etc/caddy/tls/{$EDGE_TLS:acme}.caddy
   	import security_headers
   	header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'"
   	encode zstd gzip
   	reverse_proxy <module>-web:80
   }
   ```

4. Run `docker compose up -d` in `/srv/edge` (it recreates the proxy with the new variable; certificates are kept).
5. **Room on the server.** This stack's limits add up to about 7 GB of memory and 7.5 CPUs (`docker compose config | grep -A3 limits`). Most of that is headroom: the stack uses about 1 to 2 GB on a normal day.
   - Size the new module's limits so that the busy-day total stays under about 10 GB.
   - If memory gets tight, lower `API_WORKERS` (2 is fine for a pilot).

---

## 16. Tested locally before release

The whole stack ran with Docker Desktop:

- the edge proxy with `EDGE_TLS=local` on `fwt.localhost`, ports 8088 and 8443;
- all six containers, healthy;
- migrations from empty, with the non-superuser migrator.

What was checked:

- **First Admin:** created with the tool; sign-in and the forced password change worked in Chrome.
- **Smoke test:** passed.
- **Live Map stream:** streamed through both proxies.
- **CSP:** no CSP violations on the Live Map. The Maps key used was restricted to another address, so Google refused it before loading tiles. Check tiles on the real hostname (step 8).
- **Emergency reset:** reset a locked Admin; the next sign-in forced a new password.
- **Backups:** a backup, retention (14 kept), the off-server mirror and `fetch`, and the drill.
- **Restore into an empty database:** the volumes were deleted, then the database and files were restored from the backup. Row counts matched. The password changed before the backup still signed in, and the stored file was back.

---

## 17. Staging, automatic deploys and releases

Owner, 10 Dec 2026 (DEC-82). The server runs **two stacks from the same repository**, and GitHub Actions deploys them:

- **Staging:** every merge to `main` goes there by itself, once CI has passed.
- **Production:** only by hand, with the **Deploy production** workflow and a version.

**Render + Neon** (runbook 09) stays as a separate **staging / demo** site, with demo data only.

```
                    ┌─► fwt-web          (tracker.<domain>)   project fwt,          /srv/fwt
edge proxy (Caddy) ─┤
  /srv/edge         └─► fwt-staging-web  (staging.<domain>)   project fwt-staging,  /srv/fwt-staging

GitHub Actions ──SSH (deploy key, forced command fwt-deploy-gate)──► infra/deploy/deploy.sh
  merge to main, CI green   → deploy staging <commit>
  "Deploy production" vX.Y.Z → deploy production vX.Y.Z   (backup first, smoke test after)
```

### 17.1 The two stacks

| | Production | Staging |
|---|---|---|
| Folder | `/srv/fwt` | `/srv/fwt-staging` |
| `.env` from | `.env.production.example` | `.env.staging.example` |
| `COMPOSE_PROJECT_NAME` / `APP_ENV` | `fwt` / `production` | `fwt-staging` / `staging` |
| Hostname (`FWT_DOMAIN`) | `tracker.<domain>` | `staging.<domain>` (`FWT_STAGING_DOMAIN` in the edge `.env`) |
| Data | the client's | **demo data only**: never import real client data |
| Clear Database (Settings) | off | on |
| Deploys | Deploy production workflow, a release tag | every merge to main, automatically |
| Backups | daily (14 + 8 weekly), off-server, and one before each deploy (`predeploy/`, 5 kept) | daily (3), on the server only |
| Memory limits | about 7 GB | about 2.5 GB (`FWT_*_MEMORY` in its `.env`) |

- Each stack has its own containers, database volume, files volume, internal network and images, all named after the project.
- The two stacks share only the edge network. The deploy script refuses a folder whose `.env` names the other stack.
- **Secrets:** staging has its **own** secrets. Never copy production's `.env`: a leak from staging must not open production.
- **Space:** both stacks together use about 9.5 GB of the 12 GB. Other modules on this server get the rest.

### 17.2 Set up staging (once)

1. **DNS:** an A record for `staging.<domain>` pointing to this server, as in step 2.
2. **The code**, as `deploy`. It uses the same read-only GitHub key as step 3:

   ```bash
   sudo mkdir -p /srv/fwt-staging /var/backups/fwt-staging
   sudo chown deploy:deploy /srv/fwt-staging
   git clone github-fwt:<github-owner>/field-worker-tracker.git /srv/fwt-staging
   cd /srv/fwt-staging
   cp .env.staging.example .env && chmod 600 .env && nano .env   # new secrets (step 4's table)
   ```

3. **The edge proxy:**
   - Add `FWT_STAGING_DOMAIN=staging.<domain>` to `/srv/edge/.env`.
   - Copy the site files, then recreate Caddy, because it reads the hostnames at start:

     ```bash
     cp /srv/fwt-staging/infra/edge/sites/fwt.caddy /srv/fwt-staging/infra/edge/sites/fwt-app.conf /srv/fwt-staging/infra/edge/sites/fwt-staging.caddy /srv/edge/sites/
     cp /srv/fwt-staging/infra/edge/docker-compose.yml /srv/edge/
     cd /srv/edge && docker compose up -d
     docker compose logs -f caddy      # "certificate obtained" for both hostnames
     ```

   - Production's site keeps exactly the same settings. They now come from `fwt-app.conf`, shared by both sites.
4. **First start and the Admin**, as steps 6 and 7, in `/srv/fwt-staging`:

   ```bash
   cd /srv/fwt-staging
   docker compose up -d --build
   docker compose exec api python tools/admin_account.py create --generate
   ./infra/smoke-test.sh          # expects "environment staging"
   ```

5. **Google Maps:** add `https://staging.<domain>/*` to the browser key's allowed referrers (runbook 08). Or give staging its own key.
6. **Demo data:** see §17.5.

**Production on the same server** needs, once, before its first automatic deploy:
- `COMPOSE_PROJECT_NAME=fwt` and `APP_ENV=production` in `/srv/fwt/.env` (both are in `.env.production.example`);
- a version of the repository that has `infra/deploy/` (a `git pull` on main, then `docker compose up -d --build`, as in section 11).

The deploy script refuses a folder whose `.env` names the other stack.

### 17.3 The deploy key for GitHub Actions (on the server)

This is a second key, **not** the read-only GitHub key of step 3:
- **Step 3's key** lets the server read from GitHub.
- **This key** lets GitHub Actions in, as `deploy`. It can only run the deploy gate, which accepts exactly three requests:
  - `deploy staging <commit>`;
  - `deploy production vX.Y.Z`;
  - `status staging|production`.

1. **Install the gate.** It is owned by root, so a change in the repository can't widen what the key may do:

   ```bash
   sudo install -o root -g root -m 755 /srv/fwt-staging/infra/deploy/fwt-deploy-gate /usr/local/bin/fwt-deploy-gate
   ```

   After a release that changes `infra/deploy/fwt-deploy-gate`, install it again (the CHANGELOG says so).

2. **Make the key** (as `deploy`), with no passphrase, because Actions can't type one:

   ```bash
   ssh-keygen -t ed25519 -N "" -C "github-actions-deploy" -f ~/gha_deploy
   echo "command=\"/usr/local/bin/fwt-deploy-gate\",restrict $(cat ~/gha_deploy.pub)" >> ~/.ssh/authorized_keys
   cat ~/gha_deploy            # the private key: paste it into the DEPLOY_SSH_KEY secret (17.4)
   shred -u ~/gha_deploy ~/gha_deploy.pub
   ```

   - `restrict` turns off forwarding and the terminal.
   - `command=` runs the gate whatever the client asks.
   - The private key now exists only in GitHub's secrets. To replace it, delete its line in `~/.ssh/authorized_keys` and repeat.

3. **The server's host key**, for `DEPLOY_KNOWN_HOSTS`. On your PC:

   ```bash
   ssh-keyscan -t ed25519 <server-ip>
   ```

   Check that the fingerprint matches the server's own. On the server:

   ```bash
   ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
   ```

   On your PC:

   ```bash
   ssh-keyscan -t ed25519 <server-ip> | ssh-keygen -lf -
   ```

   Paste the `ssh-keyscan` line into the secret.

4. **Test it from your PC.** Save the private key in a file first, or test after step 17.4 with **Run workflow** on Deploy staging.

   ```bash
   ssh -i <key file> deploy@<server-ip> "status staging"       # prints stack=staging, running_commit=...
   ssh -i <key file> deploy@<server-ip> "ls"                   # refused by the gate
   ```

   Requests are logged: `journalctl -t fwt-deploy-gate`.

### 17.4 GitHub: secrets and environments

Repository **Settings → Secrets and variables → Actions → New repository secret**. Never put any of these in the repository.

| Secret | Value |
|---|---|
| `DEPLOY_HOST` | the server's IP address or hostname |
| `DEPLOY_USER` | `deploy` |
| `DEPLOY_SSH_KEY` | the private key from 17.3, step 2 (the whole text, `-----BEGIN` to `END-----`) |
| `DEPLOY_KNOWN_HOSTS` | the `ssh-keyscan` line from 17.3, step 3 |
| `DEPLOY_PORT` | optional: only if SSH is not on port 22 |

- Until `DEPLOY_HOST` is set, Deploy staging only notes that staging isn't set up. It doesn't fail.
- **Environments** (Settings → Environments): the workflows use `staging` and `production`, which GitHub creates on first use. Add **Required reviewers** to `production`, so that every production deploy waits for an approval click.
- The repository is public, so its Actions logs are public too:
  - GitHub hides the secret values in logs.
  - The deploy output shows versions, the hostname and the smoke test, nothing secret.
  - The full log stays on the server, in `<folder>/.deploy/logs/`.
- The Deploy production workflow pushes the release tag with the built-in `GITHUB_TOKEN`. If you add a tag ruleset later, let GitHub Actions create `v*` tags.

### 17.5 Demo data on staging

Demo data only (`tools/demo_data/`, mock people). Never import real client data into staging.

1. **Start clean.** Sign in as the Admin on `https://staging.<domain>/`, then go to **Settings → Clear Database**. It stays on in staging and is off only in production.
2. **Passwords and import.**
   - Set the company default password (Settings → Passwords).
   - Import `tools/demo_data/FieldWorkerTracker_Demo_Import.xlsx` on the Imports page (runbook 07 §3).
3. **The activity generator** runs inside the stack. It uses the API's image, the staging database and this checkout's `tools/`.
   - It refuses any database that isn't on its own machine, unless `APP_ENV=staging` and `--remote-staging` name it on purpose.
   - Stop the worker meanwhile, so its timed jobs don't run alongside:

   ```bash
   cd /srv/fwt-staging
   docker compose stop worker
   docker compose run --rm --no-deps -v /srv/fwt-staging:/repo:ro api python /repo/tools/seed_demo_activity.py --remote-staging db --from 2026-10-01
   docker compose start worker
   ```

   - `--dry-run` shows the plan first.
   - `--reset-generated` replays over an earlier run.
   - The options are in runbook 07 §4.

### 17.6 Releases: what goes to production

**Versions:**
- Every merge to main carries a version (`version.json`, CHANGELOG).
- A **release** is a version that went to production. It is marked by the git tag `vX.Y.Z` on main.

**To promote:**
1. Check staging: Actions → Deploy staging shows its last run, and `https://staging.<domain>/`.
2. Run **Actions → Deploy production → Run workflow** on branch `main`, with the version staging runs (for example `v1.57.0`).
3. The workflow:
   1. makes the tag on **the commit staging runs**, its last successful deploy, and only if that commit's `version.json` says that version. What reaches production is what was checked on staging.
   2. On the server, the deploy:
      - takes a backup into `/var/backups/fwt/predeploy/` (`fwt-db-<time>-before-vX.Y.Z.dump.gpg`); no backup, no deploy;
      - checks the tag out and builds; migrations run before the API starts;
      - waits for the health checks and runs the smoke test.
   3. The run's summary shows the result and the smoke test.

**Notes:**
- A version that already has a tag is deployed as it is. That is also the way back (17.7).
- The API is down for a few seconds while its container is replaced. For a release with migrations, add the time the migrations take.

### 17.7 Rollback

**If the deploy failed**, production stays on the failed attempt. The summary prints the way back. Nothing is rolled back by itself, so that the database is never stepped back without a person deciding.

**Way back:**
1. **The release added no database migration** (the summary says when one did):
   - Run Deploy production again with the previous release, for example `v1.56.0`.
   - By hand, on the server: `bash infra/deploy/deploy.sh deploy production v1.56.0`.
2. **The release added migrations that ran:**
   - The script refuses to go back past them ("lacks N migration(s)").
   - Restore the backup taken just before the deploy (section 13.5, with the `predeploy/` file named in the summary).
   - Then follow section 12 A for the previous version's code.
   - Anything entered after the backup is lost, so decide with the owner.

The images from before the deploy are kept as `fwt-backend:previous` and `fwt-web:previous` (section 12 A).

**Staging:** merge a fix to main, which deploys by itself. Or on the server:

```bash
bash infra/deploy/deploy.sh deploy staging <commit>
```

### 17.8 On the server, by hand

```bash
cd /srv/fwt-staging      # or /srv/fwt
bash infra/deploy/deploy.sh status staging                  # running version, last deploy, last good deploy
bash infra/deploy/deploy.sh deploy staging <commit on main>
bash infra/deploy/deploy.sh deploy production v1.57.0       # from /srv/fwt; a backup first
cat .deploy/history                                         # every deploy: time, target, version, result
ls -t .deploy/logs | head                                   # full output of each deploy (50 kept)
```

- The script runs one deploy per stack at a time. It refuses a checkout with local changes.
- It leaves the checkout on the deployed commit (a detached `HEAD`), not on a branch. To look around, use `git log -1`. Don't use `git pull`.

### 17.9 What was tested

**On a PC** (`bash infra/deploy/check.sh`, also the CI job "Deploy files"):
- script syntax;
- the gate (24 requests, allowed and refused);
- the deploy script against a stand-in GitHub with releases and migrations, and a fake `docker`, covering:
  - staging and production deploys;
  - a wrong folder, a wrong tag and a commit not on main;
  - a failed backup, a failed start and a failed smoke test;
  - going back past a migration;
  - local changes;
- both stacks' Compose configuration (production's names unchanged, nothing shared but the edge network);
- the edge configuration with Caddy itself (production's site unchanged, staging's to its own container).

The workflows were checked with actionlint, and the scripts with shellcheck.

**Not tested yet:** a real deploy over SSH to the server. Do the first one with **Run workflow** on Deploy staging, then promote that to production once.
