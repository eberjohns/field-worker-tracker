import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { dateRangeProblem, exportRequestBody, usesDateRange } from "./api";

describe("exportRequestBody", () => {
  it("sends the format and the filters in the body, as the export route expects", () => {
    assert.deepEqual(
      exportRequestBody({ date_from: "2026-12-09", date_to: "2026-12-09", year: 2026, include_cost: false }, "xlsx"),
      { format: "xlsx", params: { date_from: "2026-12-09", date_to: "2026-12-09", year: 2026, include_cost: false } },
    );
  });

  it("leaves out empty filters: no country means all countries", () => {
    assert.deepEqual(exportRequestBody({ country: "", worksite_id: undefined, month: 12 }, "csv"), {
      format: "csv",
      params: { month: 12 },
    });
  });
});

describe("dateRangeProblem", () => {
  it("accepts a range, and one day", () => {
    assert.equal(dateRangeProblem({ date_from: "2026-12-01", date_to: "2026-12-31" }), null);
    assert.equal(dateRangeProblem({ date_from: "2026-12-31", date_to: "2026-12-31" }), null);
  });
  it("refuses a missing or reversed date", () => {
    assert.equal(dateRangeProblem({ date_from: "", date_to: "2026-12-31" }), "Choose a From date and a To date.");
    assert.equal(dateRangeProblem({ date_from: "2026-12-31", date_to: "2026-12-01" }), "The From date is after the To date.");
  });
});

describe("usesDateRange", () => {
  it("is true for a date report, false for monthly and expiry reports", () => {
    assert.equal(usesDateRange({ key: "daily-attendance", filter_schema: { date_from: true, date_to: true } }), true);
    assert.equal(usesDateRange({ key: "payroll", filter_schema: { year: true, month: true } }), false);
    assert.equal(usesDateRange({ key: "document-expiry", filter_schema: { days_ahead: true } }), false);
  });
});
