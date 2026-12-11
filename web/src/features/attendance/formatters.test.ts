import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { formatDateTimeIn, formatTime } from "./formatters";
import { formatZonedTime, zoneCity } from "../../ui/dates";

// 2026-12-07T04:00:00Z is 07:00 in Riyadh (UTC+3) and 08:00 in Dubai (UTC+4).
const INSTANT = "2026-12-07T04:00:00Z";

describe("times of the employee's day (client feedback, 11 Dec 2026)", () => {
  it("shows an instant in the employee's zone, never UTC", () => {
    assert.equal(formatTime(INSTANT, "Asia/Riyadh"), "07:00");
    assert.equal(formatTime(INSTANT, "Asia/Dubai"), "08:00");
    assert.equal(formatTime("2026-12-06T03:04:07Z", "Asia/Dubai"), "07:04");
  });

  it("falls back to the default country's zone, not UTC or the computer's", () => {
    assert.equal(formatTime(INSTANT), "08:00");
  });

  it("leaves planned times (already local) as they are", () => {
    assert.equal(formatTime("07:00:00", "Asia/Riyadh"), "07:00");
    assert.equal(formatTime(null, "Asia/Riyadh"), "-");
  });

  it("formats midnight as 00, not 24", () => {
    assert.equal(formatTime("2026-12-06T20:00:00Z", "Asia/Dubai"), "00:00");
  });

  it("names the zone by its city", () => {
    assert.equal(zoneCity("Asia/Dubai"), "Dubai");
    assert.equal(zoneCity("Asia/Riyadh"), "Riyadh");
    assert.equal(zoneCity("America/New_York"), "New York");
  });

  it("formats date and time with the city for comments and versions", () => {
    assert.equal(formatDateTimeIn(INSTANT, "Asia/Riyadh"), "7 Dec 2026, 07:00 Riyadh");
    assert.equal(formatDateTimeIn(null, "Asia/Riyadh"), "-");
  });

  it("can show seconds for the trail replay", () => {
    assert.equal(formatZonedTime("2026-12-07T04:00:09Z", "Asia/Riyadh", true), "07:00:09");
    assert.equal(formatZonedTime("not a date", "Asia/Riyadh"), "");
  });
});
