#!/usr/bin/env bash
# Checks the deploy files without a server (CI job "Deploy files"; also runs on a PC with Docker):
#   1. shell syntax of the deploy, smoke-test and backup scripts;
#   2. the SSH gate: what it lets through and what it refuses (test-gate.sh); the deploy script
#      against a stand-in GitHub and a fake docker (test-deploy.sh); the smoke test's
#      SMOKE_HOST_NGINX_PENDING setting against a stand-in site (test-smoke.sh);
#   3. docker-compose.prod.yml with each env example: production keeps its names (fwt), staging
#      gets its own (fwt-staging), nothing is shared but the edge network;
#   4. the edge proxy's Caddyfile: both sites load, each to its own web container;
#   5. docker-compose.vps.yml (the client's server) with .env.vps.example: the server's names,
#      ports and existing volumes, migrations before the API, a health check on every service;
#   6. infra/host-nginx/fieldtracker.conf passes `nginx -t` (with stand-in Certbot files) and
#      keeps its limits and headers; web/nginx.conf passes too.
# Run from anywhere: bash infra/deploy/check.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
# Git Bash on Windows: Docker and Python get Windows paths, and paths are not rewritten.
export MSYS_NO_PATHCONV=1
native() { if command -v cygpath > /dev/null; then cygpath -w "$1"; else echo "$1"; fi; }
# The first Python that runs (Windows may have a python3 that only opens the Store).
for PYTHON in python3 python ""; do "$PYTHON" -c "" 2> /dev/null && break; done
[ -n "$PYTHON" ] || { echo "check: no Python found" >&2; exit 1; }

echo "1. Script syntax"
for f in infra/deploy/deploy.sh infra/deploy/fwt-deploy-gate infra/deploy/test-gate.sh \
         infra/deploy/test-deploy.sh infra/deploy/test-smoke.sh infra/smoke-test.sh; do
  bash -n "$f"
done
for f in infra/backup/backup.sh infra/backup/restore.sh infra/backup/entrypoint.sh; do
  sh -n "$f"
done
echo "  ok"

echo "2. SSH gate, deploy script and smoke test"
bash infra/deploy/test-gate.sh
env -u MSYS_NO_PATHCONV bash infra/deploy/test-deploy.sh # git on Windows needs its paths rewritten
env -u MSYS_NO_PATHCONV bash infra/deploy/test-smoke.sh # curl -o /dev/null needs the rewriting on Windows

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

echo "3. Compose: one file, two stacks"
for stack in production staging; do
  # Every empty value gets a stand-in, so Compose's required-value checks pass.
  sed -E 's/^([A-Z_]+)=$/\1=check-0123456789abcdef0123456789abcdef/;
          s/^FWT_DOMAIN=.*/FWT_DOMAIN=check.example.com/' ".env.$stack.example" > "$tmp/$stack.env"
  docker compose -f docker-compose.prod.yml --env-file "$(native "$tmp/$stack.env")" config \
    --format json > "$tmp/$stack.json"
done
"$PYTHON" - "$(native "$tmp")" <<'PY'
import json, sys
tmp = sys.argv[1]
want = {
    "production": {"name": "fwt", "env": "production", "db_memory": 3 * 1024**3},
    "staging": {"name": "fwt-staging", "env": "staging", "db_memory": 1024**3},
}
seen = {}
for stack, w in want.items():
    c = json.load(open(f"{tmp}/{stack}.json"))
    n = w["name"]
    services = c["services"]
    problems = []
    if c["name"] != n:
        problems.append(f"project {c['name']}")
    if c["networks"]["default"]["name"] != f"{n}_internal":
        problems.append(f"network {c['networks']['default']['name']}")
    for svc, img in (("api", "backend"), ("worker", "backend"), ("migrator", "backend"),
                     ("web", "web"), ("backup", "backup")):
        if services[svc]["image"] != f"{n}-{img}:current":
            problems.append(f"{svc} image {services[svc]['image']}")
    if services["web"]["networks"]["edge"]["aliases"] != [f"{n}-web"]:
        problems.append(f"edge alias {services['web']['networks']['edge']['aliases']}")
    for svc in ("api", "worker", "migrator"):
        if services[svc]["environment"]["APP_ENV"] != w["env"]:
            problems.append(f"{svc} APP_ENV {services[svc]['environment']['APP_ENV']}")
    if int(services["db"]["deploy"]["resources"]["limits"]["memory"]) != w["db_memory"]:
        problems.append("db memory limit")
    if problems:
        sys.exit(f"  {stack}: " + "; ".join(problems))
    seen[stack] = {v["name"] for v in c["volumes"].values()} | {c["networks"]["default"]["name"]}
    print(f"  ok    {stack}: project {n}, network {n}_internal, edge alias {n}-web, APP_ENV {w['env']}")
shared = seen["production"] & seen["staging"]
if shared:
    sys.exit(f"  the stacks share {sorted(shared)}")
print("  ok    no volume or network shared between the stacks")
PY

echo "4. Edge proxy"
if docker run --rm -e ACME_EMAIL=ops@example.com -e FWT_DOMAIN=tracker.example.com \
     -e FWT_STAGING_DOMAIN=staging.example.com -e EDGE_TLS=acme \
     -v "$(native "$PWD/infra/edge"):/etc/caddy:ro" caddy:2.8-alpine \
     caddy adapt --config /etc/caddy/Caddyfile > "$tmp/caddy.json" 2> "$tmp/caddy.err"; then
  "$PYTHON" - "$(native "$tmp/caddy.json")" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
routes = {}
for server in cfg["apps"]["http"]["servers"].values():
    for route in server["routes"]:
        routes[route["match"][0]["host"][0]] = json.dumps(route)
for host, upstream, extra in (("tracker.example.com", "fwt-web:80", None),
                              ("staging.example.com", "fwt-staging-web:80", "X-Robots-Tag")):
    r = routes.get(host, "")
    for needed in (upstream, "Content-Security-Policy", "Strict-Transport-Security", extra):
        if needed and needed not in r:
            sys.exit(f"  {host}: {needed} missing")
    print(f"  ok    {host} -> {upstream}")
PY
else
  cat "$tmp/caddy.err" >&2
  exit 1
fi

echo "5. Compose: the client's server (docker-compose.vps.yml)"
sed -E 's/^([A-Z_]+)=$/\1=check-0123456789abcdef0123456789abcdef/' .env.vps.example > "$tmp/vps.env"
docker compose -f docker-compose.vps.yml --env-file "$(native "$tmp/vps.env")" config \
  --format json > "$tmp/vps.json"
"$PYTHON" - "$(native "$tmp/vps.json")" <<'PY'
import json, sys
c = json.load(open(sys.argv[1]))
s = c["services"]
problems = []
def need(ok, what):
    if not ok:
        problems.append(what)
need(c["name"] == "field-worker-tracker", f"project {c['name']}")
need(set(s) == {"db", "migrator", "api", "worker", "web", "backup"}, f"services {sorted(s)}")
def ports(svc):
    return [(p.get("host_ip"), str(p.get("published")), p.get("target")) for p in s[svc].get("ports", [])]
need(ports("api") == [("127.0.0.1", "18101", 8000)], f"api ports {ports('api')}")
need(ports("web") == [("127.0.0.1", "18100", 80)], f"web ports {ports('web')}")
for svc in ("db", "migrator", "worker", "backup"):
    need(not s[svc].get("ports"), f"{svc} publishes a port")
vols = {k: (v.get("name"), v.get("external")) for k, v in c["volumes"].items()}
need(vols == {"db": ("fieldtracker_dev_db", True), "storage": ("fieldtracker_dev_storage", True)},
     f"volumes {vols}")
for svc in ("api", "worker"):
    dep = s[svc]["depends_on"].get("migrator", {}).get("condition")
    need(dep == "service_completed_successfully", f"{svc} doesn't wait for the migrator")
    need(s[svc]["environment"]["RUN_SCHEDULER_IN_API"] == "false", f"{svc} RUN_SCHEDULER_IN_API")
    need(s[svc]["environment"]["APP_ENV"] == "staging", f"{svc} APP_ENV")
need("alembic upgrade head" in " ".join(s["migrator"]["command"]), "migrator command")
need("grant_app_roles.py" in " ".join(s["migrator"]["command"]), "migrator grants")
need(s["worker"]["command"] == ["python", "-m", "fw.worker"], "worker command")
for svc in ("db", "api", "worker", "web", "backup"):
    need("healthcheck" in s[svc], f"{svc} has no health check")
for svc in ("api", "worker"):  # storage writable too: a volume owned by another user (11 Dec 2026)
    need(s[svc].get("healthcheck", {}).get("test") == ["CMD", "python", "-m", "fw.healthcheck", svc],
         f"{svc} health check is not fw.healthcheck")
backups = [v for v in s["backup"]["volumes"] if v["target"] == "/backups"]
need(backups and backups[0]["source"].startswith("/opt/landscape-sme/modules/field-tracker/"),
     f"backup folder {backups}")
need(s["api"]["environment"]["CORS_ORIGINS"] == '["https://fieldtracker.italianplanters.com"]',
     "CORS_ORIGINS")
for svc in s.values():
    need("deploy" not in svc, "resource limits (rootless Docker may not apply them, runbook 11 §9)")
if problems:
    sys.exit("  " + "; ".join(sorted(set(problems))))
print("  ok    project field-worker-tracker; api 127.0.0.1:18101, web 127.0.0.1:18100; existing volumes")
print("  ok    migrator before api and worker; the worker runs the timed jobs; health checks on every service")
print("  ok    api and worker health checks include storage (fw.healthcheck)")
PY

echo "6. nginx: the host's site file and the web container"
# Stand-in Certbot files (a throwaway certificate), made with the PostGIS image's openssl.
mkdir -p "$tmp/le"
# The container runs as root: it hands the files back to this user, so the cleanup can remove them.
docker run --rm -e OWNER="$(id -u):$(id -g)" -v "$(native "$tmp/le"):/out" \
  --entrypoint sh postgis/postgis:16-3.5 -c '
  live=/out/live/fieldtracker.italianplanters.com; mkdir -p "$live"
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fieldtracker.italianplanters.com \
    -keyout "$live/privkey.pem" -out "$live/fullchain.pem" 2> /dev/null
  openssl dhparam -dsaparam -out /out/ssl-dhparams.pem 2048 2> /dev/null
  printf "ssl_session_cache shared:le_nginx_SSL:10m;\nssl_protocols TLSv1.2 TLSv1.3;\n" \
    > /out/options-ssl-nginx.conf
  chmod -R a+rX /out
  chown -R "$OWNER" /out 2> /dev/null || true'
docker run --rm -v "$(native "$tmp/le"):/etc/letsencrypt:ro" \
  -v "$(native "$PWD/infra/host-nginx/fieldtracker.conf"):/etc/nginx/conf.d/fieldtracker.conf:ro" \
  nginx:1.27-alpine nginx -t 2>&1 | tail -n 1
site=infra/host-nginx/fieldtracker.conf
for needed in "client_max_body_size 12m;" "proxy_buffering off;" "proxy_read_timeout 1h;" \
              "proxy_pass http://127.0.0.1:18100;" "maps.googleapis.com" "Strict-Transport-Security" \
              "proxy_hide_header Content-Security-Policy;" "# managed by Certbot"; do
  grep -qF -- "$needed" "$site" || { echo "  $site: '$needed' missing" >&2; exit 1; }
done
# Headers only at server level: an add_header inside a location would drop the others there.
awk '/^    location /{inloc=1} inloc && /add_header/{bad=1} /^    }/{inloc=0} END{exit bad}' "$site" \
  || { echo "  $site: add_header inside a location" >&2; exit 1; }
# The CSP is the edge proxy's, word for word.
csp() { grep -o "Content-Security-Policy \"[^\"]*\"" "$1" | head -n 1 | cut -d'"' -f2; }
[ "$(csp "$site")" = "$(csp infra/edge/sites/fwt-app.conf)" ] \
  || { echo "  $site: the CSP differs from infra/edge/sites/fwt-app.conf" >&2; exit 1; }
echo "  ok    host site: limits, SSE, one copy of each header, the edge proxy's CSP"
docker run --rm --add-host api:127.0.0.1 \
  -v "$(native "$PWD/web/nginx.conf"):/etc/nginx/conf.d/default.conf:ro" \
  nginx:1.27-alpine nginx -t 2>&1 | tail -n 1
echo "Deploy files: all checks passed"
