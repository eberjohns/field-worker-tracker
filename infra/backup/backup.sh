#!/bin/sh
# One backup: the database (pg_dump custom format, compressed) and the uploaded files
# (/storage), each encrypted with gpg (AES-256, BACKUP_PASSPHRASE). Keeps BACKUP_KEEP_DAILY
# daily and BACKUP_KEEP_WEEKLY weekly copies here, and copies them to BACKUP_REMOTE (rclone)
# when set. Writes /backups/status.json for the smoke test.
set -eu
set -o pipefail
[ -f /run/backup.env ] && . /run/backup.env

: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is not set}"
KEEP_DAILY=${BACKUP_KEEP_DAILY:-14}
KEEP_WEEKLY=${BACKUP_KEEP_WEEKLY:-8}
WEEKLY_DAY=${BACKUP_WEEKLY_DAY:-7} # 1 = Monday ... 7 = Sunday
DB=${PGDATABASE:-fw_db}
OUT=/backups
STAMP=$(date +%Y-%m-%d_%H%M)
mkdir -p "$OUT/daily" "$OUT/weekly"

PASSFILE=$(mktemp)
trap 'rm -f "$PASSFILE" "$OUT"/daily/.part-*' EXIT
printf %s "$BACKUP_PASSPHRASE" > "$PASSFILE"
encrypt() { gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$PASSFILE" \
  --symmetric --cipher-algo AES256 --compress-algo none -o "$1"; }

status() { # status <state> <message>
  now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  if [ "$1" = ok ]; then
    printf '{"last_success":"%s","database":"%s","database_bytes":%s,"files":"%s","files_bytes":%s,"remote":"%s"}\n' \
      "$now" "$DB_FILE" "$(wc -c < "$OUT/daily/$DB_FILE")" "$FILES_FILE" \
      "$(wc -c < "$OUT/daily/$FILES_FILE")" "$2" > "$OUT/status.json"
  else
    prev=$(sed -n 's/.*"last_success":"\([^"]*\)".*/\1/p' "$OUT/status.json" 2>/dev/null || true)
    printf '{"last_success":"%s","last_failure":"%s","error":"%s"}\n' "${prev:-}" "$now" "$2" \
      > "$OUT/status.json"
  fi
}
fail() { echo "backup: FAILED: $1" >&2; status failed "$1"; exit 1; }

echo "backup: $STAMP starting ($DB)"
DB_FILE="fwt-db-$STAMP.dump.gpg"
FILES_FILE="fwt-files-$STAMP.tar.gz.gpg"

pg_dump --format=custom --compress=6 --dbname="$DB" | encrypt "$OUT/daily/.part-$DB_FILE" \
  || fail "pg_dump of $DB"
# Check the copy can be read back before keeping it.
gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PASSFILE" -d \
  "$OUT/daily/.part-$DB_FILE" | pg_restore --list > /dev/null || fail "database copy unreadable"
mv "$OUT/daily/.part-$DB_FILE" "$OUT/daily/$DB_FILE"

tar -czf - -C /storage . | encrypt "$OUT/daily/.part-$FILES_FILE" || fail "files archive"
mv "$OUT/daily/.part-$FILES_FILE" "$OUT/daily/$FILES_FILE"

if [ "$(date +%u)" = "$WEEKLY_DAY" ]; then
  cp "$OUT/daily/$DB_FILE" "$OUT/daily/$FILES_FILE" "$OUT/weekly/"
fi

prune() { # prune <dir> <keep>
  for kind in db files; do
    # (An empty folder makes ls fail; that is fine here.)
    { ls -1t "$1"/fwt-"$kind"-*.gpg 2>/dev/null || true; } | tail -n +"$(($2 + 1))" \
      | xargs -r rm -f
  done
}
prune "$OUT/daily" "$KEEP_DAILY"
prune "$OUT/weekly" "$KEEP_WEEKLY"

REMOTE=skipped
if [ -n "${BACKUP_REMOTE:-}" ]; then
  # Mirror both folders: the remote keeps the same 14 daily + 8 weekly copies.
  if rclone sync "$OUT/daily" "$BACKUP_REMOTE/daily" --include 'fwt-*.gpg' \
     && rclone sync "$OUT/weekly" "$BACKUP_REMOTE/weekly" --include 'fwt-*.gpg'; then
    REMOTE=ok
  else
    REMOTE=failed
    echo "backup: WARNING: copy to $BACKUP_REMOTE failed; the local copy is kept" >&2
  fi
fi

status ok "$REMOTE"
echo "backup: done: $DB_FILE ($(wc -c < "$OUT/daily/$DB_FILE") bytes), $FILES_FILE; remote $REMOTE"
[ "$REMOTE" != failed ]
