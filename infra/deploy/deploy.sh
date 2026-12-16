#!/usr/bin/env bash
# Deploys one stack on this server (runbook 11 §6). GitHub Actions runs it through the forced
# command `fwt-deploy-gate`; the operator can run it by hand, from the checkout, as the user that
# runs Docker (on the client's server: sudo -n -u fielddev bash infra/deploy/deploy.sh ...):
#
#   bash infra/deploy/deploy.sh deploy staging <commit>       a commit on main (40 hex characters)
#   bash infra/deploy/deploy.sh deploy production <vX.Y.Z>    a release tag on main
#   bash infra/deploy/deploy.sh status staging|production
#
# `status` also prints the scheduled jobs' state (statuses, times and one-off jobs' counts; no
# names or IDs): the deploy workflows poll it after a deploy until the worker's first pass has
# finished (up to 10 minutes) and put it in the run's summary (owner, 16 Dec 2026).
#
# A deploy, in order; it stops at the first problem:
#   1. one deploy per stack at a time (a lock);
#   2. checks the target: on main; for production a tag whose version.json has the same version;
#      never back past a database migration (that is runbook 11 §4, by hand);
#   3. a backup first (backup.sh predeploy <target>): always for production, and for staging when
#      its .env says FWT_PREDEPLOY_BACKUP=1 (the client's server does); no backup, no deploy;
#   4. keeps the running images as :previous, checks the target out (detached HEAD), then
#      `docker compose up -d --build` (the migrator runs the migrations before the API starts);
#   5. waits for the api and web health checks, then runs infra/smoke-test.sh;
#   6. records the result in .deploy/ (git-ignored) and prints a short report.
# It never rolls back by itself: on a failure it prints the way back (runbook 11 §4).
#
# Staging is the client's server for now (DEC-84): the checkout in
# /opt/landscape-sme/modules/field-tracker/field-worker-tracker, Compose project
# field-worker-tracker, run as fielddev (rootless Docker). Production (/srv/fwt, project fwt)
# waits for a second hostname. FWT_STAGING_DIR, FWT_PRODUCTION_DIR and FWT_STAGING_PROJECT
# override them (tests). The full output of each deploy is in <folder>/.deploy/logs/.
set -euo pipefail

# Rootless Docker: the user's own socket, when nobody set DOCKER_HOST.
uid=$(id -u)
if [ -z "${DOCKER_HOST:-}" ] && [ -S "/run/user/$uid/docker.sock" ]; then
  export DOCKER_HOST="unix:///run/user/$uid/docker.sock"
fi
STAGING_DIR_DEFAULT=/opt/landscape-sme/modules/field-tracker/field-worker-tracker

say() { printf 'deploy: %s\n' "$*"; }
die() { printf 'deploy: FAILED: %s\n' "$*" >&2; exit 1; }

stack_dir() {
  case "$1" in
    staging) echo "${FWT_STAGING_DIR:-$STAGING_DIR_DEFAULT}" ;;
    production) echo "${FWT_PRODUCTION_DIR:-/srv/fwt}" ;;
    *) return 1 ;;
  esac
}

env_value() { grep -E "^$1=" .env 2>/dev/null | tail -n 1 | cut -d= -f2- || true; }

version_at() { # the version in version.json at a commit
  git show "$1:version.json" 2>/dev/null | sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' | head -n 1
}

status() {
  local dir
  dir=$(stack_dir "$1") || die "unknown stack '$1' (staging or production)"
  cd "$dir" 2>/dev/null || die "no folder $dir"
  echo "stack=$1"
  echo "running_commit=$(git rev-parse HEAD)"
  echo "running_version=$(version_at HEAD)"
  [ -f .deploy/last ] && cat .deploy/last
  [ -f .deploy/last-ok ] && cat .deploy/last-ok
  jobs_summary
  return 0
}

jobs_summary() { # the scheduled jobs, read in the api container (backend/tools/job_summary.py)
  local worker started=''
  worker=$(docker compose ps -q worker 2>/dev/null || true)
  if [ -n "$worker" ]; then
    started=$(docker inspect -f '{{.State.StartedAt}}' "$worker" 2>/dev/null || true)
    [ -z "$started" ] || started="${started%%.*}Z" # 2026-12-16T14:20:05.123456789Z -> ...05Z
  fi
  docker compose exec -T api python tools/job_summary.py ${started:+--since "$started"}     2>/dev/null || echo "jobs=unavailable"
}

# --- deploy: the variables below are shared by the helper functions --------------------------
STACK='' TARGET='' DIR='' PROJECT='' LOG='' COMMIT='' PREV='' PREV_VERSION='' NEW_VERSION=''
ADDED=0 BACKUP_FILE=''

record() { # record ok|failed
  local now
  now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  printf 'last_ref=%s\nlast_commit=%s\nlast_version=%s\nlast_result=%s\nlast_at=%s\n' \
    "$TARGET" "$COMMIT" "$NEW_VERSION" "$1" "$now" > .deploy/last
  if [ "$1" = ok ]; then
    printf 'last_ok_ref=%s\nlast_ok_commit=%s\nlast_ok_version=%s\nlast_ok_at=%s\n' \
      "$TARGET" "$COMMIT" "$NEW_VERSION" "$now" > .deploy/last-ok
  fi
  printf '%s %s %s %s %s %s\n' "$now" "$STACK" "$TARGET" "$COMMIT" "$NEW_VERSION" "$1" \
    >> .deploy/history
}

way_back() {
  echo
  echo "The way back (runbook 11 §4). Before this deploy: $PREV_VERSION (commit ${PREV:0:12})."
  if [ "$STACK" = production ]; then
    echo "  - Run the 'Deploy production' workflow with v$PREV_VERSION (or, here:"
    echo "    bash infra/deploy/deploy.sh deploy production v$PREV_VERSION)."
    if [ "$ADDED" -gt 0 ]; then
      echo "  - This release adds $ADDED database migration(s). If they ran, going back is refused:"
      echo "    restore the backup taken before this deploy (${BACKUP_FILE:-see predeploy/},"
      echo "    runbook 11 §5.5), then deploy v$PREV_VERSION by hand (runbook 11 §4)."
    fi
  else
    echo "  - Merge a fix to main (staging deploys it by itself), or here:"
    echo "    bash infra/deploy/deploy.sh deploy staging $PREV"
    if [ "$ADDED" -gt 0 ]; then
      echo "  - This deploy adds $ADDED database migration(s): going back to $PREV_VERSION is refused"
      echo "    once they ran. Restore the backup taken before it (${BACKUP_FILE:-predeploy/},"
      echo "    runbook 11 §5.5), then deploy $PREV_VERSION by hand (runbook 11 §4)."
    fi
  fi
  echo "  - The images before this deploy are kept as $PROJECT-backend:previous and"
  echo "    $PROJECT-web:previous (runbook 11 §4)."
}

failed() { # failed <what>; after the checkout
  record failed
  echo
  say "last lines of the log ($DIR/$LOG):"
  tail -n 30 "$LOG" | sed 's/^/  | /'
  printf 'deploy: FAILED: %s\n' "$1" >&2
  way_back
  exit 1
}

wait_healthy() {
  local wait=${FWT_DEPLOY_WAIT:-300} deadline states
  deadline=$(( $(date +%s) + wait ))
  while :; do
    states=$(docker compose ps --format '{{.Service}}={{.Health}}' api web 2>/dev/null \
      | sort | tr '\n' ' ')
    case "$states" in *"api=healthy"*"web=healthy"*) return 0 ;; esac
    if [ "$(date +%s)" -ge "$deadline" ]; then
      say "not healthy after ${wait}s: ${states:-no containers}"
      return 1
    fi
    sleep 5
  done
}

deploy() {
  STACK=$1 TARGET=$2
  case "$STACK" in
    staging)
      [[ $TARGET =~ ^[0-9a-f]{40}$ ]] \
        || die "staging takes a full commit id (40 hex characters), not '$TARGET'"
      PROJECT=${FWT_STAGING_PROJECT:-field-worker-tracker} ;;
    production)
      [[ $TARGET =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] \
        || die "production takes a release tag vX.Y.Z, not '$TARGET'"
      PROJECT=fwt ;;
    *) die "unknown stack '$STACK' (staging or production)" ;;
  esac
  DIR=$(stack_dir "$STACK")
  cd "$DIR" 2>/dev/null || die "no folder $DIR (runbook 11 §1)"
  [ -f .env ] || die "$DIR/.env is missing (runbook 11 §2.5)"

  # The folder must hold the stack it is called for: never staging code in production's folder.
  local name env
  name=$(env_value COMPOSE_PROJECT_NAME) env=$(env_value APP_ENV)
  if [ "$STACK" = production ]; then name=${name:-fwt} env=${env:-production}; fi
  [ "$name" = "$PROJECT" ] || die "$DIR/.env has COMPOSE_PROJECT_NAME=$name, expected $PROJECT"
  [ "$env" = "$STACK" ] || die "$DIR/.env has APP_ENV=$env, expected $STACK"

  mkdir -p .deploy/logs
  exec 9> .deploy/lock
  flock -n 9 || die "another deploy of $STACK is running"
  LOG=".deploy/logs/$(date -u +%Y%m%dT%H%M%SZ)-$STACK.log"
  : > "$LOG"
  # Keep the last 50 logs.
  { ls -1t .deploy/logs/*.log 2>/dev/null || true; } | tail -n +51 | xargs -r rm -f

  [ -z "$(git status --porcelain --untracked-files=no)" ] \
    || die "$DIR has local changes to tracked files (git status); a deploy needs a clean checkout"

  # 2. The target.
  say "fetching from GitHub"
  git fetch --quiet origin main >> "$LOG" 2>&1 \
    || die "git fetch failed: can this server reach GitHub? (log $DIR/$LOG)"
  if [ "$STACK" = production ]; then
    # No --force: a tag that was moved on GitHub after this server fetched it is refused.
    git fetch --quiet origin "refs/tags/$TARGET:refs/tags/$TARGET" >> "$LOG" 2>&1 \
      || die "tag $TARGET: not on GitHub, or it differs from this server's copy"
    COMMIT=$(git rev-parse "$TARGET^{commit}")
    [ "$(version_at "$COMMIT")" = "${TARGET#v}" ] \
      || die "tag $TARGET points to a commit whose version.json says $(version_at "$COMMIT")"
  else
    git cat-file -e "$TARGET^{commit}" 2>/dev/null || die "commit $TARGET is not on GitHub"
    COMMIT=$TARGET
  fi
  git merge-base --is-ancestor "$COMMIT" origin/main || die "$TARGET is not on main"

  # "Before" is the last successful deploy; after a failed one the checkout is already on the
  # failed commit, whose migrations may have run too: going back checks against both.
  local head removed
  head=$(git rev-parse HEAD)
  if [ ! -f .deploy/last-ok ]; then # the first deploy by this script: what runs now is the start
    printf 'last_ok_ref=before-pipeline\nlast_ok_commit=%s\nlast_ok_version=%s\nlast_ok_at=unknown\n' \
      "$head" "$(version_at "$head")" > .deploy/last-ok
  fi
  PREV=$(sed -n 's/^last_ok_commit=//p' .deploy/last-ok 2> /dev/null || true)
  git cat-file -e "${PREV:-x}^{commit}" 2> /dev/null || PREV=$head
  PREV_VERSION=$(version_at "$PREV")
  NEW_VERSION=$(version_at "$COMMIT")
  say "$STACK: $PREV_VERSION (${PREV:0:12}) -> $NEW_VERSION (${COMMIT:0:12})"
  [ "$head" = "$PREV" ] || say "the last deploy, of $(version_at "$head") (${head:0:12}), failed"
  removed=$( { git diff --name-only --diff-filter=D "$PREV" "$COMMIT" -- backend/migrations/versions
               git diff --name-only --diff-filter=D "$head" "$COMMIT" -- backend/migrations/versions
             } | sort -u | wc -l)
  ADDED=$(git diff --name-only --diff-filter=A "$PREV" "$COMMIT" -- backend/migrations/versions \
    | wc -l)
  [ "$removed" -eq 0 ] || die "$TARGET is older than the database: it lacks $removed migration(s)
that already ran. Going back past a migration is done by hand: runbook 11 §4 (restore the
backup taken before the deploy). Nothing was changed."
  [ "$ADDED" -eq 0 ] || say "this release adds $ADDED database migration(s); they run first"

  # 3. A backup before anything changes: production always, staging when its .env asks.
  if [ "$STACK" = production ] || [ "$(env_value FWT_PREDEPLOY_BACKUP)" = 1 ]; then
    say "backup before the deploy"
    local out rc=0
    # Named after what it precedes: the tag, or for staging the version and the commit.
    local label=$TARGET
    [ "$STACK" = staging ] && label="v$NEW_VERSION-${COMMIT:0:12}"
    out=$(docker compose exec -T backup backup.sh predeploy "$label" 2>&1) || rc=$?
    printf '%s\n' "$out" >> "$LOG"
    BACKUP_FILE=$(printf '%s\n' "$out" | sed -n 's/^backup: done: \([^ ]*\) .*/\1/p' | tail -n 1)
    [ -n "$BACKUP_FILE" ] \
      || die "the backup before the deploy failed; nothing was changed (log $DIR/$LOG)"
    [ "$rc" -eq 0 ] || say "WARNING: the off-server copy of the backup failed; the local one is kept"
    say "backup: predeploy/$BACKUP_FILE"
  fi

  # 4. Keep the running images, check the target out, build and start.
  local img
  for img in backend web; do
    if docker image inspect "$PROJECT-$img:current" > /dev/null 2>&1; then
      docker tag "$PROJECT-$img:current" "$PROJECT-$img:previous"
    fi
  done
  git checkout --quiet --detach "$COMMIT"
  say "building and starting (5 to 10 minutes when the backend changed)"
  docker compose up -d --build >> "$LOG" 2>&1 \
    || failed "docker compose up (a failed migration stops here: docker compose logs migrator)"

  # 5. Health, then the smoke test.
  wait_healthy || failed "the api and web containers did not become healthy"
  echo
  bash infra/smoke-test.sh 2>&1 | tee -a "$LOG" || failed "the smoke test"
  echo

  # 6. Done.
  record ok
  docker image prune -f > /dev/null 2>&1 || true
  say "OK: $STACK runs $NEW_VERSION (${COMMIT:0:12}) at https://$(env_value FWT_DOMAIN)/"
}

main() {
  case "${1:-}" in
    deploy) [ $# -eq 3 ] || die "usage: deploy.sh deploy staging|production <target>"
            deploy "$2" "$3" ;;
    status) [ $# -eq 2 ] || die "usage: deploy.sh status staging|production"
            status "$2" ;;
    *) die "usage: deploy.sh deploy staging <commit> | deploy production <vX.Y.Z> | status <stack>" ;;
  esac
}

# Everything runs from main(): bash has read the whole file before `git checkout` replaces it.
main "$@"
