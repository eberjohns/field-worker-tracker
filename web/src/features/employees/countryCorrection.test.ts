import assert from "node:assert/strict";
import { test } from "node:test";

import {
  checkCountryCorrectionDraft,
  correctionUnavailableReason,
  countryCorrectionBody,
  draftLabel,
  emptyCountryCorrectionDraft,
  type CountryCorrectionCheck,
} from "./countryCorrection";

test("a correction needs another country and a reason", () => {
  const e = checkCountryCorrectionDraft(emptyCountryCorrectionDraft(), "AE", 0);
  assert.ok(e.country && e.reason);
  assert.equal(e.salaryConfirmed, undefined); // no salary rows: nothing to confirm
  const same = { country: "AE", reason: "x", salaryConfirmed: false };
  assert.ok(checkCountryCorrectionDraft(same, "AE", 0).country);
  assert.deepEqual(checkCountryCorrectionDraft({ ...same, country: "SA" }, "AE", 0), {});
});

test("with salary rows, the amounts in the new currency must be confirmed", () => {
  const draft = { country: "SA", reason: "Entered as UAE by mistake", salaryConfirmed: false };
  assert.ok(checkCountryCorrectionDraft(draft, "AE", 2).salaryConfirmed);
  assert.deepEqual(checkCountryCorrectionDraft({ ...draft, salaryConfirmed: true }, "AE", 2), {});
  assert.deepEqual(countryCorrectionBody({ ...draft, reason: "  typo  ", salaryConfirmed: true }), {
    country: "SA",
    reason: "typo",
    salary_confirmed: true,
  });
});

test("drafts to re-run say whether the worker leaves or joins them", () => {
  const d = { run_id: "r", country: "AE", period_start: "2026-11-01", period_end: "2026-11-30", run_no: 4 };
  assert.equal(draftLabel({ ...d, change: "LEAVES" }), "AE November 2026 (run 4): the worker leaves it");
  assert.equal(draftLabel({ ...d, country: "SA", run_no: 1, change: "JOINS" }), "SA November 2026 (run 1): the worker joins it");
});

test("the Profile says why a correction isn't possible", () => {
  const check: CountryCorrectionCheck = {
    allowed: false,
    current_country: "AE",
    blockers: [
      { code: "ATTENDANCE_DAYS", message: "12 attendance days (from 2026-10-01)" },
      { code: "PHONE_EVENTS", message: "230 phone events" },
    ],
    salary_rows: 1,
    drafts_to_rerun: [],
  };
  assert.equal(
    correctionUnavailableReason(check),
    "Can't be corrected: has 12 attendance days (from 2026-10-01) and 230 phone events. Use Move to another country.",
  );
  assert.equal(correctionUnavailableReason({ ...check, allowed: true, blockers: [] }), null);
  assert.equal(correctionUnavailableReason(null), null);
});
