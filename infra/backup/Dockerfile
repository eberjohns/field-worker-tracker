# Backup service (runbook 11 §5; runbook 12 §13): pg_dump 16 (same major as the database), gpg, rclone.
FROM postgres:16-alpine

RUN apk add --no-cache gnupg rclone tzdata

COPY entrypoint.sh backup.sh restore.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/entrypoint.sh /usr/local/bin/backup.sh /usr/local/bin/restore.sh

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["crond"]
