import assert from "node:assert/strict";
import { test } from "node:test";

import { checkCountryMoveDraft, countryMoveBody, emptyCountryMoveDraft, moveDateOptions, todayInZone } from "./countryMove";

test("a move starts on the 1st: this month only when today is the 1st", () => {
  assert.deepEqual(
    moveDateOptions("2026-12-11", 3).map((o) => o.value),
    ["2027-01-01", "2027-02-01", "2027-03-01"],
  );
  const onThe1st = moveDateOptions("2027-01-01", 2);
  assert.deepEqual(
    onThe1st.map((o) => o.value),
    ["2027-01-01", "2027-02-01"],
  );
  assert.match(onThe1st[0].label, /1 January 2027 \(today\)/);
});

test("today is the worker's own date", () => {
  // 20:30 UTC on 31 Dec: already 1 Jan in Dubai (UTC+4), still 31 Dec in Riyadh (UTC+3).
  const at = new Date(Date.UTC(2026, 11, 31, 20, 30));
  assert.equal(todayInZone("Asia/Dubai", at), "2027-01-01"); // 00:30
  assert.equal(todayInZone("Asia/Riyadh", at), "2026-12-31"); // 23:30
});

test("country, month, reason and basic salary are needed; the country must change", () => {
  const e = checkCountryMoveDraft(emptyCountryMoveDraft(), "AE");
  assert.ok(e.country && e.effectiveFrom && e.reason && e.basicSalary);
  const same = { ...emptyCountryMoveDraft(), country: "AE", effectiveFrom: "2027-01-01", reason: "x", basicSalary: 2000 };
  assert.ok(checkCountryMoveDraft(same, "AE").country);
  assert.deepEqual(checkCountryMoveDraft({ ...same, country: "SA" }, "AE"), {});
  assert.ok(checkCountryMoveDraft({ ...same, country: "SA", standardHours: 30 }, "AE").standardHours);
  assert.ok(checkCountryMoveDraft({ ...same, country: "SA", bonus: -1 }, "AE").bonus);
});

test("the request body sends money as text and empty amounts as zero", () => {
  const body = countryMoveBody({
    ...emptyCountryMoveDraft(),
    country: "SA",
    effectiveFrom: "2027-01-01",
    reason: "  Riyadh team ",
    basicSalary: 2500,
    housingTransportAllowance: 300.5,
  });
  assert.deepEqual(body, {
    country: "SA",
    effective_from: "2027-01-01",
    reason: "Riyadh team",
    salary: {
      basic_salary: "2500.00",
      special_allowance: "0.00",
      fixed_ot_amount: "0.00",
      bonus: "0.00",
      telephone_allowance: "0.00",
      housing_transport_allowance: "300.50",
      standard_hours: "8",
    },
  });
});
