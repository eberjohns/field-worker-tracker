import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { canPurgeYear, purgeAllowedFrom, purgeConfirmed, purgeConfirmationText } from "./archivePurge";

describe("archive purge rules (DOC-1, DEC-38)", () => {
  it("allow a purge only 13 months after the year ends", () => {
    assert.equal(purgeAllowedFrom(2025), "2027-02-01");
    assert.equal(canPurgeYear(2025, "2027-01-31"), false);
    assert.equal(canPurgeYear(2025, "2027-02-01"), true);
    assert.equal(canPurgeYear(2026, "2027-01-01"), false);
  });

  it("need the exact typed confirmation", () => {
    assert.equal(purgeConfirmationText(2024), "PURGE 2024");
    assert.equal(purgeConfirmed(2024, "PURGE 2024"), true);
    assert.equal(purgeConfirmed(2024, " PURGE 2024 "), true);
    assert.equal(purgeConfirmed(2024, "purge 2024"), false);
    assert.equal(purgeConfirmed(2024, "PURGE 2023"), false);
    assert.equal(purgeConfirmed(2024, ""), false);
  });
});
