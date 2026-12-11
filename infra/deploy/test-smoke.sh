#!/usr/bin/env bash
# Tests infra/smoke-test.sh's SMOKE_HOST_NGINX_PENDING setting (runbook 11 §2.7) against a fake
# site on 127.0.0.1: one without the host nginx site (no security headers, uploads stopped with
# 413), one with it. Only the HTTPS checks run (--http-only): no containers, no database.
# Run from anywhere: bash infra/deploy/test-smoke.sh (check.sh runs it).
set -euo pipefail
cd "$(dirname "$0")/../.."
for PYTHON in python3 python ""; do "$PYTHON" -c "" 2> /dev/null && break; done
[ -n "$PYTHON" ] || { echo "test-smoke: no Python found" >&2; exit 1; }
# Git Bash on Windows: a Windows Python needs a Windows path (check.sh turns path rewriting off).
native() { if command -v cygpath > /dev/null; then cygpath -w "$1"; else echo "$1"; fi; }

tmp=$(mktemp -d)
server_pid=
cleanup() { [ -n "$server_pid" ] && kill "$server_pid" 2> /dev/null; rm -rf "$tmp"; }
trap cleanup EXIT

cat > "$tmp/site.py" << 'PY'
"""A stand-in site: the API's answers, with or without the host nginx site (argv[2])."""
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, NGINX = int(sys.argv[1]), sys.argv[2] == "applied"
HEADERS = {
    "Strict-Transport-Security": "max-age=31536000",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' https://maps.googleapis.com",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, code, body, extra=None):
        data = body.encode()
        self.send_response(code)
        for k, v in {**(HEADERS if NGINX else {}), **(extra or {})}.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self.answer(200, '{"status":"ok","environment":"staging","version":"9.9.9"}')
        elif self.path == "/health/ready":
            self.answer(200, '{"status":"ok","database":"connected"}')
        elif self.path == "/login":
            self.answer(200, '<div id="root"></div>')
        elif self.path == "/api/v1/auth/me":
            self.answer(401, '{"code":"UNAUTHORIZED"}')
        else:
            self.answer(301, "", {"Location": "https://example.invalid/"})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if NGINX:
            self.answer(401, '{"code":"UNAUTHORIZED"}')
        else:
            self.answer(413, "<html>413 Request Entity Too Large</html>")


ThreadingHTTPServer(("127.0.0.1", PORT), Site).serve_forever()
PY

port=$("$PYTHON" -c "import socket; s=socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])")
start_site() { # start_site missing|applied
  [ -n "$server_pid" ] && kill "$server_pid" 2> /dev/null && wait "$server_pid" 2> /dev/null || true
  "$PYTHON" "$(native "$tmp/site.py")" "$port" "$1" &
  server_pid=$!
  for _ in $(seq 1 50); do
    curl -s -o /dev/null "http://127.0.0.1:$port/health" && return 0
    sleep 0.1
  done
  echo "test-smoke: the stand-in site did not start" >&2
  exit 1
}
: > "$tmp/empty.env"
smoke() { # smoke <expected exit> <env...>: runs the smoke test, keeps its output in $out
  local want=$1 rc=0
  shift
  out=$(env SMOKE_ENV_FILE="$tmp/empty.env" SMOKE_EXPECT_ENV=staging SMOKE_EXPECT_VERSION=9.9.9 \
    SMOKE_HTTP_URL="http://127.0.0.1:$port" "$@" \
    bash infra/smoke-test.sh --http-only "http://127.0.0.1:$port" 2>&1) || rc=$?
  [ "$rc" = "$want" ] || { printf '%s\n' "$out" >&2; echo "test-smoke: exit $rc, expected $want" >&2; exit 1; }
}
has() { printf '%s\n' "$out" | grep -qF -- "$1" || { printf '%s\n' "$out" >&2; echo "test-smoke: missing '$1'" >&2; exit 1; }; }
count() { printf '%s\n' "$out" | grep -c -- "$1" || true; }
ok() { echo "  ok    $1"; }

start_site missing
smoke 1
[ "$(count '  FAIL  ')" = 7 ] || { printf '%s\n' "$out" >&2; echo "test-smoke: expected 7 FAIL" >&2; exit 1; }
ok "without the setting: the 7 host nginx checks fail the run"

smoke 0 SMOKE_HOST_NGINX_PENDING=1
[ "$(count '  FAIL  ')" = 0 ] && [ "$(count 'host nginx pending (§2.7)]')" = 7 ] \
  || { printf '%s\n' "$out" >&2; echo "test-smoke: expected 7 WARN, no FAIL" >&2; exit 1; }
has "Host nginx pending (§2.7): 7 check(s) shown as WARN"
has "Smoke test passed."
ok "SMOKE_HOST_NGINX_PENDING=1: the same 7 checks are WARN, named in the summary"

printf 'SMOKE_HOST_NGINX_PENDING=1\n' > "$tmp/pending.env"
smoke 0 SMOKE_ENV_FILE="$tmp/pending.env"
has "Host nginx pending (§2.7): 7 check(s)"
ok "the setting is read from .env too"

smoke 1 SMOKE_HOST_NGINX_PENDING=1 SMOKE_EXPECT_ENV=production
has "FAIL  health: environment is 'staging', expected production"
[ "$(count '  FAIL  ')" = 1 ] || { printf '%s\n' "$out" >&2; echo "test-smoke: expected 1 FAIL" >&2; exit 1; }
ok "with the setting, any other check still fails the run"

start_site applied
smoke 0 SMOKE_HOST_NGINX_PENDING=1
has "Reminder: the host nginx checks pass now. Remove SMOKE_HOST_NGINX_PENDING=1 from .env."
[ "$(count 'host nginx pending (§2.7)]')" = 0 ] || { echo "test-smoke: WARN with nginx applied" >&2; exit 1; }
ok "nginx applied and the setting still on: a reminder to remove it"

smoke 0
has "security headers present, one each (CSP allows Google Maps)"
printf '%s\n' "$out" | grep -q "Host nginx pending\|Reminder" && { echo "test-smoke: summary note without the setting" >&2; exit 1; }
ok "nginx applied, no setting: passes with no note"

# --- The full run (containers, worker, backups) with a stand-in docker: backup permissions ---
# The smoke test works from its checkout's root (version.json, .env): a stand-in checkout.
mkdir -p "$tmp/bin" "$tmp/stack/infra"
cp infra/smoke-test.sh "$tmp/stack/infra/"
cat > "$tmp/bin/docker" << 'FAKE'
#!/usr/bin/env bash
now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
case "$*" in
  "compose ps --format {{.Service}} {{.State}} {{.Health}}")
    printf '%s running healthy\n' api db web worker
    printf 'backup running healthy\n' ;;
  "compose ps --format {{.Service}}") printf '%s\n' api backup db web worker ;;
  "compose exec -T db sh -c "*) echo "$now|0" ;;
  "compose exec -T backup cat /backups/status.json")
    echo "{\"last_success\":\"$now\",\"database\":\"x\",\"database_bytes\":1,\"files\":\"y\",\"files_bytes\":1,\"remote\":\"skipped\"}" ;;
  "compose exec -T backup sh -c "*) [ -z "${FAKE_OPEN:-}" ] || echo "/backups/daily" ;;
esac
FAKE
chmod +x "$tmp/bin/docker"
printf '{\n  "version": "9.9.9"\n}\n' > "$tmp/stack/version.json"
printf 'APP_ENV=staging\nSMOKE_HOST_NGINX_PENDING=1\n' > "$tmp/stack/.env"
start_site applied
full() { # full <expected exit> <env...>: the whole smoke test, from a stand-in stack folder
  local want=$1 rc=0
  shift
  out=$(cd "$tmp/stack" && env PATH="$tmp/bin:$PATH" DOCKER_HOST=unix:///nonexistent \
    SMOKE_URL="http://127.0.0.1:$port" SMOKE_HTTP_URL="http://127.0.0.1:$port" "$@" \
    bash infra/smoke-test.sh 2>&1) || rc=$?
  [ "$rc" = "$want" ] || { printf '%s\n' "$out" >&2; echo "test-smoke: exit $rc, expected $want" >&2; exit 1; }
}
full 0
has "PASS  backup: copies and folders writable by their owner only"
ok "full run: owner-only backups pass"
full 1 FAKE_OPEN=1
has "FAIL  backup: writable by every user on this server: /backups/daily"
[ "$(count '  FAIL  ')" = 1 ] || { printf '%s\n' "$out" >&2; echo "test-smoke: expected 1 FAIL" >&2; exit 1; }
ok "full run: a backup folder writable by everyone fails the run"
