# The golden-month test

`backend/tests/test_golden_month.py`. One whole payroll month, driven through the real API and checked against hand-worked hours and money (plan item 0.3, owner, 22 Dec 2026). It runs in CI with the rest of the backend tests, in about 25 seconds.

## What it does
**The month:** August 2026 in Saudi Arabia (31 days; the weekly off is Friday). The people:
- one worksite and one camp;
- a supervisor and a driver;
- four workers:
  - **W1**, a joiner mid-month, with one day without phone events;
  - **W2**, a leaver;
  - **W3**, who works the public holiday, plus one overtime day left unapproved;
  - **W4**, whose short day is approved only after the first draft.

**The steps**, all through the HTTP API as the web and the phones use it:
1. **Setup as Admin:** group, zone, camp and boundary, the holiday, employees, salaries, reporting lines, the worksite with its job item, supervisor and boundary, a Worksites time rule, and the month's plan.
2. **Phones:** each worker signs in with the company default password, chooses their own, signs in again and accepts the location notice.
3. **Every planned day:** each phone uploads its day in the evening (camp exit, site entry, a ping, site exit, camp return).
4. **Day close** for every day: the scheduler's own job, `WorkerScheduler.run_day_close`, the code the worker process runs. Day close is a timed job, not an endpoint, and running "Run due jobs now" with a pinned clock would also run the yearly archive and the other daily jobs.
5. **Approvals:** W1's absence and W3's holiday are approved. W3's overtime and W4's short day are left in review.
6. **Leaver:** W2 is deactivated with a last working day.
7. **Payroll draft:** every record and the issues are checked.
8. **The change:** W4's short day is approved. Approving the draft is now refused (`PAYROLL_DRAFT_STALE`). The draft is re-run, the records are checked again, and it is approved.
9. **Payslip:** W4's payslip, as the phone reads it.
10. **Every report in every format it offers** (15 reports; xlsx, csv, pdf): each export completes, downloads and opens. The payroll CSV carries the hand-worked gross pay, and the Daily Attendance rows carry the engine's figures. The approved month-end reports are stored and download.

**The clock:** the application clock (`fw.core.clock`) is pinned to each moment (`tests/clock_helpers.pinned_clock`). The phones' upload checks, day close and payroll then see the dates they would see in production.

**The shared test database:** every assertion is about this test's own people, site and dates. Nothing else uses Saudi Arabia in August 2026. Afterwards the test restores `day_close_SA`'s row in `scheduled_job_runs`.

## The hand-worked table
The expected attendance days and payroll records are written out in the test module's docstring, with each calculation, and in `EXPECTED_DAYS`, `EXPECTED_FINAL` and `EXPECTED_FIRST_DRAFT_W4`. They come from the formulas in doc 05 §6 and doc 06 §3 (DEC-01, DEC-75, DEC-85, DEC-88, DEC-89, DEC-90), rounded half-up to the cent as the code does:
- the hourly rate is rounded first, then multiplied;
- gratuity and leave salary are rounded, then prorated.

**Never change an expected number to make the test pass.** Change it only when a confirmed rule changes, and update the docstring's working in the same PR.

## Known failure (release 1)
The test ends as **xfailed** while the **Daily Attendance report shows a variation different from the engine's**. The report computes it again, as actual worked minutes minus the time rule's planned site hours:
- **a driver**, measured camp to camp (DEC-76): the report shows +120 and the engine 0;
- **a worked public holiday**, with nothing required (DEC-89): the report shows 0 and the engine +480.

This is the client's "−9 h for an 8 h plan" feedback of 22 Dec. Release 1 decides the one definition and shows it everywhere. It then empties `REPORT_VARIATION_KNOWN_WRONG` and removes the `pytest.xfail` at the end of the test. Any **other** mismatch fails the test outright, and everything else is checked before the xfail.

## Running it
```bash
cd backend
uv run pytest tests/test_golden_month.py -q -rx
```
It needs the local database (`docker compose up -d db`, repo root). The tests switch to `fw_test` by themselves.
