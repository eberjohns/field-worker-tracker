#!/usr/bin/env bash
# Tests infra/deploy/deploy.sh without a server: a throwaway GitHub stand-in (a bare repository
# with releases and migrations), the two server checkouts, and a fake `docker` that records
# what it was asked to do. Run from anywhere: bash infra/deploy/test-deploy.sh (check.sh runs it).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
DEPLOY="$ROOT/infra/deploy/deploy.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com
export GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --global init.defaultBranch main
git config --global advice.detachedHead false

# --- Fake tools: docker (and flock, missing on some PCs) -------------------------------------
mkdir -p "$tmp/bin"
cat > "$tmp/bin/docker" << 'EOF'
#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
case "$*" in
  "compose up -d --build") [ -z "${FAKE_UP_FAIL:-}" ] || { echo "migrator exited 1"; exit 1; } ;;
  "compose ps --format "*) printf 'api=healthy\nweb=healthy\n' ;;
  "compose exec -T backup backup.sh predeploy "*)
    [ -z "${FAKE_BACKUP_FAIL:-}" ] || { echo "backup: FAILED: pg_dump of fw_db"; exit 1; }
    echo "backup: done: fwt-db-2031-01-01_0000-before-$7.dump.gpg (123 bytes), fwt-files-x; remote skipped" ;;
  "compose ps -q worker") echo "worker-container-id" ;;
  "inspect -f {{.State.StartedAt}} worker-container-id") echo "2031-01-01T00:00:05.123456789Z" ;;
  "compose exec -T api python tools/job_summary.py "*)
    [ -z "${FAKE_JOBS_FAIL:-}" ] || exit 1
    printf 'scheduler_started=2031-01-01T00:00Z
first_pass=done (last pass 2031-01-01T00:01Z)
' ;;
esac
exit 0
EOF
printf '#!/usr/bin/env bash\nexit 0\n' > "$tmp/bin/flock"
chmod +x "$tmp/bin/docker" "$tmp/bin/flock"
export PATH="$tmp/bin:$PATH" FAKE_LOG="$tmp/docker.log"

# --- GitHub stand-in: main with two releases, and a commit that is not on main ----------------
git init -q "$tmp/work"
cd "$tmp/work"
release() { # release <version> <migration>
  mkdir -p backend/migrations/versions infra
  printf '{\n  "version": "%s"\n}\n' "$1" > version.json
  touch "backend/migrations/versions/$2.py"
  # shellcheck disable=SC2016 # a stand-in smoke test, written as it is
  printf '#!/usr/bin/env bash\n[ -z "${FAKE_SMOKE_FAIL:-}" ] || { echo "  FAIL  health"; exit 1; }\necho "Smoke test passed."\n' > infra/smoke-test.sh
  git add -A && git commit -qm "release $1" && git tag -a "v$1" -m "v$1"
}
release 1.0.0 0001_first
C1=$(git rev-parse HEAD)
release 1.1.0 0002_second
C2=$(git rev-parse HEAD)
git tag -a v9.9.9 -m "a tag whose version.json says 1.1.0" "$C2"
git checkout -q -b side && echo x > side.txt && git add side.txt && git commit -qm side
SIDE=$(git rev-parse HEAD)
git checkout -q main
git clone -q --bare "$tmp/work" "$tmp/origin.git"
git -C "$tmp/origin.git" push -q "$tmp/origin.git" side 2> /dev/null || true

# --- The server: both stacks start on release 1.0.0. Staging is the client's server (project
# field-worker-tracker, the default), production a second server later -------------------------
server() { # server <folder> <.env lines>
  git clone -q "$tmp/origin.git" "$1"
  git -C "$1" checkout -q --detach "$C1"
  printf '%s\n' "$2" > "$1/.env"
}
server "$tmp/fwt-staging" $'COMPOSE_FILE=docker-compose.vps.yml\nCOMPOSE_PROJECT_NAME=field-worker-tracker\nAPP_ENV=staging\nFWT_DOMAIN=staging.example.com'
server "$tmp/fwt" $'COMPOSE_FILE=docker-compose.prod.yml\nFWT_DOMAIN=tracker.example.com'
export FWT_STAGING_DIR="$tmp/fwt-staging" FWT_PRODUCTION_DIR="$tmp/fwt"

failures=0
run() { # run <expect ok|fail> <text the output must contain> <deploy.sh args...>
  local expect=$1 needle=$2 out rc=0
  shift 2
  out=$(bash "$DEPLOY" "$@" 2>&1) || rc=$?
  if { [ "$expect" = ok ] && [ $rc -eq 0 ]; } || { [ "$expect" = fail ] && [ $rc -ne 0 ]; }; then
    if printf '%s' "$out" | grep -qF -- "$needle"; then
      printf '  ok    %-44s %s\n' "$*" "$needle"
      return
    fi
  fi
  printf '  FAIL  %s (exit %s, expected %s with "%s")\n%s\n' "$*" "$rc" "$expect" "$needle" \
    "$(printf '%s' "$out" | sed 's/^/        | /')"
  failures=$((failures + 1))
}
head_of() { git -C "$1" rev-parse HEAD; }
expect_eq() { # expect_eq <what> <got> <want>
  if [ "$2" = "$3" ]; then printf '  ok    %s\n' "$1"; else
    printf '  FAIL  %s: got %s, want %s\n' "$1" "$2" "$3"; failures=$((failures + 1)); fi
}

echo "deploy.sh:"
# Staging.
run fail "not on main" deploy staging "$SIDE"
run fail "40 hex" deploy staging main
run ok "OK: staging runs 1.1.0" deploy staging "$C2"
expect_eq "staging checked out the commit" "$(head_of "$tmp/fwt-staging")" "$C2"
run ok "last_ok_commit=$C2" status staging
run ok "first_pass=done" status staging
if grep -qF "compose exec -T api python tools/job_summary.py --since 2031-01-01T00:00:05Z" "$FAKE_LOG"; then
  echo "  ok    status passes the worker's start time to the job summary"
else
  echo "  FAIL  status did not pass the worker's start time"; failures=$((failures + 1))
fi
FAKE_JOBS_FAIL=1 run ok "jobs=unavailable" status staging
grep -q "compose exec -T backup" "$FAKE_LOG" && { echo "  FAIL  staging took a backup"; failures=$((failures + 1)); }
if grep -q "tag field-worker-tracker-backend:current field-worker-tracker-backend:previous" "$FAKE_LOG"; then
  echo "  ok    staging kept its images as :previous"
else
  echo "  FAIL  staging images not kept"; failures=$((failures + 1))
fi

# Staging with FWT_PREDEPLOY_BACKUP=1 (the client's server): a backup first, named after the
# version and commit; no backup, no deploy; never back past a migration.
printf 'FWT_PREDEPLOY_BACKUP=1\n' >> "$tmp/fwt-staging/.env"
: > "$FAKE_LOG"
FAKE_BACKUP_FAIL=1 run fail "backup before the deploy failed; nothing was changed" deploy staging "$C2"
expect_eq "staging: a failed backup changes nothing" "$(head_of "$tmp/fwt-staging")" "$C2"
run fail "lacks 1 migration(s)" deploy staging "$C1"
run ok "OK: staging runs 1.1.0" deploy staging "$C2"
if grep -q "backup.sh predeploy v1.1.0-${C2:0:12}" "$FAKE_LOG"; then
  echo "  ok    staging took a backup first (FWT_PREDEPLOY_BACKUP=1)"
else
  echo "  FAIL  staging took no backup with FWT_PREDEPLOY_BACKUP=1"; failures=$((failures + 1))
fi

# Production: the folder must be production's.
cp "$tmp/fwt/.env" "$tmp/env.prod"
printf 'COMPOSE_PROJECT_NAME=fwt-staging\n' >> "$tmp/fwt/.env"
run fail "expected fwt" deploy production v1.1.0
cp "$tmp/env.prod" "$tmp/fwt/.env"
printf 'APP_ENV=staging\n' >> "$tmp/fwt/.env"
run fail "expected production" deploy production v1.1.0
cp "$tmp/env.prod" "$tmp/fwt/.env"

# Production: tags, the backup first, the failures.
run fail "release tag vX.Y.Z" deploy production "$C2"
run fail "version.json says 1.1.0" deploy production v9.9.9
FAKE_BACKUP_FAIL=1 run fail "backup before the deploy failed; nothing was changed" deploy production v1.1.0
expect_eq "a failed backup changes nothing" "$(head_of "$tmp/fwt")" "$C1"
: > "$FAKE_LOG"
FAKE_UP_FAIL=1 run fail "Before this deploy: 1.0.0" deploy production v1.1.0
run ok "last_result=failed" status production
run ok "last_ok_ref=before-pipeline" status production
# The retry still knows what ran before the failed attempt.
run ok "adds 1 database migration" deploy production v1.1.0
if grep -q "backup.sh predeploy v1.1.0" "$FAKE_LOG"; then
  echo "  ok    production took a backup before the deploy"
else
  echo "  FAIL  no backup before the deploy"; failures=$((failures + 1))
fi
run ok "last_ok_ref=v1.1.0" status production
run fail "lacks 1 migration(s)" deploy production v1.0.0
expect_eq "going back past a migration changes nothing" "$(head_of "$tmp/fwt")" "$C2"
FAKE_SMOKE_FAIL=1 run fail "FAILED: the smoke test" deploy production v1.1.0

# A checkout with local changes is refused.
echo '{}' > "$tmp/fwt/version.json"
run fail "local changes" deploy production v1.1.0
git -C "$tmp/fwt" checkout -q -- version.json

if [ "$failures" -eq 0 ]; then echo "deploy.sh: all checks passed"; else
  echo "deploy.sh: $failures check(s) failed"; exit 1; fi
