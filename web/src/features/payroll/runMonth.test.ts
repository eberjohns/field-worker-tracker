import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { monthRunState, type RunSummary } from "./runMonth";

const run = (p: Partial<RunSummary>): RunSummary => ({
  country: "AE",
  period_start: "2026-11-01",
  period_end: "2026-11-30",
  run_no: 1,
  status: "DRAFT",
  ...p,
});
const NOV = { year: 2026, month: 11 };

describe("monthRunState (DEC-79)", () => {
  it("is free when nothing (or only a cancelled run) covers the month", () => {
    assert.deepEqual(monthRunState([], "AE", NOV), { kind: "NONE" });
    assert.deepEqual(monthRunState([run({ status: "CANCELLED" })], "AE", NOV), { kind: "NONE" });
    assert.deepEqual(monthRunState([run({ country: "SA" })], "AE", NOV), { kind: "NONE" });
  });
  it("re-runs the month's latest draft", () => {
    assert.deepEqual(monthRunState([run({ run_no: 1, status: "CANCELLED" }), run({ run_no: 2 })], "AE", NOV), {
      kind: "DRAFT",
      runNo: 2,
    });
  });
  it("refuses an approved month", () => {
    assert.deepEqual(monthRunState([run({ status: "APPROVED", run_no: 3 })], "AE", NOV), { kind: "APPROVED", runNo: 3 });
  });
  it("flags an older run with another period that overlaps", () => {
    const odd = run({ period_start: "2026-10-31", period_end: "2026-11-29", run_no: 1 });
    assert.deepEqual(monthRunState([odd], "AE", NOV), {
      kind: "OVERLAP",
      runNo: 1,
      period: "2026-10-31 to 2026-11-29",
      status: "DRAFT",
    });
  });
});
