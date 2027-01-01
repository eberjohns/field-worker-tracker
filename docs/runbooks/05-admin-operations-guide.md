# Runbook 05 - Administrator Operations Guide

## 1. Overview
This guide provides step-by-step operating instructions for System Administrators and HR Directors responsible for managing data archives, retention policies, Data Subject Access Requests (DSAR), and privacy consent controls in Field Worker Tracker.

---

## 2. Yearly Archive Execution & Verification

### Purpose & Schedule
Per **DEC-38**, raw location data (events in `mobile_event_logs`, `site_visits` and `tracking_gaps`) stays live for **13 months after the end of its year**, then is archived and may be deleted from the live database. Daily attendance summaries, monthly payroll snapshots and audit logs stay live for 7 years.

- **Every 1 January** the worker archives the previous year automatically, **without deleting anything**.
- **Deleting a year from the live database** is a separate, manual Admin choice (below). It is possible only from **1 February two years later** (for 2025: from 1 Feb 2027), and only once counsel and the client have agreed the retention period (DEC-38).

### Step 2.1: Create an archive
1. Go to **Settings** > **Archive & Retention** and click **Run Yearly Archive**.
2. Enter the calendar year. Leave **"Also delete this year from the live database"** unticked (the default).
3. Click **Create Archive**. The server:
   - reads every column of that year's events (by UTC time), site visits and tracking gaps (by local work date);
   - compresses and encrypts them with **AES-256-GCM**, computes the **SHA-256** checksum and test-decrypts the file;
   - saves `fwt_archive_{year}_{timestamp}_{random}.enc` under `ARCHIVE_STORAGE_PATH` and lists it in **Archived Year Packages**.

### Step 2.2: Download and store an off-server copy
1. In **Archived Year Packages**, click **Download** on the new archive.
2. Store the `.enc` file off the server, with the `ARCHIVE_ENCRYPTION_KEY` kept separately (runbook 10 §2). An archive can't be opened without its key.

### Step 2.3: Verify the archive
Click **Verify** on the archive. The server checks the SHA-256 checksum of the file on disk and decrypts it; the status becomes `VERIFIED`.

### Step 2.4: Delete the year from the live database (manual, confirmed)
Only after Steps 2.1–2.3, and only when the year is past its 13 months:
1. Click **Run Yearly Archive** again and enter the year.
2. Tick **"Also delete this year from the live database"**. Before 1 February two years later the box is disabled, and the dialog says from when it is allowed.
3. Type the confirmation shown, for example `PURGE 2025`, and click **Create Archive and Delete Live Data**.
4. The server makes a **new** archive and deletes, in the same transaction, exactly the rows that archive holds. It refuses, and deletes nothing, when:
   - the confirmation text is missing or wrong (`PURGE_CONFIRMATION_REQUIRED`);
   - the year is still inside its 13 months (`PURGE_TOO_RECENT`);
   - the delete would remove a different number of rows than the archive holds (`ARCHIVE_PURGE_MISMATCH`);
   - the delete fails (`ARCHIVE_PURGE_FAILED`), for example because a worker's last known position still points at an event of that year (audit finding PRIV-5).
   In each case the new archive file is removed too; the archives made earlier stay.
5. Download and verify the new archive (Steps 2.2 and 2.3). The deletion is recorded in the audit log (`YEARLY_ARCHIVE_CREATED` with `"purged": true`).

---

## 3. Statutory Retention Purge Procedure

### Policy Schedule
- `sync_changes`: Purged after **60 days**.
- `notification_logs` / `alerts`: Purged after **6 months** (resolved/dismissed alerts only).

### Execution Steps
1. Navigate to **Admin Settings** > **Archive & Retention** > **Statutory Data Retention**.
2. Review retention parameters (default: 60 days for sync changes, 6 months for notification logs).
3. Click **"Run Retention Purge"**.
4. The system executes the purge and displays the total number of deleted transient records.

---

## 4. Terminated Worker Anonymisation

### Legal Rationale (UAE Labour Law)
Under UAE labour regulations, employee records must be retained for at least 2 years post-termination. After 2 years, terminated employees must be anonymised to comply with data minimisation principles under UAE PDPL.

### Anonymisation Mechanics
When anonymised:
- `phone`, `email`, and emergency contacts are set to `NULL`.
- `name` is replaced with `Anonymised Worker ({tally_id})`.
- Associated employee document attachments are cleared.
- Attendance hours, payroll amounts, and operational cost history remain intact for statutory reporting.

### Execution Steps
1. In **Admin Settings** > **Archive & Retention** > **Terminated Worker Anonymisation**:
2. Set threshold (default: 2 years).
3. Click **"Anonymise Inactive Workers"**.

---

## 5. Employee DSAR Export (Data Subject Access Request)

When an employee requests a copy of all personal data held by the organisation:
1. Navigate to **Employees & People** > select the employee profile.
2. In the top action bar, click **"Export DSAR (.xlsx)"**.
3. The system generates a comprehensive, multi-sheet Excel workbook containing:
   - **Sheet 1: Employee Profile**: Names, IDs, roles, contact info, join dates.
   - **Sheet 2: Consent History**: All recorded consent acceptances and policy versions.
   - **Sheet 3: Documents**: Visa, passport, labor card records.
   - **Sheet 4: Attendance Summary**: Daily shift hours, regular hours, overtime.
   - **Sheet 5: Payroll Slips**: Approved gross pay, deductions, net salary. **Only in an export made by an Admin, or in a person's export of their own record** (DEC-47): an Engineer, Superintendent or Supervisor exporting someone else in their scope gets the sheet with a note instead of pay.
4. Deliver the exported file securely to the requesting employee.
5. Every export is recorded in the audit log as `DATA_EXPORTED` (who, which worker, whether pay was included, when); see **Settings › Audit Logs**.

---

## 6. Worker Tracking Consent Withdrawal

If an employee revokes consent for location tracking:
1. **Via Mobile App**: The worker can tap "Withdraw Tracking Consent" in settings.
2. **Via Web Dashboard (Admin/HR)**:
   - Open **Employee Detail**.
   - Click **"Withdraw Consent"**.
   - Enter reason for withdrawal.
3. Once withdrawn:
   - The employee's consent status becomes `WITHDRAWN`.
   - All subsequent mobile location batch uploads from this worker will immediately be rejected with **HTTP 403 CONSENT_WITHDRAWN**.
   - An alert is automatically published to system administrators.

