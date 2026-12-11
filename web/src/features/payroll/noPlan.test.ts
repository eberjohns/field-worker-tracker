import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { hasNoScheduledWork } from "./noPlan";

describe("hasNoScheduledWork", () => {
  it("is true for a worker with no scheduled hours", () => {
    assert.equal(hasNoScheduledWork({ employee_role: "WORKER", scheduled_hours: 0 }), true);
    assert.equal(hasNoScheduledWork({ role: "worker", scheduled_hours: "0.00" }), true);
    assert.equal(hasNoScheduledWork({ employee_role: "WORKER", scheduled_hours: null }), true);
  });

  it("is false once any work is planned", () => {
    assert.equal(hasNoScheduledWork({ employee_role: "WORKER", scheduled_hours: 8 }), false);
    assert.equal(hasNoScheduledWork({ employee_role: "WORKER", scheduled_hours: "0.5" }), false);
  });

  it("leaves out non-workers (they show Not tracked) and records with no salary", () => {
    assert.equal(hasNoScheduledWork({ employee_role: "SUPERVISOR", scheduled_hours: 0 }), false);
    assert.equal(hasNoScheduledWork({ employee_role: "ENGINEER", scheduled_hours: 0 }), false);
    assert.equal(
      hasNoScheduledWork({ employee_role: "WORKER", scheduled_hours: 0, missing_salary_structure: true }),
      false,
    );
  });

  it("reads a missing role as a worker, like the payroll table", () => {
    assert.equal(hasNoScheduledWork({ scheduled_hours: 0 }), true);
  });
});
