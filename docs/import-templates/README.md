# Import template (v1.0)

`FieldWorkerTracker_Import_Template_v1.0.xlsx` is the workbook the client fills in: 15 data tabs (header row 4, columns found by name so they may be moved, data from row 5, grey EXAMPLE rows with fictional or sample values; **Company_Settings is the exception**: its rows are the real current defaults, unmarked, so a fresh import sets them. Edit a value or delete a row before importing. `ot2_weekdays` is gone, Batch 7), plus README, Lists, SGD_Aliases and Field_Dictionary (every column, its rule and the client file column it comes from).

Tabs: Groups, Zones, Accommodations, Employees, Employee_Reporting, Employee_Salary, Worksites, Job_Items, Worksite_Supervisors (who sees which worksite, DEC-57), Leave (optional; read since v1.22.0, optional `status` APPROVED or PENDING at the end, blank = APPROVED), Public_Holidays (optional), Salary_Revisions and Salary_Revision_Lines (job budget only; optional `telephone_allowance` and `housing_transport_allowance` at the end of the lines sheet, blank = 0), Company_Settings, Time_Rules.

Cell rules (also on the workbook README and the import preview): a **blank cell keeps the existing value**; **`_` clears** a value; nothing is ever deleted by an import; the import shows new / updated (old -> new) / unchanged / clashes and changes nothing until confirmed. `Worksites` and `Accommodations` include an optional `boundary_polygon` column (accepting GeoJSON Polygon or WKT `POLYGON((lng lat, ...))`). You may upload either the full workbook, a single-sheet workbook with matching sheet name, or select specific sheet(s) directly on the Imports screen.

- The importer contract is `docs/11-import-pipeline.md`; the screens are in `docs/design/D6-import-and-setup.md`.
- In the final system the template is **generated from the importer's sheet registry** so they cannot drift; use the `import-column` skill when changing columns, and bump the file name version.
- Do not commit the client's original files (names, salaries). Examples use values taken from their files for realism; replace with fictional data for seed files.

**Staff types, grade codes and group codes (DEC-60).** The Lists sheet of a downloaded template carries the current lists (`staff_grade_description`, `grade_code`). An unknown staff type is an import error: an Admin adds it first in Settings → Managed Lists. A grade code on Employees or Job_Items must have a line in an active salary revision, in the database or in the same file's Salary_Revision_Lines; otherwise it is an error. A new group's code must be 3 digits.

## Sheet reference (generated from the import registry, 25 Nov 2026)
Every sheet and column the importer reads, in commit order, taken from `backend/src/fw/modules/imports/registry.py` (the same source as the workbook). Regenerate this section when a column changes (`import-column` skill).

### 1. Groups
Groups customers and worksites into contracts or billing accounts. Key: `group_code`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `group_code` | Required | text |  | Unique group code, e.g. 102. |
| `group_name` | Required | text |  | Group display name. |

### 2. Zones
Used for geographical sorting and assignment grouping. Key: `zone_code`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `zone_code` | Required | text |  | Unique zone code, e.g. 2. |
| `zone_name` | Required | text |  | Zone display name. |

### 3. Accommodations
Worker residences. Boundaries are drawn in the boundary queue. Key: `accommodation_code`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `accommodation_code` | Required | text |  | Unique code. |
| `name` | Required | text |  | Accommodation name. |
| `address` | Optional | text |  | Address or description. |
| `country` | Required | text | AE, SA | AE or SA. |
| `notes` | Optional | text |  | Free text. |
| `boundary_polygon` | Optional | text |  | Optional GeoJSON Polygon or WKT POLYGON((lng lat, ...)). Blank keeps existing boundary. |

### 4. Employees
Workers, supervisors, superintendents, engineers and admins. Key: `tally_id`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `tally_id` | Required | text |  | Unique ID, kept as text; also the login username. |
| `name` | Required | text |  | Full name without suffixes. |
| `role` | Required | text | WORKER, SUPERVISOR, SUPERINTENDENT, ENGINEER | System role. |
| `grade_code` | Required | text |  | Grade code (e.g. G2B, G1C). |
| `staff_grade_description` | Conditional | text |  | Required for WORKER role. A value from the staff type list (DEC-60). |
| `country` | Required | text | AE, SA | AE or SA. |
| `weekly_off_day` | Optional | text | MONDAY, TUESDAY, WEDNESDAY, THURSDAY, FRIDAY, SATURDAY, SUNDAY | Weekly off day. Blank = company default. |
| `is_driver` | Optional | bool |  | Y/N. Blank = N. |
| `accommodation_code` | Optional | text |  | Must exist in Accommodations. |
| `join_date` | Optional | date |  | YYYY-MM-DD. |
| `employment_end_date` | Optional | date |  | YYYY-MM-DD. The last working day: payroll pays up to and including it, prorated by calendar days (DEC-90). |
| `visa_expiry_date` | Optional | date |  | Document expiry YYYY-MM-DD. |
| `passport_expiry_date` | Optional | date |  | Document expiry YYYY-MM-DD. |
| `emirates_id_expiry_date` | Optional | date |  | Document expiry YYYY-MM-DD. |
| `labour_card_expiry_date` | Optional | date |  | Document expiry YYYY-MM-DD. |
| `driving_licence_expiry_date` | Optional | date |  | Document expiry YYYY-MM-DD. |
| `phone` | Optional | text |  | Contact phone number. |
| `email` | Optional | text |  | Contact email; required for web login roles. |
| `notes` | Optional | text |  | Free text notes. |

### 5. Employee_Reporting
Fixed crew hierarchy links (DEC-10): Workers link to exactly one Supervisor (manager role SUPERVISOR). Superintendents and Engineers attach ONLY to Supervisors. Workers inherit leadership transitively. Key: `employee_tally_id` + `manager_tally_id` + `relationship`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `employee_tally_id` | Required | text |  | The person being reported on (Worker for SUPERVISOR links; Supervisor for SUPERINTENDENT/ENGINEER links). |
| `manager_tally_id` | Required | text |  | The manager (must have role matching relationship: SUPERVISOR, SUPERINTENDENT, or ENGINEER). |
| `relationship` | Required | text | SUPERVISOR, SUPERINTENDENT, ENGINEER | SUPERVISOR (for workers; max 1 per worker), or SUPERINTENDENT / ENGINEER (attaches to supervisors only). |
| `notes` | Optional | text |  | Free text notes. |

### 6. Employee_Salary
Effective-dated fixed salary components used for payroll calculations. Key: `tally_id` + `effective_from`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `tally_id` | Required | text |  | Must exist in Employees. |
| `effective_from` | Optional | date |  | First day this salary applies. Blank = first day of next payroll month. |
| `standard_hours` | Required | decimal |  | Standard working hours per day (8, 10 or 12). |
| `basic_salary` | Required | decimal |  | Monthly basic salary. |
| `special_allowance` | Optional | decimal |  | Monthly special allowance. |
| `fixed_ot_amount` | Optional | decimal |  | Fixed overtime amount. |
| `bonus` | Optional | decimal |  | Monthly bonus. |
| `telephone_allowance` | Optional | decimal |  | Telephone allowance. |
| `housing_transport_allowance` | Optional | decimal |  | Housing / transport allowance. |
| `notes` | Optional | text |  | Free text notes. |

### 7. Worksites
Worksites with boundary polygons. Key: `job_number`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `job_number` | Required | text |  | Exact format 32A14119. |
| `job_name` | Required | text |  | Worksite title. |
| `renewal_reference` | Optional | text |  | Contract renewal code. |
| `group_code` | Required | text |  | FK Groups. |
| `zone_code` | Required | text |  | FK Zones. |
| `customer_type` | Optional | text | Direct, Indirect | Direct or Indirect. |
| `country` | Required | text | AE, SA | AE or SA. |
| `is_outdoor` | Required | bool |  | Y/N. |
| `contract_start_date` | Optional | date |  | YYYY-MM-DD. |
| `contract_end_date` | Optional | date |  | YYYY-MM-DD. |
| `labour_budget_amount` | Optional | decimal |  | Manual contract budget override. |
| `notes` | Optional | text |  | Free text notes. |
| `boundary_polygon` | Optional | text |  | Optional GeoJSON Polygon or WKT POLYGON((lng lat, ...)). Blank keeps existing boundary. |

### 8. Job_Items
Staffing line items and recurring schedules. Key: `job_number` + `sub_item_code`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `job_number` | Required | text |  | FK Worksites. |
| `sub_item_code` | Required | text |  | Sub item code, e.g. A. |
| `staff_grade_description` | Required | text |  | A value from the staff type list (DEC-60). |
| `planned_grade_code` | Required | text |  | Base grade code. |
| `deployment_type` | Required | text | PERMANENT, REMOTE | PERMANENT or REMOTE. |
| `frequency_unit` | Required | text | WEEK, MONTH, QUARTER, YEAR | Recurrence unit. |
| `occurrences_per_period` | Required | decimal |  | Occurrences count. |
| `period_interval` | Optional | int |  | Interval, default 1. |
| `weekday_pattern` | Optional | text |  | Days pattern. |
| `required_staff_count` | Required | int |  | Required workers count. |
| `hours_per_occurrence_per_staff` | Required | decimal |  | Hours per shift per worker. |
| `break_override_minutes` | Optional | int |  | Override break. |
| `start_date` | Optional | date |  | YYYY-MM-DD. |
| `end_date` | Optional | date |  | YYYY-MM-DD. |
| `notes` | Optional | text |  | Free text notes. |

### 9. Leave
Historical or scheduled worker leaves (owner decision 25 Nov 2026). Validated like the Admin leave import; approved leave takes the worker off the materialised roster. Key: `tally_id` + `from_date`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `tally_id` | Required | text |  | FK Employees. |
| `leave_type` | Required | text | ANNUAL, SICK, UNPAID, EMERGENCY, OTHER | Leave type. |
| `from_date` | Required | date |  | Start date YYYY-MM-DD. |
| `to_date` | Required | date |  | End date YYYY-MM-DD. |
| `reason` | Optional | text |  | Reason note. |
| `status` | Optional | text | APPROVED, PENDING | APPROVED (default, as the Admin leave import) or PENDING: waits for approval in the approvals inbox. |

### 10. Public_Holidays
Holidays qualify for OT2 overtime. Handled in Phase 03. Key: `holiday_date` + `country`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `holiday_date` | Required | date |  | Holiday calendar date YYYY-MM-DD. |
| `holiday_name` | Required | text |  | Holiday name. |
| `country` | Required | text | AE, SA | AE or SA. |
| `notes` | Optional | text |  | Free text notes. |
| `is_tentative` | Optional | bool |  | Y when the date depends on moon sighting (shown with a moon icon). Blank keeps the current value; N for a new row. |

A new holiday on a date that has attendance inside an approved payroll is an error (`HOLIDAY_PAYROLL_LOCKED`).

### 11. Salary_Revisions
Budget pricing revisions for job cost allocation. Key: `revision_code`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `revision_code` | Required | text |  | Revision code. |
| `revision_name` | Required | text |  | Revision title. |
| `country` | Required | text | AE, SA | AE or SA. |
| `effective_from` | Required | date |  | Start date YYYY-MM-DD. |
| `status` | Required | text | DRAFT, ACTIVE, ARCHIVED, APPROVED | Status. |
| `notes` | Optional | text |  | Notes. |

### 12. Salary_Revision_Lines
Grade-level budget costing lines. Key: `revision_code` + `grade_code`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `revision_code` | Required | text |  | FK Salary_Revisions. |
| `grade_code` | Required | text |  | Base grade code. |
| `grade_group_title` | Required | text |  | Group title. |
| `basic_salary` | Required | decimal |  | Basic. |
| `special_allowance` | Optional | decimal |  | Special. |
| `fixed_ot_amount` | Optional | decimal |  | Fixed OT. |
| `bonus` | Optional | decimal |  | Bonus. |
| `visa_provision` | Required | decimal |  | Visa. |
| `air_ticket_provision` | Required | decimal |  | Air ticket. |
| `uniform_provision` | Required | decimal |  | Uniform. |
| `medical_provision` | Required | decimal |  | Medical. |
| `accommodation_provision` | Required | decimal |  | Accommodation. |
| `transportation_provision` | Optional | decimal |  | Transport. |
| `notes` | Optional | text |  | Notes. |
| `telephone_allowance` | Optional | decimal |  | Telephone allowance per month (job budget only; blank = 0). |
| `housing_transport_allowance` | Optional | decimal |  | Housing/transport allowance per month (job budget only; blank = 0). |

### 13. Company_Settings
Effective-dated settings values (overtime rates, provisions, grace periods). Key: `setting_key` + `country` + `effective_from`. Rows are the real defaults (not examples).

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `setting_key` | Required | text |  | Catalog key (e.g. provision_visa, ot1_multiplier). |
| `value` | Required | json |  | Setting value (number, text, or json). |
| `unit` | Optional | text |  | Unit (AED, SAR, min, ratio). |
| `country` | Optional | text | AE, SA | Country or blank for global. |
| `effective_from` | Required | date |  | Effective date YYYY-MM-DD. |
| `status` | Optional | text | GIVEN_BY_CLIENT, PROPOSED_DEFAULT | Status tag. |
| `description` | Optional | text |  | Setting documentation. |

### 14. Time_Rules
Effective-dated time rules by level (DEC-71): COMPANY_DEFAULT, COMPANY_SEASON, WORKSITES, DRIVERS or EMPLOYEE. Key: `rule_name` + level scope + employee + `start_date`. Blank times are inherited from the level below; the company default must set all five (`DEFAULT_RULE_INCOMPLETE`). The three new columns are at the end, so files made with the older template still import: there `scope_type` COMPANY is a default (no end date) or a season (an end date). `scope_type` TEAM (`TEAM_RULES_REMOVED`) and `applies_to` OUTDOOR_ONLY or INDOOR_ONLY (`APPLIES_TO_REMOVED`) are refused: use EMPLOYEE rules per person or a WORKSITES rule with the sites' job numbers. Worksites rules get their sites after the Worksites sheet is committed, so sites added by the same file count.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `rule_name` | Required | text |  | Rule label. |
| `country` | Optional | text | AE, SA | Country code. |
| `scope_type` | Optional | text | COMPANY, WORKSITES, DRIVERS, EMPLOYEE | Older files. Leave blank and use `level`. TEAM is refused. |
| `scope_id` | Optional | text |  | Older files: the employee's Tally ID. Use `employee`. |
| `applies_to` | Optional | text | ALL | Older files only; must be ALL or blank. |
| `start_date` | Required | date |  | Takes effect from YYYY-MM-DD. |
| `end_date` | Optional | date |  | Until YYYY-MM-DD. A season needs one; the default has none. |
| `accommodation_start` | Optional | time |  | HH:MM. Blank = inherit. |
| `first_site_start` | Optional | time |  | HH:MM. Blank = inherit. |
| `break_minutes` | Optional | int |  | Break in minutes. Blank = inherit. |
| `last_site_end` | Optional | time |  | HH:MM. Blank = inherit. |
| `accommodation_end` | Optional | time |  | HH:MM. Blank = inherit. |
| `standard_hours_change_minutes` | Optional | int |  | Change in minutes (e.g. -120). |
| `notes` | Optional | text |  | Free text notes. |
| `level` | Optional | text | COMPANY_DEFAULT, COMPANY_SEASON, WORKSITES, DRIVERS, EMPLOYEE | The rule's level. Blank: taken from `scope_type`. |
| `worksites` | Optional | text |  | WORKSITES: job numbers, comma-separated (e.g. `12A14301, 12C14302`); each must exist or be on the Worksites sheet. |
| `employee` | Optional | text |  | EMPLOYEE: the employee's Tally ID. |

### 15. Worksite_Supervisors
Decides which worksites each Supervisor sees, and through them which worksites their Superintendents and Engineers see. The employee must have role SUPERVISOR. Committed after Worksites and Employees. Rows are never removed by import: end an assignment in the app. Key: `job_number` + `supervisor_tally_id`.

| Column | Need | Type | Allowed values | Meaning |
|---|---|---|---|---|
| `job_number` | Required | text |  | Worksite job number (in the database or on the Worksites sheet). |
| `supervisor_tally_id` | Required | text |  | Tally ID of an employee with role SUPERVISOR. |
| `notes` | Optional | text |  | Free text notes. |
