#!/usr/bin/env bash
# Smoke test after every deploy (runbook 11; infra/deploy/deploy.sh runs it too). Run on the
# server from the stack's folder (/srv/fwt, or /srv/fwt-staging for staging):
#
#   ./infra/smoke-test.sh
#
# Checks: HTTPS health and database, the sign-in page and its security headers, HTTP -> HTTPS,
# the running API version against this checkout, every container's state, the worker's last
# job run and the last backup. Prints PASS / WARN / FAIL per check; exits 1 on any FAIL.
#
# Local test of the stack: SMOKE_URL=https://fwt.localhost:8443 SMOKE_INSECURE=1
# SMOKE_ENV_FILE=<file> (instead of .env) SMOKE_COMPOSE_FILE=docker-compose.prod.yml
set -uo pipefail
cd "$(dirname "$0")/.."

ENV_FILE=${SMOKE_ENV_FILE:-.env}
env_value() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2-; }
DOMAIN=${FWT_DOMAIN:-$(env_value FWT_DOMAIN)}
# The environment this stack should report: APP_ENV in .env (staging), else production.
EXPECT_ENV=${SMOKE_EXPECT_ENV:-$(env_value APP_ENV)}
EXPECT_ENV=${EXPECT_ENV:-production}
BASE=${SMOKE_URL:-https://$DOMAIN}
HTTP_BASE=${SMOKE_HTTP_URL:-http://$DOMAIN}
CURL=(curl -sS --max-time 15)
[ "${SMOKE_INSECURE:-0}" = 1 ] && CURL+=(-k)
COMPOSE=(docker compose)
[ -n "${SMOKE_ENV_FILE:-}" ] && COMPOSE+=(--env-file "$SMOKE_ENV_FILE")
[ -n "${SMOKE_COMPOSE_FILE:-}" ] && COMPOSE+=(-f "$SMOKE_COMPOSE_FILE")

fails=0
pass() { printf '  PASS  %s\n' "$1"; }
warn() { printf '  WARN  %s\n' "$1"; }
fail() { printf '  FAIL  %s\n' "$1"; fails=$((fails + 1)); }
field() { sed -n "s/.*\"$1\":\"\\{0,1\\}\([^\",}]*\).*/\1/p"; } # first JSON value of a key
age_hours() { # hours since an ISO-8601 UTC time
  local t; t=$(date -u -d "$1" +%s 2>/dev/null) || { echo 9999; return; }
  echo $(( ($(date -u +%s) - t) / 3600 ))
}

echo "Smoke test: $BASE ($(date -u +%Y-%m-%dT%H:%M:%SZ))"

# 1. Health over HTTPS (through the edge proxy and the web container).
health=$("${CURL[@]}" -f "$BASE/health" 2>&1)
if [ "$(printf %s "$health" | field status)" = ok ]; then
  env=$(printf %s "$health" | field environment)
  [ "$env" = "$EXPECT_ENV" ] && pass "health: ok, environment $EXPECT_ENV" \
    || fail "health: environment is '$env', expected $EXPECT_ENV"
else
  fail "health: $health"
fi

ready=$("${CURL[@]}" "$BASE/health/ready" 2>&1)
[ "$(printf %s "$ready" | field database)" = connected ] && pass "database: connected" \
  || fail "database: $ready"

# 2. API version = this checkout's version.json.
want=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' version.json | head -n 1)
got=$(printf %s "$health" | field version)
[ -n "$got" ] && [ "$got" = "$want" ] && pass "API version $got (matches version.json)" \
  || fail "API version '$got', this checkout is '$want' (rebuild: docker compose up -d --build)"

# 3. Sign-in page and headers.
headers=$(mktemp); body=$(mktemp)
code=$("${CURL[@]}" -o "$body" -D "$headers" -w '%{http_code}' "$BASE/login")
if [ "$code" = 200 ] && grep -q 'id="root"' "$body"; then pass "sign-in page: 200"
else fail "sign-in page: HTTP $code"; fi
for h in strict-transport-security content-security-policy x-content-type-options x-frame-options; do
  grep -qi "^$h:" "$headers" || fail "header missing: $h"
done
grep -qi "^content-security-policy:.*maps.googleapis.com" "$headers" \
  && pass "security headers present (CSP allows Google Maps)"
grep -qi '^server:' "$headers" && warn "a Server header is sent"
if [ "$EXPECT_ENV" = staging ]; then
  grep -qi '^x-robots-tag:.*noindex' "$headers" && pass "staging: search engines asked not to index" \
    || warn "staging: no X-Robots-Tag noindex (infra/edge/sites/fwt-staging.caddy)"
fi
api_code=$("${CURL[@]}" -o /dev/null -w '%{http_code}' "$BASE/api/v1/auth/me")
[ "$api_code" = 401 ] && pass "API on the same origin: /api/v1/auth/me -> 401 without a token" \
  || fail "API on the same origin: /api/v1/auth/me -> $api_code (expected 401)"
rm -f "$headers" "$body"

# 4. Plain HTTP goes to HTTPS.
redirect=$("${CURL[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "$HTTP_BASE/" 2>&1)
case "$redirect" in
  30[178]\ https://*) pass "HTTP redirects to HTTPS" ;;
  *) warn "HTTP -> HTTPS redirect not seen ($redirect)" ;;
esac

# 5. Containers.
while read -r svc state health_state; do
  [ -z "$svc" ] && continue
  if [ "$state" != running ]; then fail "container $svc: $state"
  elif [ "$health_state" = starting ]; then warn "container $svc: still starting (run again in a minute)"
  elif [ -n "$health_state" ] && [ "$health_state" != healthy ]; then fail "container $svc: $health_state"
  else pass "container $svc: running${health_state:+ ($health_state)}"; fi
done < <("${COMPOSE[@]}" ps --format '{{.Service}} {{.State}} {{.Health}}' 2>/dev/null)
"${COMPOSE[@]}" ps --format '{{.Service}}' | grep -qx worker || fail "container worker: not running"
"${COMPOSE[@]}" ps --format '{{.Service}}' | grep -qx backup || fail "container backup: not running"

# 6. Worker: the most recent successful job run.
last_job=$("${COMPOSE[@]}" exec -T db psql -U postgres -d fw_db -At -c \
  "SELECT to_char(max(last_success_at) AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'),
          count(*) FILTER (WHERE last_failure_at > coalesce(last_success_at, 'epoch'))
     FROM scheduled_job_runs" 2>&1)
when=${last_job%%|*}; failing=${last_job##*|}
if [ -z "$when" ]; then
  warn "worker: no job has run yet (normal in the first minutes after the first deploy)"
elif [ "$(age_hours "$when")" -le 26 ]; then
  pass "worker: last job success $when"
else
  fail "worker: last job success $when (more than 26 h ago)"
fi
[ -n "$failing" ] && [ "$failing" != 0 ] && [ "$failing" = "${failing//[^0-9]/}" ] \
  && warn "worker: $failing job(s) failed on their last run (Settings > System > Scheduled jobs)"

# 7. Backups.
status=$("${COMPOSE[@]}" exec -T backup cat /backups/status.json 2>/dev/null)
last=$(printf %s "$status" | field last_success)
remote=$(printf %s "$status" | field remote)
if [ -z "$status" ]; then
  warn "backup: none yet (first one at BACKUP_CRON; or run: docker compose exec backup backup.sh)"
elif [ -z "$last" ]; then
  fail "backup: never succeeded: $status"
elif [ "$(age_hours "$last")" -le 26 ]; then
  pass "backup: last success $last (off-server copy: ${remote:-?})"
  [ "$remote" = failed ] && fail "backup: the off-server copy failed"
  [ "$remote" = skipped ] && warn "backup: no off-server copy (BACKUP_REMOTE is empty)"
else
  fail "backup: last success $last (more than 26 h ago)"
fi
printf %s "$status" | grep -q last_failure && fail "backup: the last run failed: $status"

echo
if [ "$fails" -eq 0 ]; then echo "Smoke test passed."; else echo "Smoke test: $fails check(s) failed."; fi
[ "$fails" -eq 0 ]
