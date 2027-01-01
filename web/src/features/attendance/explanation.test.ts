import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { explanationPending, explanationSummary } from "./explanation";

const late = { kind: "START", minutes: 25, limit: 15, text: "started 25 min late" };

describe("explanation (owner, 2 Jan 2027)", () => {
  it("is pending while a reason has no explanation", () => {
    assert.equal(explanationPending({ explanation_needed: [late], explanation_given: false }), true);
    assert.equal(explanationPending({ explanation_needed: [late], explanation_given: true }), false);
    assert.equal(explanationPending({ explanation_needed: [] }), false);
    assert.equal(explanationPending(null), false);
  });

  it("summarises the reasons with their limits", () => {
    assert.equal(explanationSummary({ explanation_needed: [late] }), "started 25 min late (limit 15 min)");
    assert.equal(explanationSummary({}), "");
  });
});
