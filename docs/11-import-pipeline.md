# 11 - Bulk Import Pipeline

The client's original files are not normalized. We give them the **template workbook** (`import-templates/FieldWorkerTracker_Import_Template_v1.0.xlsx`). The importer reads the template; an optional converter (section 8) can read the client's legacy files.

## 1. Principles
- One entity per sheet, flat rows, no merged cells, ISO dates, IDs as text.
- **Idempotent**: re-uploading the same file creates nothing new. Rows match on their natural key and are created, updated, or reported unchanged.
- **Preview before commit**: nothing is written until the Admin confirms.
- **All-or-nothing commit** per batch (one database transaction).
- The importer **never deletes** records that are absent from the file. Deactivation is a UI action.
- Rows with anything in column A (`#`) are ignored (examples and comments).

## 2. Flow and the import experience
```mermaid
flowchart LR
  U[Upload xlsx] --> P[Parse sheets by header row 4]
  P --> N[Normalize: trim, aliases, grade suffix, types]
  N --> V[Validate + compare with existing records]
  V --> R[(import_rows)]
  R --> PV[Preview: new / updated / unchanged / clashes]
  PV -->|Admin confirms| C[Commit in one transaction]
  C --> S[Summary + downloadable result]
```
1. Upload (`POST /imports`): Admin only, like every `/imports` route (template, list, preview, commit, rollback, error export; DEC-61, 23 Nov 2026; other roles get 403). File hashed, batch created, template version detected.
2. Parse and normalize. Grade codes (DEC-58): `G5-C`, `G5C`, `G5C-2026` and `G5C-R2` all become `G5C`; anything that cannot be parsed for certain (for example `G5C26`) is an `INVALID_GRADE_CODE` error, never guessed. *(Superseded by DEC-61: Engineers used to import with the salary sheets, money settings and `default_password` skipped (`SHEET_ADMIN_ONLY`, `SETTING_ADMIN_ONLY`); since the import is Admin only, those paths and that template variant are removed.)*
3. **Compare with the database by primary key** and classify every row:
   - **NEW**: key not in the database -> will be created.
   - **UPDATED**: key exists and values differ -> the preview shows **old value -> new value per field**.
   - **UNCHANGED**: key exists and nothing differs.
   - **REACTIVATED**: key matches a deactivated record.
   - **CLASH / ERROR**: duplicate key in the file with different data, reference not found, invalid value, forbidden change (shown with a stable code).
4. **Preview** shows counts per sheet and a filterable row table; Admin can download it. **Nothing is written until Admin confirms.**
5. Commit applies everything in one transaction; the result lists what was created and updated. Each change is audited with the batch ID.
6. **Columns are found by their header name** on row 4, not by position (v1.36.0): columns may be moved, and a file may carry extra columns of its own. Names match ignoring case, surrounding spaces, spaces/dashes versus underscores and a trailing `*`. A missing **required** column is an error on every row (`HEADER_MISSING`); a missing **optional** column reads as blank, so it keeps existing values (an older template without a newer optional column still imports); a column given twice is an error (`HEADER_DUPLICATE`); an unknown header is ignored with a warning on the sheet's first row (`UNKNOWN_COLUMN`). Column A stays the `#` / `EXAMPLE` marker column.
7. **Cell rules (stated on the template README and the preview screen)**: a **blank cell keeps the existing value**; a cell containing **`_`** (single underscore) **clears** the value (only allowed for optional fields).
8. **Nothing is ever deleted** by an import; records absent from the file are untouched. Records already used (history) are **deactivated on screen**, never deleted; unused records may be deleted by Admin.
9. Records imported can be inspected and edited in their own sections (employees, worksites, ...); key fields (worker ID, job number) can be corrected on screen by Admin (history links to internal IDs); an import cannot rename a key (a changed key is a new record).

## 3. Sheet registry and commit order
One registry in code (`modules/imports/registry.py`) defines sheets, columns, types, enums, keys and validators. **The template workbook, validators and docs are generated from it** (see `.agents/skills/import-column`).

**Every column of every sheet** (need, type, allowed values, meaning) is listed in `import-templates/README.md` § Sheet reference, generated from the registry.

**Primary keys**
| Sheet | Primary key |
|---|---|
| Groups / Zones | group_code / zone_code |
| Accommodations | accommodation_code |
| Employees | tally_id |
| Employee_Reporting | employee_tally_id + manager_tally_id + relationship |
| Employee_Salary | tally_id + effective_from |
| Worksites | job_number |
| Job_Items | job_number + sub_item_code |
| Worksite_Supervisors | job_number + supervisor_tally_id |
| Leave | tally_id + from_date. Read since v1.22.0: `status` APPROVED (default) or PENDING; validated like the Admin leave import (worker in the database or the file, leave type, dates) plus to >= from and no overlap with open leave or another row. Approved leave takes the worker off the materialised roster and raises the usual cover-needed alert (future leave); pending leave waits in the approvals inbox. Re-importing the same leave is UNCHANGED |
| Public_Holidays | holiday_date + country (optional `is_tentative` Y/N at the end of the sheet, Batch 10 C: moon sighting; blank keeps the value) |
| Salary_Revisions / Salary_Revision_Lines | revision_code / revision_code + grade_code (Salary_Revision_Lines has optional `telephone_allowance` and `housing_transport_allowance` after `notes`, blank = 0; DEC-59) |
| Company_Settings | setting_key + country + effective_from |
| Time_Rules | rule_name + level scope + employee + start_date. Levels (DEC-71, v1.45.0): `level` (COMPANY_DEFAULT, COMPANY_SEASON, WORKSITES, DRIVERS, EMPLOYEE) with `worksites` (job numbers, comma-separated) and `employee` (Tally ID), the last three columns; older files use `scope_type`/`scope_id`. The company default (no end date) must set all five planned times (`DEFAULT_RULE_INCOMPLETE`); a season needs an end date (`SEASON_NEEDS_END_DATE`); TEAM (`TEAM_RULES_REMOVED`) and outdoor/indoor-only (`APPLIES_TO_REMOVED`) are ERRORs; unknown sites or employees are `REFERENCE_NOT_FOUND`. Worksites rules get their sites after step 7, and every new rule re-sends the affected day plans |

**Commit order**: 1 Groups, 2 Zones, 3 Accommodations, 4 Employees (also creates document expiry dates), 5 Employee_Reporting, 6 Employee_Salary, 7 Worksites, 8 Job_Items, 9 Leave, 10 Public_Holidays, 11 Salary_Revisions, 12 Salary_Revision_Lines, 13 Company_Settings, 14 Time_Rules, 15 Worksite_Supervisors (after Worksites and Employees). Employees are linked afterwards through Employee_Reporting, so row order never matters. Optional `boundary_polygon` columns (GeoJSON Polygon or WKT `POLYGON((lng lat, ...))`) are supported on both `Worksites` and `Accommodations` — blank cells leave existing boundaries untouched, while sites/camps without polygons appear in the boundary setup queue. Since v1.42.0 the preview checks each polygon against the country's box: coordinates that only fit with latitude and longitude swapped are an ERROR (`SWAPPED_AXES`; the row is not committed), and points outside the country are a WARNING (`OUTSIDE_COUNTRY`). The boundary file import on the Boundaries page applies the same check. Selective sheet imports are supported via `?sheets=SheetA,SheetB` (or by uploading a single-sheet workbook with a matching sheet name). Salary rows with no `effective_from` take effect from the first day of the next payroll month.

**Worksite_Supervisors (DEC-57).** One row per worksite and supervisor (`job_number`, `supervisor_tally_id`, `notes`). The worksite and the employee must exist in the database or in the same file (`REFERENCE_NOT_FOUND`), the employee must have role `SUPERVISOR` (`NOT_A_SUPERVISOR`) and be active (`EMPLOYEE_INACTIVE`). An active pair is `UNCHANGED`, an ended pair is `REACTIVATED`; nothing is ever removed by import. After commit, assignments whose supervisor is no longer an active SUPERVISOR are ended automatically (audited `REMOVE_WORKSITE_SUPERVISOR`, `automatic: true`). These rows decide which worksites Supervisors, and through them Superintendents and Engineers, can see. A supervisor whose country differs from the worksite's (from this file's Employees and Worksites rows, else the database) gets a `COUNTRY_MISMATCH` **warning**, never an error (DEC-73). Every `country` column accepts the codes in the central list (doc 16 §5).

## 4. Normalization rules
- Trim whitespace, collapse internal spaces, normalize non-breaking spaces. IDs stay text.
- **Staff Grade Description** (DEC-60): match to the managed staff type list ignoring case and spaces, else the `SGD_Aliases` table (`Gardner Helper` -> `Gardener Helper`, `Irrigation Technitian` -> `Irrigation Technician`, `Forman With DL` -> `Foreman With DL`, `Superintent` -> `Superintendent`...), on every sheet. Alias use -> `SGD_ALIAS_APPLIED` (info). Unknown value -> `SGD_UNKNOWN` (**error**, with "Did you mean …?"): an Admin adds staff types in Settings → Managed Lists, never by import. A deactivated value -> `LOOKUP_VALUE_INACTIVE` (warning; kept).
- **Grade codes** (DEC-60, amended 23 Nov 2026): a grade on Employees (`grade_code`) or Job_Items (`planned_grade_code`) must have a line in an ACTIVE salary revision, in the database or in the same file's Salary_Revision_Lines (for a revision whose status in the file or database is ACTIVE/APPROVED); otherwise `UNKNOWN_GRADE_CODE` (**error**, with a hint). Nothing is added to a list by import; after commit the grade list follows the active revisions.
- **Group codes** (DEC-60 amendment): a *new* group's `group_code` must be 3 digits, as groups added on screen (`INVALID_GROUP_CODE`, error). Existing groups keep their codes and still update.
- **Booleans** `Y/N`. **Dates** `YYYY-MM-DD` (Excel date cells accepted). **Times** `HH:MM`. Decimals accept `.` only.
- **Frequency** is structured in the template. For the legacy converter, free text is parsed:

| Pattern (case/space-insensitive) | Result |
|---|---|
| `daily` + 6 per week | WEEK, 6, 1 |
| `weekly`, `one time / week` | WEEK, 1, 1 |
| `one time / 2 week` | WEEK, 1, 2 |
| `two/three time / week` | WEEK, 2/3, 1 |
| `monthly` | MONTH, 1, 1 |
| `two time / month` | MONTH, 2, 1 |
| `quarterly`, `quaterly` | QUARTER, 1, 1 |
| `N time / year` (`three`, `six`, `four`) | YEAR, N, 1 |

- **Job number**: exactly `[0-9]{2}[A-Z][0-9]{5}`. Anything else -> `BAD_JOB_NUMBER` error with the original text (combined numbers like `82A11204 & 82B11204`, suffixes like `12A14301 - 4`). (BR-JB-01)
- **Items with 0 activities and 0 hours** in legacy files are placeholders and are skipped by the converter.

## 5. Validation codes
Stable codes shown in the preview and error report.

| Code | Level | Meaning |
|---|---|---|
| HEADER_MISSING | error | a required column is not in the header row (row 4); on every row of the sheet |
| HEADER_DUPLICATE | error | the same column appears twice in the header row; on every row of the sheet |
| UNKNOWN_COLUMN | warning | a header that is not a column of the sheet; ignored; reported on the sheet's first row |
| HOLIDAY_PAYROLL_LOCKED | error | Public_Holidays: a new holiday on a date that has attendance inside an approved payroll (a holiday decides OT2) |
| TEMPLATE_VERSION_MISMATCH | error | reserved; not raised in v1 (columns are matched by name) |
| REQUIRED_MISSING | error | required value empty |
| INVALID_TYPE / INVALID_DATE / INVALID_ENUM / NEGATIVE_VALUE | error | wrong type, date, enum value or sign |
| END_BEFORE_START | error | end date before start date |
| DUPLICATE_KEY_IN_FILE | error | same natural key twice with different data |
| REFERENCE_NOT_FOUND | error | group, zone, accommodation, worksite, employee, revision not found |
| SELF_REFERENCE / HIERARCHY_CYCLE | error | reporting loop |
| BAD_JOB_NUMBER | error | job number not a single valid number |
| MULTIPLE_SUPERVISORS | error | an employee has more than one SUPERVISOR link |
| BUDGET_INCOMPLETE | info | job items without a planned grade: the calculated contract budget is incomplete |
| BAD_FREQUENCY | error | unit/count/interval/pattern inconsistent (pattern length != count) |
| ENGINEER_MISSING | warning | worker has no engineer |
| HIERARCHY_ROLE_MISMATCH | warning | referenced supervisor/superintendent/engineer has a different role |
| SGD_ALIAS_APPLIED | info | alias normalized |
| SGD_UNKNOWN | error | staff type not in the managed list (DEC-60); an Admin adds it in Settings first |
| UNKNOWN_GRADE_CODE | error | grade code has no line in an active salary revision (database or same file) (DEC-60) |
| INVALID_GROUP_CODE | error | a new group's code is not 3 digits (DEC-60 amendment) |
| LOOKUP_VALUE_INACTIVE | warning | staff type was deactivated; kept on the record |
| ACTIVITIES_MISMATCH / ANNUAL_HOURS_MISMATCH | info | declared figures differ from the calculated ones (the calculated value is used) |
| GRADE_CODE_NOT_IN_REVISION | warning | employee grade code has no salary line in the active revision |
| RECONCILIATION_MISMATCH | warning | derived salary values differ from `client_*` by more than 0.01 |
| PLACEHOLDER_ID | warning | tally id marked as placeholder in notes |
| UNCHANGED / UPDATED / CREATED | info | action the commit will take |
| NEW / UPDATED / UNCHANGED / REACTIVATED | info | classification shown in the preview (old -> new values for UPDATED) |
| KEY_CLASH | error | same key twice in the file with different data |
| CLEAR_ON_REQUIRED | error | `_` used on a required field |
| SALARY_MISSING | warning | an employee with no salary structure (payroll will flag it) |
| STANDARD_HOURS_MISSING | info | salary row without standard hours (default 8 used) |
| INVALID_SETTING_VALUE | error | Company_Settings: `paid_leave_types` with an unknown leave type (DEC-78), or `day_close_delay_minutes` not whole minutes from 0 to 720 |
| DRIVER_NOT_FOR_ROLE | error | Employees: `is_driver` Y for an ENGINEER. Drivers are Workers, Supervisors and Superintendents (DEC-94). On an existing employee, checked only when the role or the flag changes |
| DESIGNATION_NOT_FOR_ROLE | error | Employees: the `staff_grade_description`'s roles (Settings › Managed Lists) don't include the row's role (DEC-94). On an existing employee, checked only when the role or the designation changes |
| ACCOMMODATION_CHOICE_REQUIRED | error | Employees: a new WORKER has a blank `accommodation_code`. Give a code, or `SELF` (or `_`) for self accommodation; other roles may leave it blank (owner, 2 Jan 2027). On an existing employee a blank keeps their accommodation, `SELF` moves them out of it and a code moves them; either is an UPDATED row (before, a camp change alone was left out) |
| JOIN_DATE_REQUIRED | error | Employees: a new employee (Tally ID not in the database) has no `join_date`, or an existing one's is cleared. A blank cell keeps an existing employee's date (owner, 22 Dec 2026: required, never guessed) |
| COUNTRY_MOVE_NOT_IMPORTED | warning | Employees: an existing worker's `country` differs from the database and the worker has something on record in it (attendance days, phone events, approved payroll, a move); the message says what. The rest of the row is imported, the country is kept. A move is made on the worker's Profile, from the 1st of a month with the salary in the new currency (DEC-86) |
| COUNTRY_CORRECTED | warning | Employees: an existing worker's `country` differs and nothing depends on it yet, so the commit **corrects** it (DEC-87): every day reads the new country. "Salary now read in <currency>, check it." |

## 6. Commit behaviour
- Upsert by natural key inside one transaction. Fields that are blank in the file **do not overwrite** existing values unless the column is marked "blank clears" in the registry (none in v1).
- Each created/updated record writes an audit entry with the batch id.
- Sync fan-out: committing changes that affect workers (profile, jobs, boundaries) writes `sync_changes` in the same transaction.
- Every imported employee without an account (all roles, workers included) gets one, **on the company default password** (DEC-74): they sign in with their Tally ID and the default and must change it at first login; it expires after `default_password_max_days`. If no default is set yet they can't sign in until the Admin sets one (the Imports page says so). The commit response gives `accounts_on_default_password` and `default_password_set`. No slips and no invite emails (DEC-62).
- **Country corrections** (DEC-87): each `COUNTRY_CORRECTED` row is checked again and corrected with the Profile's checks and audit entry (`CORRECT_EMPLOYEE_COUNTRY`, with the batch id). The commit response's `country_corrections` lists each one: `{tally_id, name, old_country, new_country, currency, applied, message, drafts_to_rerun}`, with "Salary now read in <currency>, check it" in `message`. A worker who got attendance between the preview and the commit is not corrected (`applied` false, the message says why). The list is kept in the batch summary; a rollback doesn't undo a correction.
- A Company_Settings row for the retired `default_password` / `mobile_default_password` is **skipped** with a `SETTING_RETIRED` warning (old workbooks still carry it); its value is never stored.
- Occurrence generation for new/changed Job Items is queued after commit.
- **Rollback**: allowed only while nothing created by the batch is referenced by later records (scheduled work, events, payroll). Otherwise the UI offers deactivation instead.

## 7. Reconciliation outputs
After commit, show a reconciliation page for the Admin: counts by entity vs rows in the file, jobs per group/zone, employees per supervisor, SGD coverage (job items needing an SGD vs employees holding it), annual hours totals, and salary revision derived-vs-client totals.

## 8. Legacy converter (optional tool, `tools/legacy_converter/`)
Reads the client's four original workbooks and writes a filled template for the Admin to review. We run it ourselves, assign IDs to engineers (who have none), turn merged cells into explicit `Employee_Reporting` links (several superintendents/engineers allowed) and send the normalised workbook back for the client to verify. Parsing rules learned from the real files:
- **Staff hierarchy**: the Supervisor column is a **merged block** over each supervisor's team and the superintendent column is merged across a whole sheet - resolve merged cells before reading. Supervisor/superintendent cells hold `Name (GradeCode) TallyID [D/L]` strings: extract the last 4-digit number as the Tally ID. Names end with `- IP`/`- TS` (just labels, dropped) and optionally `D/L` (= driver): split into `name` and `is_driver`. The Engineers column holds names (`Rohan`, `Imran`, `Rohan/ Imran`) with no IDs: **we assign each engineer an ID**; `A/B` yields two ENGINEER links. Every relationship becomes a row in `Employee_Reporting` (employee, manager ID, relationship); a person under two superintendents gets two SUPERINTENDENT rows. The same Tally ID appears on several sheets; consolidate on Tally ID and report differences.
- **Site grouping**: clean table; group/zone codes are numeric. It has **no labour budget**: by default the contract budget is calculated from the job items; a manual whole-contract figure can be given in `labour_budget_amount`.
- **Job model**: only the current-year sheet (`2026`) is imported (to be confirmed). The job number appears only on the first row of each block; items follow (A, B, C...). Skip placeholder items (0 activities). The Tally numbers in the trailing columns are **ignored**: staff are assigned inside the system. The 'Permanent'/'Remote' column becomes `deployment_type`. The planned staff grade becomes `planned_grade_code` (used for the budget estimate). Frequencies are normalised to structured form; the calculated activities per year is used and any difference from the file is shown as info.
- **Salary review**: use the sheet that has Grade Codes (`Revised 2rd July 26`). Group header rows (`G7`, `G6`...) carry the group title and duty hours; the column the file labels `OH` is the **total provision**; FOT is a fixed amount paid as given (no logic). Provision columns J to Q become the per-grade provision columns.
Findings summary: `reference/client-data-findings.md`.
