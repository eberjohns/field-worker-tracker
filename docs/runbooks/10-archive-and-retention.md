# Data Lifecycle, Archiving, Backups and Worker Retention

This document explains the complete data lifecycle, encryption architecture, disaster recovery procedures, and statutory retention schedules for **Field Worker Tracker (FWT)** per UAE and KSA data protection laws.

---

## 1. What the Yearly Archive Contains vs. What Remains Live

Field workers generate millions of GPS pings annually (~22 million events per year for 500 workers, ~5-6 GB). Retaining high-frequency raw location pings indefinitely violates statutory storage limitation and privacy mandates (UAE PDPL & KSA PDPL).

### Contents of the Yearly Archive Package (.enc)
When an administrator runs a yearly archive (e.g. for calendar year `2024`), or the worker runs it on 1 January, the package holds **every column** of:
1. **`mobile_event_logs`**: every event whose date **in the worker's country** falls in that year, the rule visits and gaps use (an event a visit or gap of another year still points at stays live, with that row) (latitude, longitude, accuracy, device clock, server receive time, mock-location flag, sequence number, raw JSON payload, server verdict, site and flags). Only the PostGIS `geom` column is left out; it is rebuilt from latitude and longitude.
2. **`site_visits`**: every visit whose local work date falls in that year (entry and exit times and events, duration, worksite or accommodation, flags).
3. **`tracking_gaps`**: every gap whose local work date falls in that year (when location was off, where, for how long).

The archive alone **deletes nothing**. Deleting a year from the live database is a separate, confirmed Admin choice in the archive dialog (runbook 05 §2.4): it needs the typed text `PURGE <year>`, is refused until 13 months after the year ends (DEC-38: for 2025, from 1 Feb 2027), and deletes exactly the rows of a new archive made in the same transaction, plus each worker's last known position copied from a purged event (the live map then shows no position until the phone sends a new one). If the counts differ or the delete fails, nothing is deleted.

**How the package is built (PERF-2, v1.113.0):** the rows are read from the database in chunks of 5,000 and each chunk is turned into JSON, compressed and encrypted as it arrives, in a thread beside the event loop, so the server's memory stays at one chunk (measured: about 115 MB more whatever the size of the year; the whole-year build needed 1.2 GB more for 200 k events). The file is the same format as before: `[12-byte nonce][ciphertext][16-byte tag]` around gzip JSON. Since v1.113.0 `metadata` is the JSON object's last key instead of its first (the counts are known only at the end); the tools read it by key, so older packages still open and verify.

### What Remains Live in the Database (7-Year Statutory Retention)
The yearly archive **never deletes aggregate attendance, payroll, or audit trails**:
- **`attendance_records`**: Daily total hours, regular hours, overtime hours (OT1/OT2), variances, and approval statuses remain live in the primary database for 7 years.
- **`payroll_runs` and `payroll_records`**: Immutable month-end gross pay, deductions, employer provisions (gratuity, leave salary, visa), and net pay remain live for 7 years.
- **`generated_reports`**: Stored Excel and PDF reports generated at month-end remain preserved with their SHA-256 checksums.
- **`audit_logs`**: Complete historical audit trails of system actions remain immutable.

---

## 2. Encryption, Checksums & How to Open an Archive Later

Archives are protected with industry-standard authenticated encryption so they can be securely archived offsite or audited years into the future.

### Encryption Specifications
- **Algorithm**: **AES-256-GCM** (Galois/Counter Mode) via PyCA `cryptography`.
- **Integrity & Authenticity**: A unique 96-bit random nonce (IV) and a 16-byte authentication tag are prepended to each archive file. Any bit flipped or tampered with renders the archive mathematically undecryptable.
- **Checksum**: A cryptographic **SHA-256 checksum** is calculated over the encrypted binary package and recorded in `archive_records`.
- **Key Management**: Encrypted with `ARCHIVE_ENCRYPTION_KEY`, kept in the server's `.env` (owner-only, never committed; runbook 11 §1). Keep a copy of the key off the server too: without it the archives can't be opened.

### The key: format, generating it, rotating it
- **Format.** Any text of 32 or more characters (staging and production refuse shorter or development values at startup). It is a passphrase, not raw key bytes: the 256-bit AES key is the SHA-256 of the text, so a random URL-safe string is the right shape. There is no salt or key ID in the file; the same text always gives the same key.
- **Generate.** `python -c "import secrets; print(secrets.token_urlsafe(48))"` (64 characters, about 288 random bits). Store it in the secret manager; also keep a copy offline with the archive storage, because an archive can't be opened without the key it was written with.
- **Rotate (archives already exist).** Archives are never re-encrypted automatically; a restore or verify tries the current key, then each key in `ARCHIVE_ENCRYPTION_PREVIOUS_KEYS` (v1.46.0).
  1. Generate the new key.
  2. Set `ARCHIVE_ENCRYPTION_PREVIOUS_KEYS` to a JSON list holding the old key first, then any older ones (for example `["<old key>"]`), and `ARCHIVE_ENCRYPTION_KEY` to the new key. Restart the API and worker.
  3. In **Settings > Archive & Retention**, run **Verify** on every archive: each must pass (an old one is opened with the previous key).
  4. New archives use the new key. Keep the old key in the list (and in the offline copy) for as long as any archive written with it is kept; the retention period decides that, not the rotation.
  - Never drop a key from the list before checking that no archive still needs it: an archive whose key is lost can't be recovered.
  - The CLI tool below reads the same two variables, or takes `--key`.

### How to Open and Inspect an Archive Later

#### Method A: Via the Web Dashboard (Admin UI)
1. Navigate to **Settings** > **Archive & Retention**.
2. Locate the archive package in the **Archive Records & Yearly Packages** table.
3. Click **"Verify Checksum & Integrity"**:
   - The server verifies that the SHA-256 checksum of the file on disk matches the database record.
   - The server decrypts and decompresses the whole package, in chunks, to confirm that the key is valid and every byte is intact (the AES-GCM tag covers the whole file), then reads the counts from its `metadata`.
4. Click **"Download Encrypted Package"** to retrieve the `.enc` file.

#### Method B: Standalone CLI Decryption Tool (Air-Gapped / Audit Mode)
If an external auditor or legal counsel needs to open an `.enc` file without running the web application:
```bash
# Inspect contents and verify integrity
uv run --project backend python tools/decrypt_archive.py archives/archive_2024_xxx.enc

# Decrypt to a JSON file (written in chunks; a year at pilot size is several GB)
uv run --project backend python tools/decrypt_archive.py archives/archive_2024_xxx.enc --output decrypted_2024.json --key "$ARCHIVE_ENCRYPTION_KEY"
```

#### Method C: Backend API
- `GET /api/v1/admin/archives`: Lists all archive records, sizes, checksums, and verification statuses.
- `GET /api/v1/admin/archives/{year}/download`: Streams the encrypted binary file.
- `POST /api/v1/admin/archives/{year}/verify`: Verifies checksum and performs test decryption.

---

## 3. Statutory Retention & Automated Pruning

Transient operational data is automatically purged on an agreed statutory schedule:

| Data Type | Table | Retention Period | Rationale / Regulatory Basis |
|---|---|---|---|
| **Raw Location Pings** | `mobile_event_logs` | **13 months live** | Operational buffer for annual attendance dispute review; archived yearly thereafter |
| **Transient Sync Cursors** | `sync_changes` | **60 days** | Mobile devices synchronize within 60 days; devices offline longer receive a full snapshot |
| **Notification Logs & Alerts** | `notification_logs`, `alerts` | **6 months** | In-app alerts and resolved notifications are pruned to prevent database bloat |
| **Daily Attendance Summaries** | `attendance_records` | **7 years** | UAE Labour Law and statutory tax/audit limitation periods |
| **Approved Payroll Runs** | `payroll_records`, `payroll_runs` | **7 years** | Statutory wage protection and company financial compliance |
| **Audit Logs** | `audit_logs` | **7 years** | Security forensics and regulatory accountability |

Administrators trigger statutory retention pruning via **Settings** > **Archive & Retention** > **"Run Retention Purge"** or through the API:
```http
POST /api/v1/admin/retention/purge
Content-Type: application/json

{
  "sync_changes_retention_days": 60,
  "notification_retention_months": 6
}
```

---

## 4. Terminated Worker Handling & Anonymisation

### Legal Retention Requirement (UAE Labour Law)
Under UAE labour regulations, an employer must maintain basic employment records for **at least 2 years post-termination** in the event of end-of-service gratuity claims or labor dispute adjudication.

### Anonymisation Mechanics (> 2 Years Post-Termination)
After the 2-year window expires, the employee's personal identifiable data is erased per the right to be forgotten / data minimization principles:
- **Erased Personal Fields**: `phone`, `email`, and emergency contacts are set to `NULL`.
- **Name Scrubbing**: The worker's real name is replaced with `Anonymised Worker ({tally_id})`.
- **Attached Documents**: Passport scans, visas, and national IDs in `employee_documents` are purged.
- **Preserved Operational History**: Historical shift hours, worksite allocations, and payroll earnings are retained linked only to the anonymised ID for statutory tax, cost accounting, and billing audits.

Execution via API:
```http
POST /api/v1/admin/retention/anonymise
Content-Type: application/json

{
  "older_than_years": 2
}
```

---

## 5. Worker Privacy & Consent Management

1. **Tracking Consent**: Mobile tracking is activated only after the worker accepts the location policy in the mobile app (`POST /api/v1/mobile/consent`).
2. **Consent Withdrawal**: A worker can withdraw consent at any time via the app, or HR/Admin can record withdrawal via the dashboard.
   - When withdrawn, `employees.consent_status` is updated to `WITHDRAWN`.
   - Any further location batch uploaded by that worker's phone is immediately rejected with **HTTP 403 CONSENT_WITHDRAWN**.
   - An automated alert is generated for the Admin team.
3. **Data Subject Access Request (DSAR)**:
   - When an employee requests a copy of their personal data, HR clicks **"Export DSAR (.xlsx)"** on the employee detail page (`GET /api/v1/employees/{id}/export-dsar`).
   - The generated Excel workbook provides 5 sheets: *Worker Profile*, *Consent History*, *Documents*, *Attendance Summary*, and *Payroll Slips*. Pay is in *Payroll Slips* only when an Admin makes the export, or when a person exports their own record (DEC-47); otherwise the sheet holds a note.
   - Each export is written to the audit log as `DATA_EXPORTED`.

---

## 6. Disaster Recovery & Backups

**As built (17 Dec 2026, audit REL-1):** the earlier Azure plan here (two regions, a 15-minute recovery point) was never built.
- **Server:** the client's Contabo server, one for every country; PostgreSQL 16 + PostGIS in Docker.
- **Backups:** once a day, encrypted, on the same server (14 daily, 8 weekly, 5 before deploys). No off-server copy yet. Up to 24 hours of entries can be lost on a restore, and everything if the server is lost.
- **Restore drill:** monthly, `restore.sh drill` on the server.
- **Details and commands:** runbook 02 and runbook 11 §5; the open client items (an off-server copy, more frequent backups) are in doc 14 §5.

---

## 7. Audit Logs & System Log File Maintenance

### A. Database Audit Logs (`audit_logs` table)
- **Backup**:
  - The `audit_logs` table records every administrative change, security action, setting update, payroll approval, and export.
  - It is stored directly in PostgreSQL and is automatically backed up as part of the daily automated database snapshots and continuous WAL streaming.
- **Retention & Pruning Policy**:
  - In accordance with statutory labour law, tax, and privacy regulations (UAE PDPL Federal Decree-Law No. 45/2021 and KSA PDPL), audit records have a **7-year mandatory retention window**.
  - Unlike high-frequency GPS logs (which are archived and purged annually), audit logs are **not purged after 1 or 2 years**.
  - Audit records older than 7 years may be archived to cold immutable WORM (Write Once, Read Many) storage or pruned via scheduled annual compliance jobs.

### B. Host & Container Log File Maintenance
To prevent unmanaged container log files from consuming disk space and causing host outages:
1. **Docker Container Log Rotation**:
   - In `docker-compose.vps.yml` and `docker-compose.prod.yml`, every service is configured with Docker's `json-file` rotation (20 MB × 5 files; on a server of our own, runbook 12 also makes it the default for every container):
     ```yaml
     logging:
       driver: "json-file"
       options:
         max-size: "20m"
         max-file: "5"
     ```
   - Each container is bounded to a maximum of 250 MB (5 files × 50 MB) before older logs are automatically rotated out.
2. **Reverse Proxy Logs (Nginx / Caddy)**:
   - In production containers, Nginx and Caddy access and error logs stream directly to standard output (`/dev/stdout` and `/dev/stderr`), where they are captured and rotated by Docker's log driver or forwarded to Cloud Log Analytics without accumulating on disk.
3. **Central logs**: none on the client's server. Logs stay in Docker's rotated files above (`docker compose logs`, runbook 11 §7.1).


