import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { isProrated, joinersLeaversCount } from "./proration";

describe("isProrated", () => {
  it("is true for fewer days employed than the month has", () => {
    assert.equal(isProrated({ snapshot: { employment: { days_employed: 21, days_in_month: 30 } } }), true);
  });

  it("is false for a full month or a record from before DEC-90", () => {
    assert.equal(isProrated({ snapshot: { employment: { days_employed: 31, days_in_month: 31 } } }), false);
    assert.equal(isProrated({ snapshot: {} }), false);
    assert.equal(isProrated({ snapshot: null }), false);
    assert.equal(isProrated({}), false);
  });
});

describe("joinersLeaversCount", () => {
  it("adds joiners and leavers, missing counts as none", () => {
    assert.equal(joinersLeaversCount({ joined_in_month_count: 2, left_in_month_count: 1 }), 3);
    assert.equal(joinersLeaversCount({}), 0);
  });
});
