#!/bin/sh
# One backup: the database (pg_dump custom format, compressed) and the uploaded files
# (/storage), each encrypted with gpg (AES-256, BACKUP_PASSPHRASE). Keeps BACKUP_KEEP_DAILY
# daily and BACKUP_KEEP_WEEKLY weekly copies here, and copies them to BACKUP_REMOTE (rclone)
# when set. Writes /backups/status.json for the smoke test, and records the run in the app's
# scheduled_job_runs as the job "backup", so the Admin dashboard and Settings > System show a
# failed or late backup (audit REL-2, owner 16 Dec 2026).
#
#   backup.sh                      the daily backup (cron)
#   backup.sh predeploy <label>    a backup just before a deploy (runbook 11 §5.1):
#                                  in /backups/predeploy, named after the release it precedes,
#                                  BACKUP_KEEP_PREDEPLOY kept (default 5); the daily ones are
#                                  not touched
set -eu
set -o pipefail
# Owner-only copies and folders. Run through `docker compose exec` (a backup by hand, or the deploy
# script's backup first), this script doesn't get the entrypoint's umask: on the client's server
# the copies came out 666 in 777 folders, which any user there could delete or replace (11 Dec 2026).
umask 077
[ -f /run/backup.env ] && . /run/backup.env

: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is not set}"
SET=${1:-daily}
case "$SET" in
  daily) LABEL= ;;
  predeploy)
    LABEL=$(printf %s "${2:-}" | tr -c 'A-Za-z0-9._-' '_')
    [ -n "$LABEL" ] || { echo "backup: usage: backup.sh predeploy <label>" >&2; exit 2; } ;;
  *) echo "backup: unknown set '$SET' (daily or predeploy)" >&2; exit 2 ;;
esac
KEEP_PREDEPLOY=${BACKUP_KEEP_PREDEPLOY:-5}
KEEP_DAILY=${BACKUP_KEEP_DAILY:-14}
KEEP_WEEKLY=${BACKUP_KEEP_WEEKLY:-8}
WEEKLY_DAY=${BACKUP_WEEKLY_DAY:-7} # 1 = Monday ... 7 = Sunday
DB=${PGDATABASE:-fw_db}
OUT=/backups
STAMP=$(date +%Y-%m-%d_%H%M)
STARTED=$(date -u +%Y-%m-%dT%H:%M:%SZ)
mkdir -p "$OUT/daily" "$OUT/weekly" "$OUT/predeploy"
DIR="$OUT/daily"
[ "$SET" = predeploy ] && DIR="$OUT/predeploy"

PASSFILE=$(mktemp)
trap 'rm -f "$PASSFILE" "$DIR"/.part-*' EXIT
printf %s "$BACKUP_PASSPHRASE" > "$PASSFILE"
encrypt() { gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$PASSFILE" \
  --symmetric --cipher-algo AES256 --compress-algo none -o "$1"; }

status() { # status <state> <message>
  now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  if [ "$1" = ok ]; then
    printf '{"last_success":"%s","database":"%s","database_bytes":%s,"files":"%s","files_bytes":%s,"remote":"%s"}\n' \
      "$now" "$DB_FILE" "$(wc -c < "$DIR/$DB_FILE")" "$FILES_FILE" \
      "$(wc -c < "$DIR/$FILES_FILE")" "$2" > "$OUT/status.json"
  else
    prev=$(sed -n 's/.*"last_success":"\([^"]*\)".*/\1/p' "$OUT/status.json" 2>/dev/null || true)
    printf '{"last_success":"%s","last_failure":"%s","error":"%s"}\n' "${prev:-}" "$now" "$2" \
      > "$OUT/status.json"
  fi
}
# record ok <remote> | record failed <step>: the run in scheduled_job_runs (job "backup"). psql
# reads the SQL from stdin so the values go in as quoted variables. Never fails the backup:
# when the database is down the backup has failed anyway, and the dashboard then shows it late.
record() {
  rec_warn() { echo "backup: WARNING: could not record this run in the app" >&2; }
  if [ "$1" = ok ]; then
    db_bytes=$(wc -c < "$DIR/$DB_FILE")
    files_bytes=$(wc -c < "$DIR/$FILES_FILE")
    psql -X -q -v ON_ERROR_STOP=1 --dbname="$DB" -v started="$STARTED" -v bset="$SET" \
      -v remote="$2" -v db_bytes="$db_bytes" -v files_bytes="$files_bytes" \
      >/dev/null 2>&1 <<'SQL' || rec_warn
INSERT INTO scheduled_job_runs
  (job_name, last_started_at, last_success_at, last_result, last_error, success_count)
VALUES ('backup', :'started', now(),
  jsonb_build_object('set', :'bset', 'remote', :'remote',
    'database_bytes', (:'db_bytes')::bigint, 'files_bytes', (:'files_bytes')::bigint),
  NULL, 1)
ON CONFLICT (job_name) DO UPDATE SET
  last_started_at = EXCLUDED.last_started_at, last_success_at = EXCLUDED.last_success_at,
  last_result = EXCLUDED.last_result, last_error = NULL,
  success_count = scheduled_job_runs.success_count + 1;
SQL
  else
    psql -X -q -v ON_ERROR_STOP=1 --dbname="$DB" -v started="$STARTED" -v step="$2" \
      >/dev/null 2>&1 <<'SQL' || rec_warn
INSERT INTO scheduled_job_runs
  (job_name, last_started_at, last_failure_at, last_error, success_count)
VALUES ('backup', :'started', now(), :'step', 0)
ON CONFLICT (job_name) DO UPDATE SET
  last_started_at = EXCLUDED.last_started_at, last_failure_at = EXCLUDED.last_failure_at,
  last_error = EXCLUDED.last_error;
SQL
  fi
}
fail() { echo "backup: FAILED: $1" >&2; status failed "$1"; record failed "$1"; exit 1; }

echo "backup: $STAMP starting ($DB, $SET${LABEL:+ before $LABEL})"
DB_FILE="fwt-db-$STAMP${LABEL:+-before-$LABEL}.dump.gpg"
FILES_FILE="fwt-files-$STAMP${LABEL:+-before-$LABEL}.tar.gz.gpg"

pg_dump --format=custom --compress=6 --dbname="$DB" | encrypt "$DIR/.part-$DB_FILE" \
  || fail "pg_dump of $DB"
# Check the copy can be read back before keeping it: decrypt it and turn ALL of it into SQL,
# thrown away. (`pg_restore --list` read only the table of contents and stopped reading, so gpg
# hit a closed pipe and, with pipefail, every copy over 64 KB failed: v1.67.0.)
gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PASSFILE" -d \
  "$DIR/.part-$DB_FILE" | pg_restore --file=/dev/null || fail "database copy unreadable"
mv "$DIR/.part-$DB_FILE" "$DIR/$DB_FILE"

tar -czf - -C /storage . | encrypt "$DIR/.part-$FILES_FILE" || fail "files archive"
mv "$DIR/.part-$FILES_FILE" "$DIR/$FILES_FILE"

if [ "$SET" = daily ] && [ "$(date +%u)" = "$WEEKLY_DAY" ]; then
  cp "$OUT/daily/$DB_FILE" "$OUT/daily/$FILES_FILE" "$OUT/weekly/"
fi

prune() { # prune <dir> <keep>
  for kind in db files; do
    # (An empty folder makes ls fail; that is fine here.)
    { ls -1t "$1"/fwt-"$kind"-*.gpg 2>/dev/null || true; } | tail -n +"$(($2 + 1))" \
      | xargs -r rm -f
  done
}
if [ "$SET" = predeploy ]; then
  prune "$OUT/predeploy" "$KEEP_PREDEPLOY"
else
  prune "$OUT/daily" "$KEEP_DAILY"
  prune "$OUT/weekly" "$KEEP_WEEKLY"
fi

REMOTE=skipped
if [ -n "${BACKUP_REMOTE:-}" ]; then
  # Mirror both folders: the remote keeps the same 14 daily + 8 weekly copies.
  if rclone sync "$OUT/daily" "$BACKUP_REMOTE/daily" --include 'fwt-*.gpg' \
     && rclone sync "$OUT/weekly" "$BACKUP_REMOTE/weekly" --include 'fwt-*.gpg' \
     && rclone sync "$OUT/predeploy" "$BACKUP_REMOTE/predeploy" --include 'fwt-*.gpg'; then
    REMOTE=ok
  else
    REMOTE=failed
    echo "backup: WARNING: copy to $BACKUP_REMOTE failed; the local copy is kept" >&2
  fi
fi

status ok "$REMOTE"
record ok "$REMOTE"
echo "backup: done: $DB_FILE ($(wc -c < "$DIR/$DB_FILE") bytes), $FILES_FILE; remote $REMOTE"
[ "$REMOTE" != failed ]
