#!/usr/bin/env bash
# Tests fwt-deploy-gate: what it lets through, to which folder, and what it refuses.
# Run from the repository root: bash infra/deploy/test-gate.sh (CI runs it via check.sh).
set -euo pipefail
cd "$(dirname "$0")/../.."

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for stack in staging production; do
  mkdir -p "$tmp/$stack/infra/deploy"
  # A stand-in deploy.sh that only says where it ran and with what.
  printf '#!/usr/bin/env bash\necho "%s $*"\n' "$stack" > "$tmp/$stack/infra/deploy/deploy.sh"
done
export FWT_STAGING_DIR="$tmp/staging" FWT_PRODUCTION_DIR="$tmp/production"
# The deploy runs as this user (on the server: fielddev), so no sudo here.
FWT_RUN_AS=$(id -un)
export FWT_RUN_AS

failures=0
sha=0123456789abcdef0123456789abcdef01234567
check() { # check <request> <expected output, or REFUSED>
  local got
  got=$(SSH_ORIGINAL_COMMAND="$1" bash infra/deploy/fwt-deploy-gate 2> /dev/null) || got=REFUSED
  if [ "$got" = "$2" ]; then
    printf '  ok    %-60s -> %s\n' "'$1'" "$2"
  else
    printf '  FAIL  %-60s -> %s (expected %s)\n' "'$1'" "$got" "$2"
    failures=$((failures + 1))
  fi
}

echo "fwt-deploy-gate:"
check "deploy staging $sha" "staging deploy staging $sha"
check "deploy production v1.57.0" "production deploy production v1.57.0"
check "status staging" "staging status staging"
check "status production" "production status production"

check "" REFUSED
check "deploy" REFUSED
check "deploy staging" REFUSED
check "deploy staging main" REFUSED
check "deploy staging ${sha:0:12}" REFUSED
check "deploy staging ${sha^^}" REFUSED
check "deploy production 1.57.0" REFUSED
check "deploy production v1.57" REFUSED
check "deploy production $sha" REFUSED
check "deploy staging v1.57.0" REFUSED
check "deploy qa v1.57.0" REFUSED
check "status staging extra" REFUSED
check "deploy staging $sha extra" REFUSED
check "deploy staging $sha; rm -rf /" REFUSED
check "deploy staging \$(id)" REFUSED
check "deploy  staging $sha" REFUSED
check "bash -i" REFUSED
check "rollback production v1.56.0" REFUSED
check "status ../../etc" REFUSED
check "deploy production v1.57.0
status staging" REFUSED

if [ "$failures" -eq 0 ]; then echo "fwt-deploy-gate: all checks passed"; else
  echo "fwt-deploy-gate: $failures check(s) failed"; exit 1; fi
