import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { dueDocumentRows, type DueDocument } from "./docExpiry";

const doc = (id: string, days: number, status: DueDocument["status"]): DueDocument => ({
  document_id: id,
  employee_name: "Worker",
  tally_id: `T${id}`,
  document_type: "EMIRATES_ID",
  expiry_date: "2026-12-01",
  days_remaining: days,
  status,
});

describe("dashboard document expiry rows", () => {
  it("shows expired documents first, then the soonest, and never OK ones", () => {
    const rows = dueDocumentRows([doc("a", 10, "EXPIRING"), doc("b", -3, "EXPIRED"), doc("c", 90, "OK"), doc("d", -30, "EXPIRED")]);
    assert.deepEqual(
      rows.map((r) => r.id),
      ["d", "b", "a"],
    );
    assert.equal(rows[0].expired, true);
    assert.equal(rows[0].when, "Expired 30d ago");
    assert.equal(rows[2].when, "10d left");
    assert.equal(rows[0].primary, "Worker (Td) · EMIRATES ID");
  });
});
