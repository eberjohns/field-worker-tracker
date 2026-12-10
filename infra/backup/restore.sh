#!/bin/sh
# Restore from a backup made by backup.sh (runbook 11 §5; runbook 12 §13).
#
#   restore.sh list                         backups on this server
#   restore.sh drill [db-backup]            restore into a scratch database, compare row
#                                           counts with the live one, drop it (default: newest)
#   restore.sh database <db-backup> [db]    restore into an EMPTY database (default fw_db);
#                                           stop api and worker first
#   restore.sh files <files-backup>         unpack uploaded files into an EMPTY /storage
#   restore.sh fetch <file>                 copy a backup from BACKUP_REMOTE to /backups/remote
#
# A backup name may be a path or a file name in /backups/daily, /backups/weekly,
# /backups/predeploy (taken before each production deploy) or /backups/remote.
set -eu
set -o pipefail
[ -f /run/backup.env ] && . /run/backup.env
: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is not set}"

PASSFILE=$(mktemp)
trap 'rm -f "$PASSFILE"' EXIT
printf %s "$BACKUP_PASSPHRASE" > "$PASSFILE"
decrypt() { gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PASSFILE" -d "$1"; }

find_backup() {
  for p in "$1" /backups/daily/"$1" /backups/weekly/"$1" /backups/predeploy/"$1" \
           /backups/remote/"$1"; do
    [ -f "$p" ] && { echo "$p"; return; }
  done
  echo "restore: no backup named $1" >&2; exit 1
}

newest_db() { { ls -1t /backups/daily/fwt-db-*.gpg 2>/dev/null || true; } | head -n 1; }

user_tables() { # number of application tables in a database
  psql -X -At -d "$1" -c "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'spatial_ref_sys'"
}

restore_db() { # restore_db <file> <database>
  if psql -X -q -d postgres -tc "SELECT 1 FROM pg_database WHERE datname = '$2'" | grep -q 1; then
    n=$(user_tables "$2")
    if [ "$n" != 0 ]; then
      echo "restore: database $2 already has $n tables; restore only into an empty database" >&2
      exit 1
    fi
    busy=$(psql -X -At -d postgres -c \
      "SELECT count(*) FROM pg_stat_activity WHERE datname = '$2' AND pid <> pg_backend_pid()")
    if [ "$busy" != 0 ]; then
      echo "restore: $busy connection(s) to $2; stop api and worker first" >&2
      exit 1
    fi
    # Empty, but the PostGIS image's first start added extensions (PostGIS, topology, tiger
    # geocoder) that the backup brings again: start from a clean database.
    psql -X -q -d postgres -c "DROP DATABASE \"$2\""
  fi
  psql -X -q -d postgres -c "CREATE DATABASE \"$2\" TEMPLATE template0"
  echo "restore: $1 -> $2"
  decrypt "$1" | pg_restore --exit-on-error --single-transaction --dbname="$2"
}

counts() { # counts <database>: rows in the main tables
  psql -X -At -d "$1" -c "SELECT 'users', count(*) FROM users UNION ALL
    SELECT 'employees', count(*) FROM employees UNION ALL
    SELECT 'worksites', count(*) FROM worksites UNION ALL
    SELECT 'attendance_records', count(*) FROM attendance_records UNION ALL
    SELECT 'payroll_runs', count(*) FROM payroll_runs UNION ALL
    SELECT 'audit_logs', count(*) FROM audit_logs UNION ALL
    SELECT 'alembic_version', count(*) FROM alembic_version"
}

case "${1:-}" in
  list)
    ls -lh /backups/daily /backups/weekly /backups/predeploy 2>/dev/null
    [ -d /backups/remote ] && ls -lh /backups/remote
    [ -f /backups/status.json ] && { echo; echo "status:"; cat /backups/status.json; }
    ;;
  drill)
    file=$(find_backup "${2:-$(newest_db)}")
    drill=fw_restore_drill
    psql -X -q -d postgres -c "DROP DATABASE IF EXISTS $drill"
    restore_db "$file" "$drill"
    counts "$drill" > /tmp/drill.txt
    counts "${PGDATABASE:-fw_db}" > /tmp/live.txt
    echo "restore: rows per table (in the backup / live now; live may have grown since):"
    paste -d'|' /tmp/drill.txt /tmp/live.txt \
      | awk -F'|' '{ printf "  %-20s %10s / %s\n", $1, $2, $4 }'
    psql -X -q -d postgres -c "DROP DATABASE $drill"
    echo "restore: drill OK ($file restored, checked and dropped)"
    ;;
  database)
    [ -n "${2:-}" ] || { echo "usage: restore.sh database <db-backup> [database]" >&2; exit 2; }
    restore_db "$(find_backup "$2")" "${3:-${PGDATABASE:-fw_db}}"
    echo "restore: database restored; start api and worker again (runbook 11 §5.5)"
    ;;
  files)
    [ -n "${2:-}" ] || { echo "usage: restore.sh files <files-backup>" >&2; exit 2; }
    file=$(find_backup "$2")
    if [ -n "$(ls -A /storage 2>/dev/null | grep -v '^archives$' || true)" ] \
       || [ -n "$(ls -A /storage/archives 2>/dev/null || true)" ]; then
      echo "restore: /storage is not empty; restore files only into an empty volume" >&2
      exit 1
    fi
    decrypt "$file" | tar -xzf - -C /storage
    echo "restore: files restored into /storage"
    ;;
  fetch)
    [ -n "${BACKUP_REMOTE:-}" ] || { echo "restore: BACKUP_REMOTE is not set" >&2; exit 1; }
    mkdir -p /backups/remote
    rclone copy "$BACKUP_REMOTE/daily/$2" /backups/remote/ 2>/dev/null \
      || rclone copy "$BACKUP_REMOTE/weekly/$2" /backups/remote/ 2>/dev/null \
      || rclone copy "$BACKUP_REMOTE/predeploy/$2" /backups/remote/
    ls -l "/backups/remote/$2"
    ;;
  *)
    sed -n '2,15p' "$0"; exit 2 ;;
esac
