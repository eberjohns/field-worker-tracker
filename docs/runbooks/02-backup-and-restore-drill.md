# Runbook 02 - Backups and the restore drill

**Rewritten 17 Dec 2026 (audit REL-1).** The earlier version described Azure point-in-time recovery with a 15-minute recovery point and geo-redundant storage. None of that was built. This page says what is true on the client's server; the commands are in [runbook 11 §5](11-vps-deployment.md#5-backups).

## 1. What there is
| | |
|---|---|
| Server | the client's Contabo server, one for every country (DEC-74, DEC-84) |
| Database | PostgreSQL 16 + PostGIS in Docker on that server (`fieldtracker_dev_db` volume) |
| Uploaded files, exports, archives | `fieldtracker_dev_storage` volume |
| Backup | the `backup` container, **once a day** at 02:30 server time (`BACKUP_CRON`): `pg_dump` of the database plus a tar of the files, each encrypted with gpg AES-256 (`BACKUP_PASSPHRASE`); the database copy is read back before it is kept |
| Kept | 14 daily, 8 weekly (Sundays), 5 taken before deploys (`predeploy/`) |
| Where | `/opt/landscape-sme/modules/field-tracker/backups`, **on the same server**. No off-server copy: `BACKUP_REMOTE` is empty |
| Seen in the app | each run records itself (job `backup`, v1.82.0): Settings › System, the deploy summary, and the Admin dashboard's *System needs attention* banner when a backup failed or none succeeded for 26 hours |

## 2. What it gives
- **Recovery point:** the last daily backup, so up to 24 hours of entries can be lost (less if a deploy's backup is newer).
- **Recovery time:** a restore on the same server takes minutes to an hour (runbook 11 §5.5).
- **If the server or its disk is lost:** the backups are lost with it. Nothing can be restored until an off-server copy exists.
- No point-in-time recovery.

## 3. The restore drill (monthly, and after any backup change)
On the server, from the checkout folder (runbook 11 §5.4):

```bash
sudo -n -u fielddev docker -H unix:///run/user/1002/docker.sock compose exec backup restore.sh drill
```

It restores the newest database copy into a scratch database, prints its row counts next to the live ones, and drops it. The live database is not touched. Write the date and the result in the operations log.

`tools/backup_restore_drill.py` is the older local drill tool (dump and restore on a developer's database); it is not used on the server.

## 4. Restoring for real
Runbook 11 §5.5: stop the API and the worker, rename the current database (it is kept), restore the chosen copy into an empty one, start, run the smoke test. Uploaded files: `restore.sh files <file>` into an empty storage volume.

## 5. Open, for the client
- An **off-server copy** in a storage bucket (in-country if counsel requires it). The code is ready: rclone config plus `BACKUP_REMOTE` (runbook 11 §5.2); the copies are encrypted before they leave.
- Backups **more often** than daily, for example every 6 hours (`BACKUP_CRON`), if the disk and the cost allow.
- The recovery point and time the client accepts (doc 14 §5).

## 6. History
The Phase 13 drill of 16 Nov 2026 was run locally with `tools/backup_restore_drill.py` (full parity on a small database, restored in 4.5 s); its record is `docs/reviews/results/restore_drill_record.json`. It tested the tool, not the client's server.
