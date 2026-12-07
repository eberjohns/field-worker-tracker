import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { parsePaidLeaveTypes, withLeavePaid } from "./leaveTypes.ts";

describe("paid leave types (DEC-78)", () => {
  it("reads the setting: known codes only, any case, in the fixed order", () => {
    assert.deepEqual(parsePaidLeaveTypes(["sick", "ANNUAL", "HOLIDAY"]), ["ANNUAL", "SICK"]);
    assert.deepEqual(parsePaidLeaveTypes([]), []);
    assert.equal(parsePaidLeaveTypes(undefined), null);
  });

  it("marks a type paid or unpaid without duplicates", () => {
    assert.deepEqual(withLeavePaid(["ANNUAL", "SICK"], "EMERGENCY", true), ["ANNUAL", "SICK", "EMERGENCY"]);
    assert.deepEqual(withLeavePaid(["ANNUAL", "SICK"], "SICK", false), ["ANNUAL"]);
    assert.deepEqual(withLeavePaid(["ANNUAL"], "ANNUAL", true), ["ANNUAL"]);
  });
});
