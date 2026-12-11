import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { exportRequestBody } from "./api";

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
