#!/usr/bin/env bash
# Checks the deploy files without a server (CI job "Deploy files"; also runs on a PC with Docker):
#   1. shell syntax of the deploy, smoke-test and backup scripts;
#   2. the SSH gate: what it lets through and what it refuses (test-gate.sh); the deploy script
#      against a stand-in GitHub and a fake docker (test-deploy.sh);
#   3. docker-compose.prod.yml with each env example: production keeps its names (fwt), staging
#      gets its own (fwt-staging), nothing is shared but the edge network;
#   4. the edge proxy's Caddyfile: both sites load, each to its own web container.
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
         infra/deploy/test-deploy.sh infra/smoke-test.sh; do
  bash -n "$f"
done
for f in infra/backup/backup.sh infra/backup/restore.sh infra/backup/entrypoint.sh; do
  sh -n "$f"
done
echo "  ok"

echo "2. SSH gate and deploy script"
bash infra/deploy/test-gate.sh
env -u MSYS_NO_PATHCONV bash infra/deploy/test-deploy.sh # git on Windows needs its paths rewritten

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
echo "Deploy files: all checks passed"
