#!/bin/sh
# Starts the daily backup schedule, or runs a one-off command:
#   crond (default)        backup.sh at BACKUP_CRON (site time, TZ)
#   backup.sh | restore.sh ...
set -eu

# Cron jobs don't see the container's environment: save what the scripts need (owner-only).
umask 077
{
  for v in PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE BACKUP_PASSPHRASE BACKUP_REMOTE \
           BACKUP_KEEP_DAILY BACKUP_KEEP_WEEKLY BACKUP_KEEP_PREDEPLOY BACKUP_WEEKLY_DAY \
           RCLONE_CONFIG TZ; do
    eval "val=\${$v:-}"
    printf "export %s='%s'\n" "$v" "$(printf %s "$val" | sed "s/'/'\\''/g")"
  done
} > /run/backup.env

if [ "${1:-crond}" = "crond" ]; then
  : "${BACKUP_CRON:=30 2 * * *}"
  echo "$BACKUP_CRON /usr/local/bin/backup.sh > /proc/1/fd/1 2>&1" > /etc/crontabs/root
  echo "backup: schedule '$BACKUP_CRON' (TZ=${TZ:-UTC}); files in /backups"
  exec crond -f -l 8
fi
exec "$@"
