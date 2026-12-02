# rclone configuration for off-server backups

Put `rclone.conf` here on the server (`chmod 600` it). The backup container reads it at
`/config/rclone/rclone.conf`. Everything in this folder except this README and `.gitignore` is
git-ignored. Then set `BACKUP_REMOTE=<remote name>:<bucket or folder>` in `.env`.
Runbook 11, section 13.2 has an example for S3-compatible storage.

To write it interactively instead:
`docker compose run --rm backup rclone config --config /config/rclone/rclone.conf`
