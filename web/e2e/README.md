# End-to-end tests (Playwright)

Plan item 0.4 (owner, 22 Dec 2026). The web app driven in a real browser (Chromium) against a whole stack filled with the **demo data** (MOCK people, runbook 07). CI runs them on every pull request and every merge to main (`.github/workflows/e2e.yml`, check *Web end-to-end (Playwright)*).

## What they cover
| File | What |
|---|---|
| `auth.setup.ts` | Signs in through the login page as each web role and saves the session: Admin `ADMIN001`, engineer `2901`, superintendent `2801`, supervisor `2701` |
| `roles.spec.ts` | Each role's main screen, with the menu items that role must and must not see (`components/layout/nav.ts`) |
| `employees.spec.ts` | The Admin adds a worker (Add Employee) and finds them by Tally ID |
| `attendance.spec.ts` | The engineer opens *Needs Review*, picks a day in their own crew chain that is over (scheduled end plus grace), and approves it with a comment, then sees the decision with the approver's name, designation and comment; a day still running shows *Can be decided from …* with Approve and Reject disabled (release 1) |
| `payroll.spec.ts` | The Admin generates last month's draft (a background job), then approves it (type APPROVE) |
| `countries.spec.ts` | Admin: Settings › Countries adds a country (copying the UAE's settings), the holiday picker offers it at once, a currency symbol labels salary amounts, and deactivating it (release 2) |
| `session-refresh.spec.ts` | FE-4: with the access token refused, the page renews it through the refresh cookie and keeps working; with no refresh cookie, sign-in returns to the page (`?next=`); a renewal cut off by leaving the page keeps the session (the refresh is `keepalive`). Signs in on its own, so the shared saved sessions stay valid. Shots 75, 76. |
| `testing-locations.spec.ts` | Admin: turning on `allow_outside_locations_for_testing` shows the *Testing mode* banner on a worksite's boundary editor; it is set back off (release 2) |
| `explanation.spec.ts` | Supervisor: a day in review beyond a permitted limit asks for an explanation; posting one clears it (release 2). `attendance.spec.ts` also posts one as the engineer when a day needs it |
| `role-designation.spec.ts` | Managed Lists shows each designation's roles; new employee: the role limits the designations, an Engineer can't be a designated driver (release 2) |
| `accommodation-optional.spec.ts` | New employee: Assigned Accommodation is required (with *Self accommodation*) for a Worker and *(optional)* for an Engineer (release 2) |
| `grade-by-designation.spec.ts` | Admin maps Team Leader to G3 in Managed Lists; the new-employee Grade Code dropdown then offers only G2–G4 grades, with its line; the mapping is cleared (release 2) |
| `accommodation-status.spec.ts` | One with residents has Deactivate off. Admin creates an empty accommodation and deactivates it: it leaves Active, the page says how many are hidden, Deactivated lists it with its badge, All shows both, and Reactivate brings it back to Active (release 1) |
| `employees.spec.ts` (join date) | The new-employee form's Join Date is required; the test fills it before creating the employee |
| `employee-search.spec.ts` | The Employees search box is wide (over 60% of the page), finds a person from the list by Tally ID, shows a *Clear search* button that empties it and keeps focus, and Esc clears it (release 1) |
| `sticky-tables.spec.ts` | At 1000×700, Employees and Attendance scroll inside the window: the box ends on screen (its sideways scrollbar visible), the header row stays at the top, the first column (Employees: after the checkbox) stays at the left (release 1) |
| `settings.spec.ts` | The Admin's Settings side menu lists every section in view at 1280 px with no sideways scrolling; Passwords opens from it (`?tab=password`); at 768 px the menu still fits (release 1) |
| `report-dates.spec.ts` | Daily Attendance with a future From date: *Export Excel* gets a 422 and the page says "There is no attendance yet", never "unexpected error"; From after To disables Run and the exports (release 1) |
| `pending-visits.spec.ts` | The Admin turns on *N+ Days Escalated Only*: every row left is OPEN, escalated and at least N days old (release 1) |
| `reports.spec.ts` | Every report in the catalog, downloaded in every format it offers; each file must be the format asked for |

**Every test fails on:**
- a console error;
- an uncaught page error;
- an API answer of 500 or more.

These checks are in `fixtures.ts`. The only console message it ignores is the browser's own line for a 4xx fetch: the app shows those itself, and the tests check the screen.

**Screenshots:** each main screen is saved to `test-results/screens/` (numbered by area). CI keeps them, with the HTML report and the trace of any failure, as the **e2e-results** artifact (14 days).

## The rule from now on (owner, 22 Dec 2026)
**Every change to a screen adds or updates a Playwright test here**, and the PR shows **before and after screenshots**:
- **before:** from `main`;
- **after:** from the branch, the same test's `test-results/screens/` files.

## Known bugs
A test that meets a known bug, to be fixed in a named release, may allow exactly those failed requests: `knownBugs.allow.push(/^API 500: POST \/api\/v1\/.../)` in the test, from `fixtures.ts`. It then ends with `test.fail(true, "<the bug, the release>")` once everything else is checked. Remove both with the fix.

None are allowed now. The reports test used this until release 1.0 fixed two export bugs found by it:
- the 500s from the docker image's storage folder;
- the download link without `/api/v1`.

## The database
The tests change it: they approve a day, add an employee and approve last month's payroll. Approving the month locks it, so the suite needs a **freshly prepared** database. A second run on the same one fails at the payroll test, with a message saying so.

The preparation, in order (CI does exactly this, in `.github/actions/demo-stack`, which *Refresh Render demo* also uses to fill the Render demo: runbook 09 §9):
1. `tools/reset_database.py`: the bootstrap state, with `ADMIN001`.
2. `tools/e2e/prepare_demo.py --base-url <web>`:
   - sets the company default password;
   - imports the demo workbook through the API (preview, then commit);
   - moves the four users above to the e2e password (`E2e-Pass-2026!`, or `FW_E2E_PASSWORD`).
3. `tools/seed_demo_activity.py --from <the first day of last month> --no-payroll`: the activity (about 4 minutes).

## Running them on your PC
Use a **separate local database**, never `fw_db` (your demo data). For example `fw_e2e` in the local docker database (`docker compose up -d db`, repo root):

```bash
# once: the database and its roles
docker exec field-worker-tracker-db-1 psql -U postgres -c "CREATE DATABASE fw_e2e"
sed 's/fw_db/fw_e2e/g' infra/init-db.sql | docker exec -i field-worker-tracker-db-1 psql -U postgres -d fw_e2e

# each time (Git Bash, repo root)
export APP_ENV=local \
  DATABASE_URL=postgresql+asyncpg://fw_app:fw_secret@localhost:5432/fw_e2e \
  DATABASE_MIGRATOR_URL=postgresql+asyncpg://fw_migrator:fw_migrator_secret@localhost:5432/fw_e2e
(cd backend && uv run alembic upgrade head && uv run python ../tools/reset_database.py)
(cd backend && uv run uvicorn fw.main:app --port 8010) &        # the API on fw_e2e
(cd backend && uv run python ../tools/e2e/prepare_demo.py --base-url http://localhost:8010 \
  && uv run python ../tools/seed_demo_activity.py --from 2026-11-01 --no-payroll)

cd web
VITE_GOOGLE_MAPS_API_KEY= VITE_GOOGLE_MAPS_MAP_ID= pnpm build   # no Maps key, as in CI
FW_API_PROXY=http://localhost:8010 pnpm exec vite preview --port 4173 &
pnpm exec playwright install chromium                            # once
E2E_BASE_URL=http://localhost:4173 pnpm e2e
```

- **`FW_API_PROXY`:** points the web's `/api` proxy (`vite.config.ts`, also used by `vite preview`) at that API.
- **Results:** `pnpm exec playwright show-report test-results/report` opens the report.
