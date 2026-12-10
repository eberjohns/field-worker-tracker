# ADR-034: The client's server layout (host nginx, rootless Docker, staging for now)

Status: Accepted (owner, 10 Dec 2026; DEC-84)
Date: 2026-12-10

## Context
DEC-82 and runbook 11 at v1.61.0 assumed a server of our own:
- a Caddy edge proxy owning ports 80 and 443;
- two stacks (`fwt` for production, `fwt-staging`) in `/srv`;
- a `fwt-deploy` user with Docker rights.

A read-only check of the client's server found something different:
- **Host nginx:** the host's own nginx (not Docker) terminates TLS with Certbot for `fieldtracker.italianplanters.com` and for other live sites (RMCS). It proxies this site to `127.0.0.1:18100`.
- **Rootless Docker:** Docker runs as user `fielddev` (socket `/run/user/1002/docker.sock`). Others use it through `sudo -n -u fielddev`.
- **One stack:** project `field-worker-tracker` from a teammate's `docker-compose.dev.yml`, in `/opt/landscape-sme/modules/field-tracker/field-worker-tracker`, with `APP_ENV=staging`. Its volumes are `fieldtracker_dev_db` and `fieldtracker_dev_storage`, and the database is at migration `0034`. There is no migration step, no backups and no security headers. Uploads over 1 MB are refused (`413`).

## Options considered
1. **Move the server to the DEC-82 layout.** Caddy would need ports 80 and 443, which the host nginx and the other sites hold. Rejected: it touches other live sites.
2. **Fit the repository to the server as it is (chosen).**

## Decision
- **`docker-compose.vps.yml`** keeps the server's names: project `field-worker-tracker`, services `db`, `api`, `worker` and `web`, ports `127.0.0.1:18100` and `127.0.0.1:18101`, and the existing volumes as `external`. It adds:
  - a `migrator` (`alembic upgrade head`, then `tools/grant_app_roles.py`) that `api` and `worker` wait for;
  - the scheduler in `worker` only;
  - a `backup` service writing encrypted dumps to `/opt/landscape-sme/modules/field-tracker/backups`, with the off-server copy optional;
  - health checks on every service, and none of the resource limits rootless Docker can't apply.
- **The host nginx site** (`infra/host-nginx/fieldtracker.conf`) is suggested, not applied by us. Someone with sudo applies it, keeping the Certbot lines and running `nginx -t` before the reload. It adds:
  - 12 MB uploads;
  - the live stream unbuffered;
  - the security headers once each, with the edge proxy's CSP.
- **This server is staging** until production has a second hostname. Every merge to main deploys here through `infra/deploy/` as `fielddev`, with a backup first (`FWT_PREDEPLOY_BACKUP=1`).
- **Production promotion stays off.** The workflow runs only with the repository variable `FWT_PRODUCTION_DEPLOYS=on`. The DEC-82 layout is kept as runbook 12 for that day.
- **Phone app base URL:** `https://fieldtracker.italianplanters.com/api`.

## Why
- It changes nothing for the other sites.
- It reuses the data where it is.
- It adds what was missing: migrations, backups, headers and the upload limit.
- The existing deploy pipeline (gate, script, smoke test) works unchanged in shape.

## Consequences
- **Clear Database stays on.** `APP_ENV=staging` keeps Settings › Clear Database available on a server the client uses (DEC-81). Before real data is kept there, the owner decides: production on its own hostname, or this server switched to `APP_ENV=production`.
- **The hostname is public.** The repository now names the client's hostname, as the owner asked.
- **A first-time switch is needed**, done by hand once (runbook 11 §2): backup, keep the teammate's edits on a branch, `main`, migrations from `0034`.
- **Rights for `fw_app`:** the migrator grants them on every start, because the server's roles may lack default privileges. The teammate's `infra/init-db.sh` is still to be received; it only matters for a new, empty volume.
- **Related:** DEC-82 (amended), DEC-81, runbooks 11 and 12, `docs/mobile/note-2026-12-10-api-base-url.md`.
