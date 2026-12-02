# 02 - Roles and Permissions

Roles are **fixed**: ADMIN, ENGINEER, SUPERINTENDENT, SUPERVISOR, WORKER. There is no configurable permission engine.

## Accounts
- **Single Standalone System Admin (`ADMIN001`):** There is **at most one `ADMIN` account** in the entire system (enforced by PostgreSQL partial unique index `uq_users_single_admin` and API/import guardrails, ADR-023). The System Admin lives exclusively in `users` (`employee_id IS NULL`) and has **no row in `employees`**, guaranteeing Admin never appears in scheduling, attendance, leave, salaries, payroll runs, reports, hierarchy, or mobile tracking.
- **Operational Users (`ENGINEER`, `SUPERINTENDENT`, `SUPERVISOR`, `WORKER`):** Every operational person has a 1:1 login (`username = tally_id`, `employee_id NOT NULL`). Every account gets its **own random temporary password** (DEC-72, owner 2 Dec 2026; there is no company default password): shown once to the Admin who adds the employee or resets the password, or downloaded once as printable slips after an import or for a crew. It is never stored in plain text, logged or audited. It must be changed at first login; an account that has not changed it within `default_password_max_days` (7) is locked until Admin issues a new one. Phones no longer create accounts at first sign-in. Until it is changed, the server refuses every web request except reading the signed-in user, changing the password and signing out (`403 PASSWORD_CHANGE_REQUIRED`, audit 2026-12-01 C1). Workers use the phone app only: the web API refuses their tokens and their web sign-in (`403 WEB_ACCESS_NOT_ALLOWED`, H1).
- Users can change their own password at any time. **Only Admin can reset** a password (workers included): Reset password issues a new temporary password, shown once, and signs the account out everywhere. Workers who forget ask their supervisor, who asks Admin. The Admin account itself is reset on the server (`tools/admin_account.py reset`, runbook 11).
- Workers are **bound to the first device** they log in from (device model, OS, app version stored); other devices are refused and logged; Admin resets the binding when a worker changes phone.
- Accounts are created from the employee import; no emails are required.

## Reporting scope and fixed crew structure
Visibility is governed by the fixed crew hierarchy (DEC-10, ADR-011, ADR-024). Active reporting lines are stored in `employee_reporting_lines` (`WHERE is_active = true`):
- **Worker Level**: Every `WORKER` has **exactly one supervisor** link, and the manager must have role `SUPERVISOR`. Direct worker links to superintendents or engineers are prohibited.
- **Supervisor Level**: `SUPERINTENDENT` and `ENGINEER` links attach **strictly to supervisors** (zero or many superintendents, zero or many engineers per supervisor).
- **Transitive Leadership Inheritance**: Workers inherit their supervisor's superintendents and engineers transitively for reporting scope (`scope(U)`), approval routing (leave, reassignments, attendance review), reports, and live monitoring.
- **Soft Deactivation**: Reporting lines are deactivated (`is_active = false`, `deactivated_at`, `deactivated_by`) with audit logging, never hard-deleted (Golden Rule 5).

For user U (an employee), `scope(U)` is the set of employees E where:
- `E.id = U.id` (self), or
- a direct or indirect (transitive) active reporting link exists where `U` manages `E` across any relationship (ADR-011, ADR-024).

ADMIN sees everything. WORKER sees self only. Superintendents edit the plan and approve in scope, but don't edit jobs or master data (see the matrix).

Derived visibility (DEC-57, ADR-027; one implementation: `fw.modules.scheduling.AccessScope`):
- **Worksites / Job Items**: Admin all. Supervisor: the worksites assigned to them in `worksite_supervisors`. Superintendent/Engineer: the worksites assigned to any supervisor in `scope(U)`. Worksites with no supervisor are visible to Admin only (dashboard warning and "Unassigned" filter). Out-of-scope worksite detail returns 404.
- **Employees**: `scope(U)` plus workers on my worksites (active standing assignment today, or scheduled there within ± `scope_site_worker_window_days`, default 31), read-only.
- **Leave and reassignment requests**: Supervisor: own crew. Superintendent/Engineer: `scope(U)` plus workers on their worksites (read-only).
- **Attendance, comments, events, live map, pending visits, dashboard, dated reports**: the *site-day rule*. An employee-day is visible when that employee had ACTIVE or COMPLETED scheduled work on one of my worksites on that date. Superintendent/Engineer also see `scope(U)` on every day. A Supervisor's own crew on another supervisor's site belongs to that site's supervisor.
- **Read-only**: workers seen only through a worksite carry `read_only: true`. The viewer may view and comment; edits and approvals follow `scope(U)` (DEC-10) and are refused with `READ_ONLY_SCOPE` / `OUT_OF_SCOPE`.
- **Reassignment destinations** (`GET /job-items/destinations`): every active job item (names and codes only), because supervisors move their own crew onto other supervisors' sites.
- **Payroll and costs**: Admin only (DEC-47).
Every list and detail endpoint must apply the scope filter in the service/repository layer, not only in the UI.

## Permission matrix
C = create, R = read, U = update, D = delete (unused records only), A = approve/decide, X = not allowed. "scope" means limited to reporting scope.

| Resource | Admin | Engineer | Superintendent | Supervisor | Worker (mobile) |
|---|---|---|---|---|---|
| Employees | CRUD | R scope; U weekly-off, accommodation, break (bulk) in scope | R scope | R scope | R self |
| Employee grade code | U | X | X | X | X |
| Accounts, devices | CRUD, revoke | X | X | X | X |
| Groups, Zones, Accommodations | CRUD | R; CU accommodations (no deactivation) | R | R | X |
| Worksites + boundaries | CRUD | R scope; draws and edits boundaries, assigns supervisors in scope (no create, no boundary file import; DEC-61) | R scope | R scope | R own sites |
| Job Items | CRUD | CRU scope (no deactivation; DEC-61) | R | R | R own |
| Occurrences, weekly patterns | CRUD | CRU scope | R | R | X |
| Scheduled work, Base and Operational Planner | CRUD | CRUD scope | CRUD scope | R scope (view only) | R self |
| Temporary reassignment | CRUD (auto-approved) | CRUD scope, **approve** | CRUD scope, **approve** | C (request) scope | R self |
| Leave | CRUD, approve | CRUD scope, **approve** | CRUD scope, **approve** | C (records the request) scope | R self |
| Events (raw) | R | R scope | R scope | R scope | C own |
| Attendance | R, recalc | R scope, A | R scope | R scope | R self (summary) |
| Attendance comments | CRU | CRU | R | C own comments | X |
| Attendance review / approval (rows with variation, flags or OT) | A | A (scope) | A (scope) | X | X |
| Time rules (planned times, break, seasons) | CRUD all | CRUD for their scope (team, individual) | R | R | R own |
| Approvals inbox | all | leave, reassignments, attendance rows (scope) | leave, reassignments, attendance rows (scope) | X | X |
| Passwords | issue a temporary password to any user (reset, new employee, first-password hand-outs) | own | own | own | own |
| Salary revisions | CRUD | R list only (codes, names, dates) | X | X | X |
| Company settings (incl. budget-only roles), public holidays, consent notices | CRUD | R (DEC-67) | R | R | X |
| Payroll run (draft, re-run, approve), salaries, budget vs actual | CRUD, approve | X (DEC-47) | X | X | R self (approved) |
| Reports | All | Scope, operational only (salary and cost reports are Admin only, DEC-47) | Scope, operational only | Scope, operational only | X |
| Live map and dashboard | R all | R scope | R scope | R scope | X |
| Pending visits | R, close | R scope, manage (reschedule, close) | R scope | R scope; explain (comment) | X |
| Contract labour budget override | CRU | R | X | X | X |
| Import / export | CRUD | export only, without salary and budget columns (import is Admin only, DEC-61) | X | X | X |
| Audit log | R | X | X | X | X |

Notes:
- Supervisors cannot see salary/cost reports or payroll data.
- Only Admin changes company settings, public holidays and consent notices; everyone else reads them (DEC-67, 30 Nov 2026). Engineers still edit time rules in their scope.
- Only Admin creates worksites and employees, runs imports, adds groups and zones, and deactivates or reactivates anything (DEC-61, 23 Nov 2026). A worksite is visible to an Engineer once one of their supervisors is assigned to it (DEC-57).
- Superintendents edit the plan (Base and Operational Planner), approve and reject leave, reassignments and attendance rows in scope; they don't edit jobs or master data (owner confirmation 18-19 Nov 2026).
- Salary, payroll, budget and cost data and reports are Admin only (DEC-47). Engineers see the job item man-hours preview, without amounts.
- A Supervisor is view only, plus requests: leave, temporary reassignment, pending-visit explanations and attendance comments (owner confirmation 18-19 Nov 2026).
- Only Admin may hard-delete, and only records with no references (otherwise deactivate).

Checked against the role checks in code (`require_role`; Appendix A of `08-api-spec.md`) on 25 Nov 2026. Where an endpoint allows any signed-in user, the service applies scope (DEC-57) and the Admin-only rules (DEC-47, DEC-61).

## Implementation notes
- A single `require_role(...)` dependency plus a `scope_filter(user)` helper used by every repository query.
- Permission checks have unit tests in the `rules/` or `modules/identity` area using example users.
- Log denied access attempts to the audit log with reason `FORBIDDEN`.
