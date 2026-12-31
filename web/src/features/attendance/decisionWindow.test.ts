import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { decisionWait } from "./decisionWindow";

describe("decisionWait", () => {
  const opens = "2026-12-30T13:10:00+00:00"; // 17:10 in Dubai

  it("says when the day opens, in the employee's zone", () => {
    assert.equal(
      decisionWait(opens, "Asia/Dubai", new Date("2026-12-30T13:09:00Z")),
      "Can be decided from 17:10 Dubai time on 30 Dec 2026, after the scheduled end and grace.",
    );
    assert.match(decisionWait(opens, "Asia/Riyadh", new Date("2026-12-30T12:00:00Z")) ?? "", /16:10 Riyadh/);
  });

  it("is null once open, or when the server sent nothing", () => {
    assert.equal(decisionWait(opens, "Asia/Dubai", new Date("2026-12-30T13:10:00Z")), null);
    assert.equal(decisionWait(null, "Asia/Dubai"), null);
  });
});
