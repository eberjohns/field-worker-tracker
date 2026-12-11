#!/usr/bin/env bash
# Smoke test after every deploy (runbook 11 §3; infra/deploy/deploy.sh runs it too).
#
# On the server, from the checkout folder, as the user that runs Docker (rootless: fielddev):
#   sudo -n -u fielddev ./infra/smoke-test.sh
# From anywhere (a PC): only the checks over HTTPS, no containers, no database:
#   ./infra/smoke-test.sh --http-only https://fieldtracker.italianplanters.com
#
# Checks: HTTPS health and database, the sign-in page and its security headers (one copy each),
# an 11 MB upload reaching the API (no 413 on the way), HTTP -> HTTPS, the running API version
# against this checkout, every container's state, the worker's last job run and the last
# backup. Prints PASS / WARN / FAIL per check; exits 1 on any FAIL. Reads nothing secret and
# changes nothing (GET requests, one refused upload, one SELECT).
#
# Settings (environment): SMOKE_URL (default https://$FWT_DOMAIN from .env), SMOKE_INSECURE=1
# (self-signed certificate, local tests), SMOKE_ENV_FILE (instead of .env), SMOKE_COMPOSE_FILE,
# SMOKE_EXPECT_ENV (default APP_ENV from .env, else production), SMOKE_SKIP_UPLOAD=1.
# SMOKE_HOST_NGINX_PENDING=1 (environment or .env): the host's nginx site (runbook 11 §2.7) is not
# applied yet. Only its 7 checks (the 5 security headers missing, the CSP for Google Maps, the
# 12 MB upload limit) are then WARN, marked "host nginx pending (§2.7)"; every other check still
# fails the run. Once those checks pass, the summary asks to remove the setting.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2

HTTP_ONLY=0
if [ "${1:-}" = --http-only ]; then
  HTTP_ONLY=1
  [ -n "${2:-}" ] && SMOKE_URL=${2%/}
fi

ENV_FILE=${SMOKE_ENV_FILE:-.env}
env_value() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2-; }
DOMAIN=${FWT_DOMAIN:-$(env_value FWT_DOMAIN)}
BASE=${SMOKE_URL:-https://$DOMAIN}
HOST=${BASE#*://}; HOST=${HOST%%/*}
HTTP_BASE=${SMOKE_HTTP_URL:-http://$HOST}
# The environment this stack should report: APP_ENV in .env (staging), else production. From a
# PC without the server's .env, the reported one is shown unless SMOKE_EXPECT_ENV says what to want.
EXPECT_ENV=${SMOKE_EXPECT_ENV:-$(env_value APP_ENV)}
NGINX_PENDING=${SMOKE_HOST_NGINX_PENDING:-$(env_value SMOKE_HOST_NGINX_PENDING)}
[ -z "$EXPECT_ENV" ] && [ "$HTTP_ONLY" = 0 ] && EXPECT_ENV=production
CURL=(curl -sS --max-time 15)
[ "${SMOKE_INSECURE:-0}" = 1 ] && CURL+=(-k)

# Rootless Docker (the client's server): the user's own socket, when nobody set DOCKER_HOST.
uid=$(id -u)
if [ -z "${DOCKER_HOST:-}" ] && [ -S "/run/user/$uid/docker.sock" ]; then
  export DOCKER_HOST="unix:///run/user/$uid/docker.sock"
fi
COMPOSE=(docker compose)
[ -n "${SMOKE_ENV_FILE:-}" ] && COMPOSE+=(--env-file "$SMOKE_ENV_FILE")
[ -n "${SMOKE_COMPOSE_FILE:-}" ] && COMPOSE+=(-f "$SMOKE_COMPOSE_FILE")

fails=0
pass() { printf '  PASS  %s\n' "$1"; }
warn() { printf '  WARN  %s\n' "$1"; }
fail() { printf '  FAIL  %s\n' "$1"; fails=$((fails + 1)); }
# One of the host nginx site's checks (runbook 11 §2.7) failed: WARN while it is pending.
nginx_issues=0
nginx_fail() {
  nginx_issues=$((nginx_issues + 1))
  if [ "$NGINX_PENDING" = 1 ]; then warn "$1 [host nginx pending (§2.7)]"; else fail "$1"; fi
}
short() { printf %s "$1" | tr -s '\n\r\t' '   ' | cut -c1-100; } # one line, for a FAIL
field() { sed -n "s/.*\"$1\":\"\\{0,1\\}\([^\",}]*\).*/\1/p"; } # first JSON value of a key
age_hours() { # hours since an ISO-8601 UTC time
  local t; t=$(date -u -d "$1" +%s 2>/dev/null) || { echo 9999; return; }
  echo $(( ($(date -u +%s) - t) / 3600 ))
}

[ -n "$HOST" ] || { echo "smoke-test: no address: set FWT_DOMAIN in .env, or pass --http-only <URL>" >&2; exit 2; }
echo "Smoke test: $BASE ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
[ "$HTTP_ONLY" = 1 ] && echo "  (HTTP checks only: no containers, worker or backup checks)"

# 1. Health over HTTPS (through the proxy in front and the web container).
health=$("${CURL[@]}" -f "$BASE/health" 2>&1)
if [ "$(printf %s "$health" | field status)" = ok ]; then
  env=$(printf %s "$health" | field environment)
  if [ -z "$EXPECT_ENV" ]; then pass "health: ok, environment $env"
  elif [ "$env" = "$EXPECT_ENV" ]; then pass "health: ok, environment $EXPECT_ENV"
  else fail "health: environment is '$env', expected $EXPECT_ENV"; fi
else
  fail "health: not the API's answer: $(short "$health")"
fi

ready=$("${CURL[@]}" "$BASE/health/ready" 2>&1)
[ "$(printf %s "$ready" | field database)" = connected ] && pass "database: connected" \
  || fail "database: $(short "$ready")"

# 2. API version = this checkout's version.json (from a PC: shown, or SMOKE_EXPECT_VERSION).
got=$(printf %s "$health" | field version)
if [ "$HTTP_ONLY" = 1 ]; then
  want=${SMOKE_EXPECT_VERSION:-}
  if [ -z "$want" ]; then [ -n "$got" ] && pass "API version $got" || fail "API version: not reported"
  elif [ "$got" = "$want" ]; then pass "API version $got (as expected)"
  else fail "API version '$got', expected '$want'"; fi
else
  want=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' version.json | head -n 1)
  [ -n "$got" ] && [ "$got" = "$want" ] && pass "API version $got (matches version.json)" \
    || fail "API version '$got', this checkout is '$want' (rebuild: docker compose up -d --build)"
fi

# 3. Sign-in page and headers: each security header present, and only once (a proxy in front
# that adds a header the app also sends makes two).
headers=$(mktemp); body=$(mktemp)
code=$("${CURL[@]}" -o "$body" -D "$headers" -w '%{http_code}' "$BASE/login")
if [ "$code" = 200 ] && grep -q 'id="root"' "$body"; then pass "sign-in page: 200"
else fail "sign-in page: HTTP $code"; fi
missing=0
for h in strict-transport-security content-security-policy x-content-type-options x-frame-options \
         referrer-policy; do
  n=$(grep -ci "^$h:" "$headers")
  if [ "$n" = 0 ]; then nginx_fail "header missing: $h"; missing=1
  elif [ "$n" != 1 ]; then fail "header sent $n times: $h"; missing=1; fi
done
if grep -qi "^content-security-policy:.*maps.googleapis.com" "$headers"; then
  [ "$missing" = 0 ] && pass "security headers present, one each (CSP allows Google Maps)"
else
  nginx_fail "the CSP doesn't allow Google Maps (maps.googleapis.com): the maps would stay blank"
fi
grep -qiE '^server:.*[0-9]+\.[0-9]+' "$headers" && warn "the Server header names a version (server_tokens off)"
if [ "$EXPECT_ENV" = staging ]; then
  grep -qi '^x-robots-tag:.*noindex' "$headers" && pass "staging: search engines asked not to index" \
    || warn "staging: no X-Robots-Tag noindex (infra/host-nginx/fieldtracker.conf)"
fi
api_code=$("${CURL[@]}" -o /dev/null -D "$headers" -w '%{http_code}' "$BASE/api/v1/auth/me")
[ "$api_code" = 401 ] && pass "API on the same origin: /api/v1/auth/me -> 401 without a token" \
  || fail "API on the same origin: /api/v1/auth/me -> $api_code (expected 401)"
n=$(grep -ci '^x-content-type-options:' "$headers")
[ "$n" -le 1 ] || fail "API response: X-Content-Type-Options sent $n times (proxy_hide_header)"

# Uploads: an 11 MB body must reach the API (401 without a token), not stop at a proxy with 413.
if [ "${SMOKE_SKIP_UPLOAD:-0}" != 1 ]; then
  head -c $((11 * 1024 * 1024)) /dev/zero > "$body"
  up_code=$("${CURL[@]}" --max-time 120 -o "$headers" -w '%{http_code}' -X POST \
    -H 'Content-Type: application/octet-stream' --data-binary "@$body" "$BASE/api/v1/imports")
  # The API's own limit (UPLOAD_MAX_MB, 10 MB) answers 413 FILE_TOO_LARGE: the body got there.
  [ "$up_code" = 413 ] && grep -q FILE_TOO_LARGE "$headers" && up_code=api413
  case "$up_code" in
    401) pass "uploads: an 11 MB body reaches the API (no proxy limit below 12 MB)" ;;
    api413) pass "uploads: an 11 MB body reaches the API (refused by its own 10 MB limit)" ;;
    413) nginx_fail "uploads: an 11 MB body is refused with 413 (client_max_body_size 12m, runbook 11 §8)" ;;
    *) warn "uploads: an 11 MB body -> HTTP $up_code (expected 401)" ;;
  esac
fi
rm -f "$headers" "$body"

# 4. Plain HTTP goes to HTTPS.
redirect=$("${CURL[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "$HTTP_BASE/" 2>&1)
case "$redirect" in
  30[178]\ https://*) pass "HTTP redirects to HTTPS" ;;
  *) warn "HTTP -> HTTPS redirect not seen ($redirect)" ;;
esac

if [ "$HTTP_ONLY" = 0 ]; then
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

  # 6. Worker: the most recent successful job run. The database user and name are the db
  # container's own (POSTGRES_USER, POSTGRES_DB).
  # shellcheck disable=SC2016 # expanded by the container's shell, from its own environment
  last_job=$("${COMPOSE[@]}" exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -c "$0"' \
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
  # Copies or folders writable by every user on the server can be deleted or replaced by any of them.
  open=$("${COMPOSE[@]}" exec -T backup sh -c 'find /backups -maxdepth 2 -perm -0002 | head -n 3' 2>/dev/null)
  if [ -n "$open" ]; then
    fail "backup: writable by every user on this server: $(short "$open") (chmod 700 the folders, 600 the files: runbook 11 §5.3)"
  elif [ -n "$status" ]; then
    pass "backup: copies and folders writable by their owner only"
  fi
fi

echo
if [ "$NGINX_PENDING" = 1 ]; then
  if [ "$nginx_issues" -gt 0 ]; then
    echo "Host nginx pending (§2.7): $nginx_issues check(s) shown as WARN (SMOKE_HOST_NGINX_PENDING=1)."
  else
    echo "Reminder: the host nginx checks pass now. Remove SMOKE_HOST_NGINX_PENDING=1 from .env."
  fi
fi
if [ "$fails" -eq 0 ]; then echo "Smoke test passed."; else echo "Smoke test: $fails check(s) failed."; fi
[ "$fails" -eq 0 ]
