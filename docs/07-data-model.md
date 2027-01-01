# 07 - Data Model

PostgreSQL 16 + PostGIS. SQLAlchemy 2.0 models, Alembic migrations (see `.agents/skills/db-migration`). This document is the schema contract: the agent generates models and migrations from it.

## Conventions
Every table section ends with the full column list read from the database at migration 0029 (25 Nov 2026), or at the later migration named; the current head is 0031 (30 Nov 2026). The prose above it explains the columns that need explaining.
- Table names plural `snake_case`. Primary key `id uuid default gen_random_uuid()` unless stated. 
- `created_at`, `updated_at` `timestamptz not null default now()` on every table (omitted below). Editable tables also carry `version int not null default 1`.
- Enums are stored as `text` with a `CHECK` constraint (values listed below), mirrored by Python enums.
- Geometry columns: `geometry(Polygon, 4326)` or `geometry(Point, 4326)` with a GiST index. Coordinates are WGS84 lon/lat.
- Foreign keys use `ON DELETE RESTRICT`. No cascading deletes of history.
- Dates (`*_date`) are calendar dates; instants (`*_at`) are UTC `timestamptz`.

## Entity relationship overview
```mermaid
erDiagram
  EMPLOYEES ||--o{ EMPLOYEE_REPORTING_LINES : "is managed (employee_id)"
  EMPLOYEES ||--o{ EMPLOYEE_REPORTING_LINES : "manages (manager_id)"
  EMPLOYEES ||--o| USERS : has
  EMPLOYEES ||--o{ REGISTERED_DEVICES : owns
  EMPLOYEES }o--o| ACCOMMODATIONS : lives_in
  EMPLOYEES ||--o{ EMPLOYEE_DOCUMENTS : has
  GROUPS ||--o{ WORKSITES : groups
  ZONES ||--o{ WORKSITES : zones
  WORKSITES ||--o{ JOB_ITEMS : contains
  JOB_ITEMS ||--o{ JOB_OCCURRENCES : generates
  JOB_OCCURRENCES ||--o{ SCHEDULED_WORK : staffed_by
  EMPLOYEES ||--o{ SCHEDULED_WORK : assigned
  SCHEDULED_WORK ||--o{ REASSIGNMENT_REQUESTS : changed_by
  EMPLOYEES ||--o{ STANDING_ASSIGNMENTS : planned
  JOB_ITEMS ||--o{ STANDING_ASSIGNMENTS : staffed
  EMPLOYEES ||--o{ EMPLOYEE_SALARY : paid
  EMPLOYEES ||--o{ LEAVE_REQUESTS : requests
  EMPLOYEES ||--o{ MOBILE_EVENT_LOGS : emits
  EMPLOYEES ||--o{ ATTENDANCE_RECORDS : daily
  ATTENDANCE_RECORDS ||--o{ ATTENDANCE_CALCULATIONS : versions
  ATTENDANCE_RECORDS ||--o{ ATTENDANCE_COMMENTS : has
  ATTENDANCE_RECORDS ||--o{ ATTENDANCE_APPROVALS : decisions
  SALARY_REVISIONS ||--o{ SALARY_REVISION_LINES : lines
  PAYROLL_RUNS ||--o{ PAYROLL_RECORDS : snapshots
  EMPLOYEES ||--o{ PAYROLL_RECORDS : paid
  PAYROLL_RECORDS ||--o{ JOB_COST_ALLOCATIONS : allocates
  WORKSITES ||--o{ JOB_COST_ALLOCATIONS : costs
  EMPLOYEES ||--o{ SYNC_CHANGES : receives
  EMPLOYEES ||--o| EMPLOYEE_LAST_POSITION : last_known
  SCHEDULED_WORK ||--o| PENDING_VISITS : follow_up
```

## Enumerations
| Name | Values |
|---|---|
| role | WORKER, SUPERVISOR, SUPERINTENDENT, ENGINEER, ADMIN |
| weekday | MONDAY ... SUNDAY |
| relationship | SUPERVISOR, SUPERINTENDENT, ENGINEER |
| country | AE, SA |
| frequency_unit | WEEK, MONTH, QUARTER, YEAR |
| occurrence_status | PLANNED, SCHEDULED, COMPLETED, MISSED, CANCELLED |
| scheduled_work_status | ACTIVE, CANCELLED, REASSIGNED, COMPLETED |
| scheduled_work_origin | STANDING, DIRECT, EXCEPTION, FOLLOW_UP |
| reassignment_type | REPLACE, MOVE, ADD, CANCEL |
| request_status | PENDING, APPROVED, REJECTED, CANCELLED, EXPIRED |
| leave_type / leave_status | ANNUAL, SICK, UNPAID, EMERGENCY, OTHER / REQUESTED, APPROVED, REJECTED, CANCELLED |
| document_type | VISA, PASSPORT, EMIRATES_ID, LABOUR_CARD, DRIVING_LICENCE (IQAMA etc. with the SA pack) |
| event_type | ENTRY, EXIT, PING, LOCATION_DISABLED, LOCATION_ENABLED |
| server_verdict | INSIDE, BORDERLINE, OUTSIDE, NO_POLYGON |
| event_processing_status | ACCEPTED, ENRICHED, REJECTED |
| business_status | PRESENT, PARTIAL, ABSENT |
| review_status | AUTO, PENDING_REVIEW, APPROVED, REJECTED |
| decision | APPROVED, REJECTED |
| comment_type | EXPLANATION, OVERTIME_JUSTIFICATION, ATTENDANCE_CORRECTION, DISCIPLINARY_NOTE, PENDING_VISIT_EXPLANATION, OPERATIONAL, REVIEW_NOTE |
| deployment_type | PERMANENT, REMOTE |
| pending_visit_status | OPEN, EXPLAINED, RESCHEDULED, CLOSED |
| live_state | ACTIVE, OFFLINE, NOT_SCHEDULED |
| payroll_status | DRAFT, APPROVED, CANCELLED (DEC-79) |
| scope_type (time_rules) | COMPANY, WORKSITES, DRIVERS, EMPLOYEE (TEAM only on inactive history rows, DEC-71) |
| run_direction | MORNING, EVENING |
| revision_status | DRAFT, ACTIVE, ARCHIVED |
| sync_entity_type | PROFILE, SETTINGS, DAY_PLAN, SCHEDULE_ITEM, JOB, ACCOMMODATION, LEAVE (the list the code writes; the contract `docs/mobile/sync-contract.md` is authoritative) |
| sync_op | UPSERT, DELETE |
| alert_type | NO_ACTIVITY, STALE_DEVICE, DOC_EXPIRY, COVER_NEEDED, TRACKING_INTERRUPTED, PENDING_VISIT, DEVICE_MISMATCH_ATTEMPT, CONSENT_WITHDRAWN, JOB_FAILURE (one open per job, `ref_id` from the job name), DAY_CLOSE_INCOMPLETE (one per country and day), MONTH_END_REPORTS_READY, MONTH_END_REPORTS_FAILED (the values the code writes; v1.1) |

## Identity and organization

### employees
| Column | Type | Notes |
|---|---|---|
| tally_id | text | **unique**, not null (business key) |
| name | text | not null |
| phone, email | text | nullable (no emails are sent, DEC-62) |
| role | text | operational role enum (`WORKER`, `SUPERVISOR`, `SUPERINTENDENT`, `ENGINEER`), not null — `ADMIN` is forbidden in `employees` (ADR-023) |
| grade_code | text | base grade code, e.g. G2B (DEC-58; suffixes `-YYYY`/`-R<n>` are removed on input) |
| staff_grade_description | text | matching label; controlled list |
| accommodation_id | uuid FK accommodations | nullable |
| weekly_off_day | text | weekday, nullable (company default) |
| is_driver | bool | default false (driver time rule) |
| country | text | a code from the country list (AE or SA; DEC-73, doc 16 §5), not null (time zone, holidays, salary scale, currency) |
| break_override_minutes | int | nullable, >= 0 |
| join_date, employment_end_date | date | nullable; `join_date` required for new employees and never cleared (owner, 22 Dec 2026), null only on older rows (listed in payroll drafts); `employment_end_date` is the last working day, included in pay (DEC-90) |
| is_active | bool | default true |
Indexes: unique(tally_id); (country); (staff_grade_description); (grade_code); (is_active).

_All columns (employees, schema at migration 0029):_ `id`, `tally_id`, `name`, `phone`, `email`, `role`, `grade_code`, `staff_grade_description`, `accommodation_id`, `weekly_off_day`, `is_driver`, `country`, `break_override_minutes`, `join_date`, `employment_end_date`, `is_active`, `version`, `created_at`, `updated_at`, `consent_status`, `consent_withdrawn_at`, `anonymised_at`.

### employee_reporting_lines
Fixed crew hierarchy links: `employee_id` FK, `manager_id` FK employees, `relationship` (SUPERVISOR | SUPERINTENDENT | ENGINEER), `notes`, `is_active` bool default true, `deactivated_at` timestamptz nullable, `deactivated_by` uuid nullable.
- Partial unique index `uq_employee_manager_relationship_active`: `UNIQUE (employee_id, manager_id, relationship) WHERE is_active = true`.
- Partial unique index `ix_unique_single_supervisor`: `UNIQUE (employee_id) WHERE relationship = 'SUPERVISOR' AND is_active = true` (at most one active supervisor per employee).
- CHECK constraint: `employee_id <> manager_id`.
- Business constraints (DEC-10, ADR-024):
  - Workers link ONLY to a manager with role `SUPERVISOR` (relationship `SUPERVISOR`). Direct worker links to superintendents/engineers are forbidden.
  - `SUPERINTENDENT` and `ENGINEER` links attach ONLY to supervisors. Workers inherit them transitively.
  - Links are never deleted; removal sets `is_active = false` with audit logging.
- Indexes: `(is_active)`, `(manager_id, relationship)`, `(employee_id)`. Scope = active rows where `manager_id` is the current user or their transitive descendants (see 02, ADR-011, ADR-024).

_All columns (employee_reporting_lines, schema at migration 0029):_ `id`, `employee_id`, `manager_id`, `relationship`, `notes`, `created_at`, `updated_at`, `is_active`, `deactivated_at`, `deactivated_by`.

### employee_grade_history
`employee_id`, `old_grade_code`, `new_grade_code`, `effective_from` date, `changed_by_user_id`, `reason`.

_All columns (employee_grade_history, schema at migration 0029):_ `id`, `employee_id`, `old_grade_code`, `new_grade_code`, `effective_from`, `changed_by_user_id`, `reason`, `created_at`.

### lookup_values (managed lists, DEC-60)
`id` uuid PK, `list_key` text CHECK in (`staff_grade_description`, `grade_code`), `value` text, `value_key` text (lower case, spaces removed; unique with `list_key`), `source` text CHECK in (`SEED`, `SCREEN`, `IMPORT`, `REVISION`), `is_active` bool, `created_by_user_id` FK users nullable (SET NULL), `deactivated_at` timestamptz nullable, `deactivated_by_user_id` FK users nullable (SET NULL), `grade_level` varchar(10) nullable (designations only, e.g. `G3`; CHECK: null, or `list_key = 'staff_grade_description'` and `^G[0-9]{1,2}$`; migration 0042, client feedback 22 Dec 2026; the migration sets the owner-confirmed levels of the seed designations, DEC-92), `roles` varchar(20)[] nullable (designations only: the roles it fits, a subset of `WORKER`, `SUPERVISOR`, `SUPERINTENDENT`, `ENGINEER`; null or empty: every role; CHECK `ck_lookup_values_roles`; migration 0043 sets the seed designations' defaults, DEC-94), `version`, timestamps. Index (`list_key`, `is_active`). Values every staff type and grade dropdown offers; screens validate against the active values, records keep a value that left the list. Staff types are added and deactivated by Admin (source `SCREEN`), never deleted. Grade rows are kept by payroll only: the base codes (DEC-58) with a line in an ACTIVE salary revision are active (source `REVISION`), others are deactivated (migration 0025; owner decision 23 Nov 2026). `IMPORT` marks grades added by imports before that. Reset database clears it and re-seeds the staff types.

_All columns (lookup_values, schema at migration 0043):_ `id`, `list_key`, `value`, `value_key`, `source`, `created_by_user_id`, `deactivated_at`, `deactivated_by_user_id`, `grade_level`, `roles`, `is_active`, `version`, `created_at`, `updated_at`.

### employee_attribute_history
`id` uuid PK, `employee_id` uuid FK employees, `attribute_name` text (`STAFF_GRADE_DESCRIPTION`, `GRADE_CODE`, `IS_DRIVER`, `COUNTRY`), `old_value` text nullable, `new_value` text, `effective_from` date, `reason` text, `changed_by_user_id` uuid FK users, `actor_role` text nullable (added in migration 0022; stored since Batch 5.3b), `created_at` timestamptz. Indexes: (`employee_id`, `created_at`), (`attribute_name`), (`employee_id`, `attribute_name`, `effective_from`) (migration 0041, for the country of a day). Immutable audit trail of designation, grade code, driver status and country changes (ADR-026). **Country (DEC-86):** `employees.country` is always today's country; a day before a move takes the `old_value` of the first `COUNTRY` row dated after it (`fw.modules.org.country_history`). A **correction** of a country entered by mistake (DEC-87) writes no row: it changes `employees.country` in place (so every day reads it) and is audited as `CORRECT_EMPLOYEE_COUNTRY`.

_All columns (employee_attribute_history, schema at migration 0029):_ `id`, `employee_id`, `attribute_name`, `old_value`, `new_value`, `effective_from`, `changed_by_user_id`, `reason`, `created_at`, `actor_role`.


### pending_profile_changes
A grade code, staff type, driver or country change asked for with a future `effective_from` (DEC-68; `COUNTRY` since migration 0041, DEC-86). `id` uuid PK, `employee_id` uuid FK employees (cascade), `attribute_name` text (`GRADE_CODE`, `STAFF_GRADE_DESCRIPTION`, `IS_DRIVER`, `COUNTRY`; check), `new_value` text (`true`/`false` for the driver flag), `effective_from` date, `status` text (`PENDING`, `APPLIED`, `CANCELLED`, `FAILED`; check), `reason` text, `requested_by_user_id` uuid FK users, `actor_role` text nullable, `resolved_at` timestamptz nullable, `cancelled_by_user_id` uuid FK users nullable, `failure_reason` text nullable. Indexes: `(employee_id)`, `(status, effective_from)` for the daily job, and a partial unique index on `(employee_id, attribute_name, effective_from) WHERE status = 'PENDING'` (a new request for the same date replaces the old one). Applying a row writes the usual `employee_attribute_history` row dated `effective_from`. Rows are kept after they resolve (audit).

_All columns (pending_profile_changes, schema at migration 0030):_ `id`, `employee_id`, `attribute_name`, `new_value`, `effective_from`, `status`, `reason`, `requested_by_user_id`, `actor_role`, `created_at`, `resolved_at`, `cancelled_by_user_id`, `failure_reason`.
### users
`employee_id` FK (unique, **nullable exclusively for `role = 'ADMIN'`**), `username` (`ADMIN001` for standalone admin; employee `tally_id` for operational users, unique), `credential_hash` (Argon2id), `role`, `is_active`, `must_change_password` bool, `awaiting_first_password` bool (default false; true = the account is on the company default password: never chose its own, or reset by Admin; DEC-74. Migration 0035 added it for DEC-72), `password_changed_at`, `failed_attempts` (wrong passwords in a row, DEC-66), `last_failed_login_at` (migration 0029), `locked_until` (the sign-in lock: 15 min after 5 failures, or the default-password-expiry lock), `last_login_at`. Constraints (ADR-023): `CHECK ((role = 'ADMIN' AND employee_id IS NULL) OR (role <> 'ADMIN' AND employee_id IS NOT NULL))` and partial unique index `uq_users_single_admin ON users ((true)) WHERE role = 'ADMIN'` guaranteeing a single standalone System Admin. Every operational user starts with the company default password and must change it at first login; an account that still has the default after `default_password_max_days` is locked. Only Admin resets a user (back to the default).

**company_default_password** (migration 0036, DEC-74): one row (`id = 1`, checked): `credential_hash` (Argon2id of the company default password), `set_at`, `set_by_user_id` (FK users, SET NULL). Accounts on the default hold a copy of this hash; setting a new default updates them.

_All columns (users, schema at migration 0029):_ `id`, `employee_id`, `username`, `credential_hash`, `role`, `is_active`, `must_change_password`, `password_changed_at`, `failed_attempts`, `locked_until`, `last_login_at`, `version`, `created_at`, `updated_at`, `last_failed_login_at`.

### user_sessions
`id` uuid PK, `user_id` FK users(id) ON DELETE CASCADE, `token_hash` string(128) unique, `expires_at` timestamptz, `revoked_at` timestamptz nullable, `created_at` timestamptz. Used for refresh token rotation and revocation (ADR-011).

_All columns (user_sessions, schema at migration 0029):_ `id`, `user_id`, `token_hash`, `expires_at`, `revoked_at`, `created_at`.

### registered_devices
`employee_id` (unique while active), `device_identifier` (app-generated install id), `platform` (ANDROID/IOS), `device_model`, `app_version`, `os_version`, `push_token` (kept, unused: no push in v1, DEC-64), `registered_at`, `last_seen_at`, `last_acked_cursor` bigint default 0, `location_permission_state`, `revoked_at`, `revoked_by_user_id`, `is_active`.
**Partial unique index**: one active device per employee: `unique (employee_id) where is_active`.

_All columns (registered_devices, schema at migration 0029):_ `id`, `employee_id`, `device_identifier`, `platform`, `device_model`, `app_version`, `os_version`, `push_token` (kept, unused: no push in v1, DEC-64), `registered_at`, `last_seen_at`, `last_acked_cursor`, `location_permission_state`, `revoked_at`, `revoked_by_user_id`, `is_active`, `created_at`, `updated_at`.

### consent_records
`employee_id`, `device_id`, `policy_version`, `consented_at` (device time) , `recorded_at`.

_All columns (consent_records, schema at migration 0029):_ `id`, `employee_id`, `device_id`, `policy_version`, `consented_at`, `recorded_at`, `status`, `withdrawn_at`, `withdrawal_reason`.

### accommodations
`accommodation_code` unique, `name`, `address`, `boundary` Polygon nullable, `rep_latitude`, `rep_longitude`, `is_active`, `version`.

_All columns (accommodations, schema at migration 0029):_ `id`, `accommodation_code`, `name`, `address`, `boundary`, `rep_latitude`, `rep_longitude`, `is_active`, `version`, `created_at`, `updated_at`.

### employee_documents
`employee_id`, `document_type`, `expiry_date` (validity date only), `is_active`; `start_date` optional. Created/updated from the five expiry columns of the Employees import and edited per employee in the UI; every value is optional. Unique (employee_id, document_type). **No document numbers, no scans.**

_All columns (employee_documents, schema at migration 0029):_ `id`, `employee_id`, `document_type`, `expiry_date`, `start_date`, `is_active`, `created_at`, `updated_at`.

### groups / zones
`code` unique text, `name`, `is_active`.

_All columns (groups, schema at migration 0029):_ `id`, `code`, `name`, `is_active`, `version`, `created_at`, `updated_at`.

_All columns (zones, schema at migration 0029):_ `id`, `code`, `name`, `is_active`, `version`, `created_at`, `updated_at`.

## Work and planning

### worksites (parent jobs)
| Column | Type | Notes |
|---|---|---|
| job_number | text | **unique** (e.g. 32A14119) |
| job_name | text | not null |
| renewal_reference | text | label only |
| group_id, zone_id | uuid FK | not null |
| customer_type | text | Direct/Indirect |
| is_outdoor | bool | required: outdoor job (letter A) vs indoor (B) / water feature (C); outdoor-only time rules apply when true |
| country | text | AE/SA, not null |
| contract_group_ref | text | links combined job numbers |
| salary_revision_code | text | nullable; binds worksite to specific salary revision code for dynamic labor budget |
| start_date, end_date | date | contract period |
| boundary | geometry(Polygon,4326) | nullable until drawn; GiST index; must be valid, area > 0 |
| rep_latitude, rep_longitude | numeric(9,6) | derived from the boundary (`ST_PointOnSurface`) |
| budget_amount | numeric(14,2) | optional manual labour budget for the **whole contract**; overrides the budget calculated from job items (see 06 section 6). Strictly visible to ADMIN only (DEC-47, ADR-026) |
| is_active | bool | |

_All columns (worksites, schema at migration 0029):_ `id`, `job_number`, `job_name`, `renewal_reference`, `group_id`, `zone_id`, `customer_type`, `is_outdoor`, `country`, `contract_group_ref`, `start_date`, `end_date`, `boundary`, `rep_latitude`, `rep_longitude`, `budget_amount`, `is_active`, `version`, `created_at`, `updated_at`, `salary_revision_code`.

### worksite_supervisors
`id uuid PK`, `worksite_id uuid FK worksites ON DELETE CASCADE`, `supervisor_id uuid FK employees ON DELETE RESTRICT` (must have role SUPERVISOR), `created_by_user_id uuid FK users ON DELETE SET NULL`, `is_active bool`, `version int`, `created_at`, `updated_at`. Unique (`worksite_id`, `supervisor_id`); indexes on `worksite_id`, `supervisor_id`, `is_active`. Ending an assignment sets `is_active = false` (never deleted); assigning again reactivates the row. Rows end automatically when the supervisor is deactivated or stops being a SUPERVISOR. Drives worksite scope (DEC-57, ADR-026, ADR-027). Imported from the `Worksite_Supervisors` sheet.

_All columns (worksite_supervisors, schema at migration 0029):_ `id`, `worksite_id`, `supervisor_id`, `is_active`, `created_at`, `updated_at`, `created_by_user_id`, `version`.

### job_items
`worksite_id` FK, `sub_item_code` text, `staff_grade_description` (required), `planned_grade_code` (required; base code per DEC-58, e.g. `G3C`; used for the budget and grade-group suggestions), `frequency_unit`, `occurrences_per_period` numeric(6,2), `period_interval` int default 1, `weekday_pattern` text[] nullable, `required_staff_count` int, `hours_per_occurrence_per_staff` numeric(8,3), `declared_activities_per_year` numeric nullable, `declared_total_hours_per_year` numeric nullable, `start_date`, `end_date` nullable, `deployment_type` (PERMANENT/REMOTE, required), `break_override_minutes` nullable, `is_active`, `version`.
Unique (worksite_id, sub_item_code). Derived values (`days_per_occurrence`, expected annual figures) are computed, not stored. The job budget (DEC-59, ADR-029) is also computed, never stored: activities/year (with `period_interval`), man-hours pro-rated by day inside the period, the item's dates and the worksite contract dates (contract year = anniversary of `worksites.start_date`), and cost at the grade's hourly rate from the worksite's revision.

_All columns (job_items, schema at migration 0029):_ `id`, `worksite_id`, `sub_item_code`, `staff_grade_description`, `planned_grade_code`, `frequency_unit`, `occurrences_per_period`, `period_interval`, `weekday_pattern`, `required_staff_count`, `hours_per_occurrence_per_staff`, `declared_activities_per_year`, `declared_total_hours_per_year`, `start_date`, `end_date`, `deployment_type`, `break_override_minutes`, `is_active`, `version`, `created_at`, `updated_at`.

### job_occurrences
`job_item_id`, `window_start` date, `window_end` date, `slot_index` int, `due_date` nullable, `status`, `source` (GENERATED/MANUAL), `required_staff_count`, `required_hours_per_staff` (snapshots), `needs_review` bool.
Unique (job_item_id, window_start, slot_index). Index (due_date), (status).

_All columns (job_occurrences, schema at migration 0029):_ `id`, `job_item_id`, `window_start`, `window_end`, `slot_index`, `due_date`, `status`, `source`, `required_staff_count`, `required_hours_per_staff`, `needs_review`, `created_at`, `updated_at`.

### scheduled_work
`employee_id`, `work_date`, `occurrence_id`, `job_item_id`, `worksite_id` (denormalized for fast queries), `assigned_hours` numeric(5,2), `sequence` smallint, `status` (ACTIVE | CANCELLED | REASSIGNED | COMPLETED), `source` (TEMPLATE | STANDING | DIRECT | OVERRIDE | EXCEPTION | FOLLOW_UP), `original_scheduled_work_id` nullable FK (self), `original_employee_id` nullable FK employees, `override_reason` text nullable, `reassignment_request_id` nullable FK reassignment_requests, `is_late_approval` bool default false, `is_weekly_off_cover` bool default false (true when a cover shift falls on the cover worker's own weekly off day), `created_by_user_id`, `version`.
Partial uniques where `status = 'ACTIVE'`: (employee_id, work_date, occurrence_id) and (employee_id, work_date, sequence) (the second is `DEFERRABLE INITIALLY DEFERRED` to allow reordering in one transaction).
Indexes: (work_date), (worksite_id, work_date), (employee_id, work_date).

_All columns (scheduled_work, schema at migration 0029):_ `id`, `employee_id`, `work_date`, `occurrence_id`, `job_item_id`, `worksite_id`, `assigned_hours`, `sequence`, `status`, `source`, `original_scheduled_work_id`, `version`, `created_by_user_id`, `created_at`, `updated_at`, `original_employee_id`, `override_reason`, `reassignment_request_id`, `is_late_approval`, `is_weekly_off_cover`.

### base_roster_templates (Base Planner)
`id uuid PK`, `job_item_id uuid FK job_items`, `allocation_mode text` (UNIFORM | DAY_OF_WEEK), `start_date date`, `end_date date nullable`, `is_active bool default true`, `version int default 1`, `created_by_user_id uuid FK users nullable`, `created_at timestamptz`, `updated_at timestamptz`. Unique (`job_item_id`, `is_active`) partial unique where active.

_All columns (base_roster_templates, schema at migration 0029):_ `id`, `job_item_id`, `allocation_mode`, `start_date`, `end_date`, `is_active`, `version`, `created_by_user_id`, `created_at`, `updated_at`.

### base_roster_entries
`id uuid PK`, `template_id uuid FK base_roster_templates`, `employee_id uuid FK employees`, `weekday_mask text` (MON | TUE | WED | THU | FRI | SAT | SUN, or periodic cadence `W1_MON`..`W4_SUN`, `M1_W1_MON`..`M3_W4_SUN`), `assigned_hours numeric(5,2)`, `sequence smallint default 1`, `created_at timestamptz`, `updated_at timestamptz`. Unique (`template_id`, `employee_id`, `weekday_mask`). Indexes: (`template_id`), (`employee_id`).

_All columns (base_roster_entries, schema at migration 0029):_ `id`, `template_id`, `employee_id`, `weekday_mask`, `assigned_hours`, `sequence`, `created_at`.

### standing_assignments
`employee_id`, `job_item_id`, `start_date`, `end_date` nullable, `weekday_pattern` text[] nullable (blank = the job item's pattern), `hours_per_day` numeric(5,2) nullable (blank = from the job item), `is_active`, `created_by_user_id`, `version`. Generates daily `scheduled_work` (origin STANDING) on the job's working days, skipping public holidays (marker), weekly off and approved leave (TO_BE_COVERED markers).

_All columns (standing_assignments, schema at migration 0029):_ `id`, `employee_id`, `job_item_id`, `start_date`, `end_date`, `weekday_pattern`, `hours_per_day`, `is_active`, `version`, `created_by_user_id`, `created_at`, `updated_at`.

### reassignment_requests (temporary reassignment)
`reassignment_type` (REPLACE | MOVE | ADD | CANCEL), `date_from`, `date_to`, `original_employee_id`, `new_employee_id` nullable, `original_scheduled_work_id`/`standing_assignment_id` nullable, `target_job_item_id` nullable, `reason_category`, `reason`, `status` (PENDING | APPROVED | REJECTED | CANCELLED | EXPIRED), `requested_by_user_id`, `decided_by_user_id`, `decided_at`, `decision_note`, `batch_id` uuid nullable (indexed; groups Supervisor draft batch submissions), `batch_note` text nullable. Validation: `date_from >= today + reassignment_min_notice_days`. Approval creates scheduled_work with origin EXCEPTION and marks originals REASSIGNED.

_All columns (reassignment_requests, schema at migration 0029):_ `id`, `reassignment_type`, `date_from`, `date_to`, `original_employee_id`, `new_employee_id`, `original_scheduled_work_id`, `standing_assignment_id`, `target_job_item_id`, `hours_per_day`, `reason_category`, `reason`, `status`, `is_late_approval`, `is_orphaned`, `requested_by_user_id`, `decided_by_user_id`, `decided_at`, `decision_note`, `is_active`, `version`, `created_at`, `updated_at`, `batch_id`, `batch_note`.

### leave_requests
`employee_id`, `leave_type`, `from_date`, `to_date`, `status` (REQUESTED | APPROVED | REJECTED | CANCELLED), `reason`, `cover_employee_id` nullable FK employees (indexed; optional auto-cover worker assigned on approval across all working days of the leave, tagging `is_weekly_off_cover` if covering on their own weekly off day), `recorded_by_user_id` (supervisor), `approved_by_user_id`, `approved_at`. No balances: **leave taken** is a count (view) per worker, type and year from APPROVED rows. Leave never affects pay.

_All columns (leave_requests, schema at migration 0029):_ `id`, `employee_id`, `leave_type`, `from_date`, `to_date`, `status`, `reason`, `recorded_by_user_id`, `approved_by_user_id`, `approved_at`, `decision_note`, `is_active`, `version`, `created_at`, `updated_at`, `cover_employee_id`.

### alerts
`id uuid PK`, `alert_type text` (see the `alert_type` enumeration), `title text`, `message text`, `ref_type text` (for example LEAVE_REQUEST, EMPLOYEE_DOCUMENT), `ref_id uuid nullable`, `employee_id uuid nullable FK employees`, `target_user_id uuid nullable FK users`, `target_role text nullable`, `status text` (OPEN | RESOLVED | ARCHIVED), `resolved_at timestamptz nullable`, `resolved_by_user_id uuid nullable FK users`, `details jsonb default '{}'`, `version int default 1`, `created_at timestamptz`, `updated_at timestamptz`. Indexes: (`status`), (`target_role`), (`alert_type`), (`ref_type`, `ref_id`). Written by the worker jobs, leave approval, event upload, consent withdrawal and the payroll draft; shown on the dashboard (no push or email, DEC-62, DEC-64).

_All columns (alerts, schema at migration 0029):_ `id`, `alert_type`, `employee_id`, `target_user_id`, `target_role`, `ref_type`, `ref_id`, `title`, `message`, `status`, `details`, `resolved_at`, `resolved_by_user_id`, `created_at`.

### countries
The countries the system supports (Settings › Countries, DEC-96, migration 0045). `code varchar(2) PK` (ISO 3166-1 alpha-2, check `^[A-Z]{2}$`; never changes), `name`, `short_name`, `currency_code varchar(3)` (ISO 4217, check), `currency_symbol varchar(10)`, `time_zone varchar(64)` (IANA), `weekly_off_day` (MONDAY..SUNDAY, check), `map_bounds jsonb` (west, south, east, north; null: no boundary check), `sort_order int`, `is_active bool`, `created_at`, `updated_at`. `employees.country`, `worksites.country` and `public_holidays.country` reference it (`ON DELETE RESTRICT`); they replaced the `country IN ('AE', 'SA')` checks.

### public_holidays
`id uuid PK`, `holiday_date date`, `name text`, `country text (FK countries)`, `is_tentative bool not null default false` ("subject to moon sighting": the date may still move; display only, migration 0031), `created_by_user_id FK users`, `created_at timestamptz`. Unique (`holiday_date`, `country`). Index (`country`, `holiday_date`). A holiday over several days is one row per date; the web groups consecutive dates with the same name.

_All columns (public_holidays, schema at migration 0031):_ `id`, `holiday_date`, `name`, `country`, `is_tentative`, `created_by_user_id`, `created_at`.

### time_rules (planned times, break, seasons, levels)
`id uuid PK`, `name text`, `country text nullable`, `scope_type` (COMPANY | WORKSITES | DRIVERS | EMPLOYEE; TEAM only on inactive rows kept as history), `scope_employee_id` FK employees (the person for EMPLOYEE), `start_date date`, `end_date date nullable`, `accommodation_start time nullable`, `first_site_start time nullable`, `break_minutes int nullable`, `last_site_end time nullable`, `accommodation_end time nullable`, `standard_hours_change_minutes int nullable` (e.g. -120 in Ramadan), `notes text nullable`, `is_active bool default true`, `version int default 1`, `created_by_user_id FK users`, `created_at timestamptz`, `updated_at timestamptz`. Indexes: (`scope_type`, `scope_employee_id`), (`start_date`, `end_date`), (`country`). Check `ck_time_rules_scope_type`. **Levels (DEC-71, migration 0033):** a COMPANY rule with no end date is the company default (all five times), with an end date a season; resolution Employee > Drivers > Worksites > Company season > Company default, blanks inherit field by field; `applies_to` was dropped (outdoor-only/indoor-only rules became WORKSITES rules over the A+C / B sites; TEAM rules became one EMPLOYEE rule per crew member).

### time_rule_worksites (DEC-71, migration 0033)
The sites of a WORKSITES rule. `time_rule_id uuid FK time_rules ON DELETE CASCADE`, `worksite_id uuid FK worksites ON DELETE RESTRICT`, PK (`time_rule_id`, `worksite_id`), index `ix_time_rule_worksites_worksite` (`worksite_id`).

_All columns (time_rules, schema at migration 0033):_ `id`, `name`, `country`, `scope_type`, `scope_employee_id`, `start_date`, `end_date`, `accommodation_start`, `first_site_start`, `break_minutes`, `last_site_end`, `accommodation_end`, `standard_hours_change_minutes`, `notes`, `is_active`, `version`, `created_by_user_id`, `created_at`, `updated_at`.

### company_setting_values (effective-dated settings)
`id uuid PK`, `setting_key text`, `country text nullable` (NULL = all countries), `value jsonb`, `unit text nullable`, `effective_from date`, `effective_to date nullable`, `created_by_user_id FK users`, `created_at timestamptz`. Unique (`setting_key`, `country`, `effective_from`). Index (`setting_key`, `effective_from`). Rows are never edited in place: a change adds a row with a new `effective_from` (closing previous row at `new_effective_from - 1 day` per ADR-012), so past dates resolve to earlier values. Catalog in `03-business-rules.md`.

_All columns (company_setting_values, schema at migration 0029):_ `id`, `setting_key`, `country`, `value`, `unit`, `effective_from`, `effective_to`, `created_by_user_id`, `created_at`.

### consent_policies
`id uuid PK`, `version int`, `language text` (en/ar...), `title text`, `body text`, `published_at timestamptz`, `published_by_user_id FK users`, `created_at timestamptz`. Unique (`version`, `language`). Index (`version`, `language`). The app shows the latest version and prompts workers when `SETTINGS.location_policy_version` exceeds their accepted policy version.

_All columns (consent_policies, schema at migration 0029):_ `id`, `version`, `language`, `title`, `body`, `published_at`, `published_by_user_id`, `created_at`.

## Events and attendance

### mobile_event_logs (immutable facts + server verdict)
| Column | Type | Notes |
|---|---|---|
| event_id | uuid **PK** | device-generated |
| employee_id | uuid FK | from the token |
| device_id | uuid FK registered_devices | |
| job_id | uuid FK worksites | nullable hint |
| job_item_id | uuid FK | nullable hint |
| accommodation_id | uuid FK | nullable hint |
| event_type | text | enum |
| event_timestamp_utc | timestamptz | device time, never rewritten |
| location_captured_at_utc | timestamptz | nullable [DEC-13] |
| latitude, longitude | numeric(9,6) | nullable only for LOCATION_DISABLED without a fix |
| geom | geometry(Point,4326) | generated |
| accuracy_meters | real | |
| is_mock_location | bool | nullable |
| sequence_number | int | nullable |
| received_at_utc | timestamptz | server-generated |
| batch_id | uuid | upload batch |
| device_clock_skew_s | int | from the batch |
| processing_status | text | ACCEPTED/ENRICHED/REJECTED |
| error_reason | text | for REJECTED |
| server_site_id, server_accommodation_id | uuid | polygon containing the point |
| server_verdict | text | enum |
| distance_to_polygon_m | real | |
| flags | text[] | e.g. LOW_ACCURACY, CLOCK_SKEW |
Indexes: (employee_id, event_timestamp_utc), BRIN(received_at_utc), (processing_status) where not ENRICHED. Not partitioned in v1; revisit past ~50 M rows (ADR when needed).
The table is **append-only**, enforced in the database: the trigger `trg_mobile_event_logs_append_only` refuses any DELETE and any UPDATE of a device-reported column; only the server-enrichment columns change.

_All columns (mobile_event_logs, schema at migration 0029):_ `event_id`, `employee_id`, `device_id`, `job_id`, `job_item_id`, `accommodation_id`, `event_type`, `event_timestamp_utc`, `location_captured_at_utc`, `latitude`, `longitude`, `geom`, `accuracy_meters`, `is_mock_location`, `sequence_number`, `device_clock_utc`, `server_received_at`, `is_processed`, `raw_payload`, `batch_id`, `device_clock_skew_s`, `processing_status`, `error_reason`, `server_site_id`, `server_accommodation_id`, `server_verdict`, `distance_to_polygon_m`, `flags`.

### site_visits (derived, rebuilt per recompute)
`employee_id`, `work_date`, `place_type` (SITE/ACCOMMODATION), `worksite_id`/`accommodation_id`, `entry_event_id`, `exit_event_id` nullable, `entry_at`, `exit_at`, `exit_inferred` bool, `last_inside_at`, `counts_as_completed` bool. Indexes `ix_site_visits_entry_event_id` and `ix_site_visits_exit_event_id` (migration 0047, PERF-1: the yearly purge checks them for each deleted event).

_All columns (site_visits, schema at migration 0029):_ `id`, `employee_id`, `work_date`, `place_type`, `worksite_id`, `accommodation_id`, `entry_event_id`, `exit_event_id`, `entry_at`, `exit_at`, `exit_inferred`, `last_inside_at`, `counts_as_completed`, `duration_minutes`, `flags`, `created_at`.

### tracking_gaps (derived)
`employee_id`, `work_date`, `disabled_event_id`, `enabled_event_id` nullable, `started_at`, `ended_at`, `duration_minutes`, `disabled_lat/lng`, `disabled_location_captured_at`, `resumed_lat/lng`, `distance_between_m`, `start_inside_site_id`, `end_inside_site_id`, `is_inferred`. Indexes `ix_tracking_gaps_disabled_event_id` and `ix_tracking_gaps_enabled_event_id` (migration 0047, PERF-1).

_All columns (tracking_gaps, schema at migration 0029):_ `id`, `employee_id`, `work_date`, `disabled_event_id`, `enabled_event_id`, `started_at`, `ended_at`, `duration_minutes`, `disabled_latitude`, `disabled_longitude`, `disabled_location_captured_at`, `resumed_latitude`, `resumed_longitude`, `distance_between_m`, `start_inside_site_id`, `end_inside_site_id`, `is_inferred`, `created_at`.

### attendance_records
`employee_id`, `work_date`, `current_calculation_id` FK nullable, `business_status`, `review_status`, `locked` bool (payroll finalized). **Unique (employee_id, work_date)**.

_All columns (attendance_records, schema at migration 0029):_ `id`, `employee_id`, `work_date`, `current_calculation_id`, `business_status`, `review_status`, `locked`, `created_at`, `updated_at`.

### attendance_calculations (immutable versions)
`attendance_record_id`, `version_no` (unique with record), `input_hash`, `calculated_at`, `engine_version`, `reason` (NEW_EVENTS, SCHEDULE_CHANGE, SETTINGS_CHANGE, MANUAL, CORRECTION, POST_FINALIZATION), planned values (`planned_accommodation_departure`, `planned_first_site_start`, `planned_last_site_end`, `planned_accommodation_return`, `planned_break_minutes`), actuals (`first_site_entry_at`, `last_site_exit_at`, `accommodation_departure_at`, `accommodation_return_at`), `break_minutes_used`, `break_source`, `elapsed_site_minutes`, `shift_span_minutes`, `productive_minutes`, `transit_minutes`, `offsite_minutes`, `idle_minutes` (movement split, INFERRED; see 05 section 6b), `unaccounted_minutes` (tracking-off minutes inside the shift span minus break used), `worked_minutes`, `required_minutes`, `variation_minutes`, `shortfall_minutes`, `grace_minutes`, `grace_applied`, `ot1_minutes`, `ot2_minutes`, `ot_threshold_minutes` (= the day's required minutes), `day_type` (NORMAL/WEEKLY_OFF/OT2_DAY), `assigned_count`, `completed_count`, `business_status`, `flags` text[], `review_reasons` text[], `visits_snapshot` jsonb, `gaps_snapshot` jsonb, `inputs_snapshot` jsonb (settings, rule pack, salary-line values, scheduled work ids), `source_event_ids` uuid[].
Never updated after insert.

_All columns (attendance_calculations, schema at migration 0029):_ `id`, `attendance_record_id`, `version_no`, `input_hash`, `calculated_at`, `engine_version`, `reason`, `planned_accommodation_departure`, `planned_first_site_start`, `planned_break_minutes`, `planned_last_site_end`, `planned_accommodation_return`, `planned_total_minutes`, `planned_worked_minutes`, `standard_hours_minutes`, `accommodation_departure_at`, `first_site_entry_at`, `break_minutes_used`, `break_source`, `last_site_exit_at`, `accommodation_return_at`, `elapsed_site_minutes`, `shift_span_minutes`, `unaccounted_minutes`, `worked_minutes`, `required_minutes`, `variation_minutes`, `shortfall_minutes`, `grace_minutes`, `grace_applied`, `satisfied`, `productive_minutes`, `transit_minutes`, `offsite_minutes`, `idle_minutes`, `ot1_minutes`, `ot2_minutes`, `ot_threshold_minutes`, `day_type`, `assigned_count`, `completed_count`, `business_status`, `flags`, `review_reasons`, `visits_snapshot`, `gaps_snapshot`, `inputs_snapshot`, `source_event_ids`.

### attendance_comments
`attendance_id` (record), `author_user_id`, `comment_type`, `comment_text`, `scheduled_work_id` nullable. Append-only.

_All columns (attendance_comments, schema at migration 0029):_ `id`, `attendance_id`, `author_user_id`, `comment_type`, `comment_text`, `scheduled_work_id`, `created_at`.

### attendance_approvals
`attendance_id`, `reviewer_user_id`, `decision`, `comment` (required when REJECTED), `calculation_id` (the version decided). Append-only.

_All columns (attendance_approvals, schema at migration 0029):_ `id`, `attendance_id`, `reviewer_user_id`, `decision`, `comment`, `calculation_id`, `created_at`.

### attendance_manual_times (manual times, Engineer and Admin)
Times entered by hand for a worker's day when the phone's record is missing or wrong (Engineer in scope, Admin), with a required `reason`, audited. A new calculation version uses them. `employee_id`, `work_date`, `first_site_entry_at`, `last_site_exit_at`, `accommodation_departure_at`, `accommodation_return_at`, `reason`, `is_active`, `created_by_user_id`. Migration 0026.

_All columns (attendance_manual_times, schema at migration 0029):_ `id`, `employee_id`, `work_date`, `first_site_entry_at`, `last_site_exit_at`, `accommodation_departure_at`, `accommodation_return_at`, `reason`, `is_active`, `created_by_user_id`, `created_at`.

### pending_visits
`scheduled_work_id` FK (unique), `occurrence_id` nullable, `worksite_id`, `employee_id`, `due_date`, `detected_on` date, `status` (OPEN/EXPLAINED/RESCHEDULED/CLOSED), `explanation_comment_id` nullable, `rescheduled_to_scheduled_work_id` nullable, `closed_by_user_id`, `closed_reason`, `closed_at`. Index (status, due_date). Detected by the day-close job (05 section 6c).

_All columns (pending_visits, schema at migration 0029):_ `id`, `scheduled_work_id`, `occurrence_id`, `worksite_id`, `employee_id`, `due_date`, `detected_on`, `status`, `explanation_comment_id`, `rescheduled_to_scheduled_work_id`, `closed_by_user_id`, `closed_reason`, `closed_at`, `created_at`.

### employee_last_position (live map)
`employee_id` PK/FK, `last_event_id`, `event_type`, `latitude`, `longitude`, `accuracy_meters`, `event_timestamp_utc`, `received_at_utc`, `server_verdict`, `server_site_id`, `tracking_enabled` bool (false after LOCATION_DISABLED until LOCATION_ENABLED). One row per employee, upserted when an event is enriched **only if the event's `event_timestamp_utc` is newer than the stored one** (a late upload never overwrites a newer position). Also stores `last_contact_at` (the device's `last_seen_at`) so the map can show both the age of the position and the last contact. The live state (ACTIVE/OFFLINE/NOT_SCHEDULED) is **computed at read time** from `received_at_utc`, today's schedule and `live_active_window_minutes`; it is not stored. Rebuildable from `mobile_event_logs`. Index `ix_employee_last_position_last_event_id` (migration 0047, PERF-1); the yearly purge deletes a row whose event it purges (PRIV-5).

_All columns (employee_last_position, schema at migration 0029):_ `employee_id`, `last_event_id`, `event_type`, `latitude`, `longitude`, `accuracy_meters`, `event_timestamp_utc`, `received_at_utc`, `server_verdict`, `server_site_id`, `tracking_enabled`, `last_contact_at`.

### live_location_access_logs (surveillance audit trail)
`id` UUID PK, `user_id` FK (users.id), `access_type` (`POLL` | `STREAM`), `filters` jsonb, `client_ip` string nullable, `user_agent` string nullable, `created_at` timestamp with time zone (default now UTC). Dedicated audit table keeping real-time location views accountable without flooding the general business audit log. Indexes on `(user_id, created_at)` and `(created_at)`. See ADR-019.

_All columns (live_location_access_logs, schema at migration 0029):_ `id`, `user_id`, `access_type`, `filters`, `client_ip`, `user_agent`, `created_at`.

### stream_tickets (multi-process live stream authentication)
`ticket` varchar(64) PK, `user_id` FK (users.id), `role` varchar(50), `employee_id` FK (employees.id) nullable, `created_at` timestamp with time zone (default now UTC), `expires_at` timestamp with time zone, `consumed_at` timestamp with time zone nullable. Short-lived (30s) single-use tickets for Server-Sent Events stream authentication. Multi-process safe: atomic update with `consumed_at IS NULL AND expires_at > now()` ensures single-use consumption across any number of backend instances. Index on `(expires_at)`.

_All columns (stream_tickets, schema at migration 0029):_ `ticket`, `user_id`, `role`, `employee_id`, `created_at`, `expires_at`, `consumed_at`.

Transport tables (vehicles, runs, stops, passengers) were never built: the client dropped transport (owner, 18-19 Nov 2026).

## Salary and payroll

### employee_salary (actual pay)
`employee_id`, `effective_from` date, `standard_hours` numeric(4,1), `basic_salary`, `special_allowance`, `fixed_ot_amount`, `bonus`, `telephone_allowance`, `housing_transport_allowance` (numeric(14,2)), `break_minutes` int nullable (default daily unpaid break duration for explainability in attendance calculation), `change_source` varchar(50) nullable (e.g. `'CREW_BREAK'` when propagated from supervisor), `import_batch_id`, `created_by_user_id`. Unique (employee_id, effective_from). History is kept; the last change date and difference are computed from the last two rows. Gratuity, leave salary, provisions and totals are **not stored** (calculated; snapshotted at payroll approval).

_All columns (employee_salary, schema at migration 0029):_ `id`, `employee_id`, `effective_from`, `standard_hours`, `basic_salary`, `special_allowance`, `fixed_ot_amount`, `bonus`, `telephone_allowance`, `housing_transport_allowance`, `import_batch_id`, `created_by_user_id`, `created_at`, `updated_at`, `break_minutes`, `change_source`.

### salary_revisions (job budget only)
`code` unique, `name`, `country`, `effective_from`, `effective_to` nullable, `status`, `notes`, `suffix_label` text nullable (display suffix for grade lines, default the year of `effective_from`; `G3C` is shown as `G3C-2026`, DEC-58). A revision may contain only the grades that changed.

_All columns (salary_revisions, schema at migration 0029):_ `id`, `code`, `name`, `country`, `effective_from`, `effective_to`, `status`, `notes`, `created_at`, `updated_at`, `suffix_label`.

### salary_revision_lines (job budget only)
`revision_id`, `grade_code` (base code per DEC-58; never stored with a suffix), `grade_group_title`, `basic_salary`, `special_allowance`, `fixed_ot_amount`, `bonus`, `visa_provision`, `air_ticket_provision`, `uniform_provision`, `medical_provision`, `accommodation_provision`, `transportation_provision` (nullable), `telephone_allowance` and `housing_transport_allowance` (numeric, default 0; migration 0023), `break_minutes` int nullable. Unique (revision_id, grade_code). Used only to price job items in the budget: hourly rate = (basic + special + fixed OT + bonus + telephone + housing/transport + the line's six provisions + gratuity basic/365x30 + leave salary basic/12) x (1 + `hr_overhead_rate`) / `standard_ot_divisor_hours` (DEC-59). Payroll's actual cost uses the settings provisions instead.

_All columns (salary_revision_lines, schema at migration 0029):_ `id`, `revision_id`, `grade_code`, `grade_group_title`, `basic_salary`, `special_allowance`, `fixed_ot_amount`, `bonus`, `visa_provision`, `air_ticket_provision`, `uniform_provision`, `medical_provision`, `accommodation_provision`, `transportation_provision`, `created_at`, `updated_at`, `break_minutes`, `telephone_allowance`, `housing_transport_allowance`.

### payroll_runs
`period_start`, `period_end`, `country`, `status` (DRAFT | APPROVED | CANCELLED), `run_no` (re-runs of the same period; continues after a cancelled run), `created_by` (system or user), `scheduled_for`, `approved_by_user_id`, `approved_at`, `calculation_version`. The period is always one calendar month, and a country has one live run per month: DRAFT runs are replaced by re-runs, a cancelled DRAFT is kept with status CANCELLED and ignored, an APPROVED run is final; no two live runs of a country share a day (DEC-79, checked by the service).

_All columns (payroll_runs, schema at migration 0029):_ `id`, `period_start`, `period_end`, `country`, `status`, `run_no`, `created_by`, `created_by_user_id`, `scheduled_for`, `approved_by_user_id`, `approved_at`, `calculation_version`, `totals_snapshot`, `notes`, `created_at`, `updated_at`.

### payroll_records (immutable once the run is APPROVED)
`payroll_run_id`, `employee_id`, `salary_id` (the salary version used), `standard_hours`, `scheduled_hours`, `worked_hours`, `paid_leave_hours`, `unpaid_leave_hours`, `shortfall_hours` (missed hours), `missed_hours_deduction`, `ot1_hours`, `ot2_hours`, `salary_portion`, `ot1_amount`, `ot2_amount`, `gross_pay`, `net_pay` (= gross_pay - missed_hours_deduction), `gratuity`, `leave_salary`, `provisions`, `per_month_provision`, `total_staff_cost`, `hr_oh_amount`, `final_total_staff_cost` (numeric(14,2)), `snapshot` jsonb (everything used). Unique (payroll_run_id, employee_id).

_All columns (payroll_records, schema at migration 0029):_ `id`, `payroll_run_id`, `employee_id`, `salary_id`, `standard_hours`, `scheduled_hours`, `worked_hours`, `paid_leave_hours`, `unpaid_leave_hours`, `shortfall_hours`, `missed_hours_deduction`, `ot1_hours`, `ot2_hours`, `salary_portion`, `ot1_amount`, `ot2_amount`, `gross_pay`, `net_pay`, `gratuity`, `leave_salary`, `provisions`, `per_month_provision`, `total_staff_cost`, `hr_oh_amount`, `final_total_staff_cost`, `snapshot`, `created_at`, `updated_at`.

### job_cost_allocations
`payroll_record_id`, `worksite_id`, `worked_minutes` (approved attended minutes at the worksite in the month; scheduled minutes when the record's `snapshot.cost_allocation_basis` is SCHEDULED; for SUPERVISION, the crew's attended minutes there; 0 for the pool), `allocated_amount`, `kind` (DIRECT: the person's own minutes; SUPERVISION: a non-worker costed by responsibility or by the overhead pool, DEC-77), `staff_type` (the employee's staff type when allocated; budget vs actual matches SUPERVISION cost to budget-only lines by it).

_All columns (job_cost_allocations, schema at migration 0038):_ `id`, `payroll_record_id`, `worksite_id`, `worked_minutes`, `allocated_amount`, `kind`, `staff_type`, `created_at`.

## Operations

### archive_records (yearly archives, DEC-38)
One row per yearly archive file: `year`, `file_name`, `file_path`, `file_size_bytes`, `sha256_checksum`, `encryption_algo`, `record_count`, `status`, `archived_at`, `verified_at`, `purged_at`, `purged_record_count`, `details` jsonb. Runbook 10. Migration 0014.

_All columns (archive_records, schema at migration 0029):_ `id`, `year`, `file_name`, `file_path`, `file_size_bytes`, `sha256_checksum`, `encryption_algo`, `record_count`, `status`, `archived_at`, `verified_at`, `purged_at`, `purged_record_count`, `details`, `created_at`.

### sync_changes (mobile change log)
`id bigint generated always as identity` (**the cursor**), `employee_id`, `entity_type`, `entity_id` text, `entity_version` int, `op`, `payload` jsonb, `priority` smallint (0 normal, 1 affects today/tomorrow), `created_at`. Indexes (employee_id, id). A device cursor below the setting `sync_cursor_floor` gets `SNAPSHOT_REQUIRED` and must take a new snapshot. The daily `retention_purge` job deletes rows older than 60 days, but nothing advances `sync_cursor_floor`, so a phone offline for longer is not told to take a new snapshot and misses the deleted changes (audit finding).

_All columns (sync_changes, schema at migration 0029):_ `id`, `employee_id`, `entity_type`, `entity_id`, `entity_version`, `op`, `payload`, `priority`, `created_at`.

### import_batches / import_rows
Batch: `kind`, `filename`, `file_hash`, `uploaded_by_user_id`, `status` (UPLOADED, PREVIEWED, COMMITTED, FAILED, ROLLED_BACK), `summary` jsonb, `committed_at`. Row: `batch_id`, `sheet`, `row_number`, `natural_key`, `status` (OK/WARNING/ERROR), `codes` text[], `messages` jsonb, `normalized` jsonb.

_All columns (import_batches, schema at migration 0029):_ `id`, `kind`, `filename`, `file_hash`, `template_version`, `uploaded_by_user_id`, `status`, `summary`, `committed_at`, `created_at`, `updated_at`.

_All columns (import_rows, schema at migration 0029):_ `id`, `batch_id`, `sheet`, `row_number`, `natural_key`, `action`, `status`, `codes`, `messages`, `diff`, `normalized`, `raw_row`, `created_at`.

### audit_logs (append-only)
`id bigint identity`, `actor_user_id`, `actor_role`, `action`, `entity_type`, `entity_id`, `diff` jsonb (safe: no secrets), `reason`, `ip`, `created_at`. Append-only by the application (no code updates or deletes rows); the database role `fw_app` is not restricted, so this is not enforced in the database.

_All columns (audit_logs, schema at migration 0029):_ `id`, `actor_user_id`, `actor_role`, `action`, `entity_type`, `entity_id`, `diff`, `reason`, `ip`, `created_at`.

### generated_reports
`report_key`, `country`, `period_start`, `period_end`, `kind` (MONTH_END | ON_DEMAND), `params` jsonb, `file_name` (`<Company>_<Report>_<Country>_<Period>_generated-<datetime>.xlsx`), `file_ref` (storage key), `payroll_run_id` nullable, `version_no` (re-generations), `status` (DRAFT | APPROVED), `sha256` text, `file_size_bytes` bigint, `generated_by` (system or user), `generated_at`, `visible_roles` text[]. Never deleted; every copy stays downloadable. Retention per 14.

_All columns (generated_reports, schema at migration 0029):_ `id`, `report_key`, `country`, `period_start`, `period_end`, `kind`, `params`, `file_name`, `file_ref`, `file_size_bytes`, `file_hash`, `payroll_run_id`, `version_no`, `status`, `visible_roles`, `generated_by`, `generated_at`, `created_at`.

### map_usage_counters (Google Maps usage, Batch 8, ADR-033)
`environment` (APP_ENV), `month` (first day of the month), `kind` (MAP_LOAD | GEOCODE), `count`, `updated_at`. Unique (`environment`, `month`, `kind`); incremented by an upsert. Counts only, no user, place or position. Soft limits are company settings `map_loads_soft_limit_month` (7,200) and `geocodes_soft_limit_month` (2,400), effective 2026-01-01 (migration 0028).

_All columns (map_usage_counters, schema at migration 0029):_ `id`, `environment`, `month`, `kind`, `count`, `updated_at`.

### scheduled_job_runs (timed-job state, migration 0032)
One row per timed job (`job_name` PK, for example `day_close_AE`, `roster_materialise`): `last_started_at`, `last_success_at`, `last_covered_date` (day-based jobs: the last site day done), `last_failure_at`, `last_error`, `last_result` jsonb, `success_count`. Written by the scheduler after each run and read to decide what is due, so any runner (worker container or API with `RUN_SCHEDULER_IN_API`) catches up after a gap. Shown in Settings → System.

### background_jobs (on-demand jobs with progress, Batch 9 step 4)
`kind` (e.g. `payroll_draft`), `dedupe_key` (one QUEUED or RUNNING job per key: partial unique index `uq_background_jobs_active_key`), `status` (QUEUED | RUNNING | SUCCEEDED | FAILED | INTERRUPTED), `params` jsonb, `phase`, `progress_done`, `progress_total`, `result` jsonb, `error_code`, `error_message`, `created_by_user_id` (FK users, SET NULL), `created_at`, `started_at`, `finished_at`, `heartbeat_at`. Index (`kind`, `status`). A QUEUED or RUNNING job whose `heartbeat_at` is over 2 minutes old is stored as INTERRUPTED (its process stopped). Rows are small and kept; a retention rule can come with the audit.

_All columns (background_jobs, schema at migration 0029):_ `id`, `kind`, `dedupe_key`, `status`, `params`, `phase`, `progress_done`, `progress_total`, `result`, `error_code`, `error_message`, `created_by_user_id`, `created_at`, `started_at`, `finished_at`, `heartbeat_at`.

### report_exports (background export jobs)
`report_key`, `format` (xlsx | csv | pdf), `status` (PENDING | PROCESSING | COMPLETED | FAILED), `filters` jsonb, `requested_by_user_id` (FK to users), `file_ref` (storage key), `file_name`, `file_size_bytes`, `sha256`, `error_message`, `created_at`, `completed_at`.

_All columns (report_exports, schema at migration 0029):_ `id`, `report_key`, `format`, `status`, `params`, `requested_by_user_id`, `file_name`, `file_ref`, `file_size_bytes`, `file_hash`, `error_message`, `created_at`, `completed_at`.

## Retention and volume (see 14)
High-volume tables: `mobile_event_logs` (~22 M rows/year at 500 workers pinging every 5 min), `sync_changes`, `audit_logs`. Archive/export old data with stable IDs and checksums; never delete events needed to explain finalized attendance or payroll without an approved retention policy.
