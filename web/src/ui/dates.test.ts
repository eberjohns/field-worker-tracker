import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  addDays,
  addMonths,
  addMonthsToIso,
  daysInMonth,
  formatDisplayDate,
  formatRelativeAge,
  formatSiteDateTime,
  formatRange,
  inRange,
  isValidIso,
  isWithin,
  localIsoDate,
  mondayOf,
  monthGrid,
  monthPeriod,
  moveByKey,
  parseUserDate,
  previousMonth,
  rangeSelect,
  todayIso,
  weekdayHeaders,
  weekdayIndex,
} from "./dates";

describe("ISO dates", () => {
  it("accepts real dates and rejects impossible ones", () => {
    assert.equal(isValidIso("2026-11-25"), true);
    assert.equal(isValidIso("2028-02-29"), true);
    assert.equal(isValidIso("2026-02-29"), false);
    assert.equal(isValidIso("2026-13-01"), false);
    assert.equal(isValidIso("25/11/2026"), false);
    assert.equal(isValidIso(""), false);
    assert.equal(isValidIso(null), false);
  });

  it("adds days across month and year ends without time-zone drift", () => {
    assert.equal(addDays("2026-11-30", 1), "2026-12-01");
    assert.equal(addDays("2026-12-31", 1), "2027-01-01");
    assert.equal(addDays("2026-03-01", -1), "2026-02-28");
    assert.equal(addDays("2026-10-25", 7), "2026-11-01");
  });

  it("adds months, clamping the day to the month's length", () => {
    assert.deepEqual(addMonths({ year: 2026, month: 12 }, 1), { year: 2027, month: 1 });
    assert.deepEqual(addMonths({ year: 2026, month: 1 }, -1), { year: 2025, month: 12 });
    assert.equal(addMonthsToIso("2026-01-31", 1), "2026-02-28");
    assert.equal(addMonthsToIso("2028-01-31", 1), "2028-02-29");
    assert.equal(daysInMonth({ year: 2026, month: 2 }), 28);
  });

  it("knows the weekday (0 = Monday)", () => {
    assert.equal(weekdayIndex("2026-11-25"), 2); // Wednesday
    assert.equal(weekdayIndex("2026-11-01"), 6); // Sunday
  });

  it("uses the browser's local day for today", () => {
    assert.equal(todayIso(new Date(2026, 10, 25, 23, 59)), "2026-11-25");
  });
});

describe("display and typing", () => {
  it("shows dates the en-GB way", () => {
    assert.equal(formatDisplayDate("2026-11-25"), "25 Nov 2026");
    assert.equal(formatDisplayDate("2026-11-25", { weekday: true }), "Wed, 25 Nov 2026");
    assert.equal(formatDisplayDate(""), "");
  });

  it("formats ranges", () => {
    assert.equal(formatRange("2026-11-01", "2026-11-07"), "1 Nov 2026 – 7 Nov 2026");
    assert.equal(formatRange("2026-11-01", "2026-11-01"), "1 Nov 2026");
    assert.equal(formatRange("2026-11-01", ""), "From 1 Nov 2026");
    assert.equal(formatRange("", "2026-11-07"), "Until 7 Nov 2026");
    assert.equal(formatRange("", ""), "");
  });

  it("reads typed dates day first", () => {
    assert.equal(parseUserDate("25/11/2026"), "2026-11-25");
    assert.equal(parseUserDate("5/1/2026"), "2026-01-05");
    assert.equal(parseUserDate("25-11-2026"), "2026-11-25");
    assert.equal(parseUserDate("25.11.26"), "2026-11-25");
    assert.equal(parseUserDate("2026-11-25"), "2026-11-25");
    assert.equal(parseUserDate("25 Nov 2026"), "2026-11-25");
    assert.equal(parseUserDate("25 november 2026"), "2026-11-25");
    assert.equal(parseUserDate(" 1 Dec 2026 "), "2026-12-01");
  });

  it("rejects text that is not a date", () => {
    assert.equal(parseUserDate("31/02/2026"), null);
    assert.equal(parseUserDate("11/25/2026"), null);
    assert.equal(parseUserDate("25 Foo 2026"), null);
    assert.equal(parseUserDate("tomorrow"), null);
    assert.equal(parseUserDate(""), null);
  });

  it("checks min and max", () => {
    assert.equal(isWithin("2026-11-25", "2026-11-01", "2026-11-30"), true);
    assert.equal(isWithin("2026-10-31", "2026-11-01", null), false);
    assert.equal(isWithin("2026-12-01", null, "2026-11-30"), false);
  });
});

describe("payroll months (DEC-79)", () => {
  it("gives a whole calendar month, without the browser's time zone", () => {
    assert.deepEqual(monthPeriod({ year: 2026, month: 11 }), { start: "2026-11-01", end: "2026-11-30" });
    assert.deepEqual(monthPeriod({ year: 2028, month: 2 }), { start: "2028-02-01", end: "2028-02-29" });
  });
  it("finds the previous month, across a year", () => {
    assert.deepEqual(previousMonth("2026-12-09"), { year: 2026, month: 11 });
    assert.deepEqual(previousMonth("2027-01-01"), { year: 2026, month: 12 });
  });
});

describe("month grid", () => {
  it("has six Monday-first weeks covering the month", () => {
    const grid = monthGrid({ year: 2026, month: 11 });
    assert.equal(grid.length, 6);
    assert.ok(grid.every((w) => w.length === 7));
    assert.equal(grid[0][0].iso, "2026-10-26");
    assert.equal(grid[0][0].inMonth, false);
    assert.equal(grid[0][6].iso, "2026-11-01");
    assert.equal(grid[0][6].inMonth, true);
    assert.equal(grid[5][6].iso, "2026-12-06");
    assert.equal(grid.flat().filter((c) => c.inMonth).length, 30);
  });

  it("can start the week on Sunday", () => {
    const grid = monthGrid({ year: 2026, month: 11 }, 6);
    assert.equal(grid[0][0].iso, "2026-11-01");
    assert.deepEqual(weekdayHeaders(6).slice(0, 2), ["Sun", "Mon"]);
  });
});

describe("range selection", () => {
  it("first click starts, second click ends, in either order", () => {
    let r = rangeSelect({ from: null, to: null }, "2026-11-10");
    assert.deepEqual(r, { from: "2026-11-10", to: null });
    r = rangeSelect(r, "2026-11-03");
    assert.deepEqual(r, { from: "2026-11-03", to: "2026-11-10" });
    r = rangeSelect(r, "2026-11-20");
    assert.deepEqual(r, { from: "2026-11-20", to: null });
  });

  it("knows the days inside a range", () => {
    const r = { from: "2026-11-03", to: "2026-11-10" };
    assert.equal(inRange("2026-11-03", r), true);
    assert.equal(inRange("2026-11-11", r), false);
    assert.equal(inRange("2026-11-05", { from: "2026-11-03", to: null }), false);
  });
});

describe("calendar keys", () => {
  it("moves by day, week, month and to the week's ends", () => {
    assert.equal(moveByKey("2026-11-25", "ArrowLeft"), "2026-11-24");
    assert.equal(moveByKey("2026-11-25", "ArrowDown"), "2026-12-02");
    assert.equal(moveByKey("2026-11-25", "PageUp"), "2026-10-25");
    assert.equal(moveByKey("2026-11-25", "Home"), "2026-11-23");
    assert.equal(moveByKey("2026-11-25", "End"), "2026-11-29");
    assert.equal(moveByKey("2026-11-25", "a"), null);
  });
});

describe("formatRelativeAge", () => {
  it("switches units at the boundaries", () => {
    assert.equal(formatRelativeAge(0), "just now");
    assert.equal(formatRelativeAge(59), "just now");
    assert.equal(formatRelativeAge(60), "1 min ago");
    assert.equal(formatRelativeAge(59 * 60 + 59), "59 min ago");
    assert.equal(formatRelativeAge(60 * 60), "1 h ago");
    assert.equal(formatRelativeAge(23 * 3600 + 3599), "23 h ago");
    assert.equal(formatRelativeAge(24 * 3600), "1 day ago");
    assert.equal(formatRelativeAge(2 * 86400 + 5), "2 days ago");
    assert.equal(formatRelativeAge(7 * 86400 - 1), "6 days ago");
    assert.equal(formatRelativeAge(7 * 86400), "1 week ago");
    assert.equal(formatRelativeAge(21 * 86400), "3 weeks ago");
    assert.equal(formatRelativeAge(60 * 86400), "2 months ago");
    assert.equal(formatRelativeAge(400 * 86400), "1 year ago");
  });
  it("says Never for missing or negative ages", () => {
    assert.equal(formatRelativeAge(-1), "Never");
    assert.equal(formatRelativeAge(null), "Never");
    assert.equal(formatRelativeAge(Number.NaN), "Never");
  });
});

describe("formatSiteDateTime", () => {
  it("shows the site-local date and time with the zone", () => {
    // 20:30 UTC on 30 Nov is 00:30 on 1 Dec in Dubai.
    assert.equal(formatSiteDateTime("2026-11-30T20:30:00Z", "Asia/Dubai"), "1 Dec 2026, 00:30 (Asia/Dubai)");
    assert.equal(formatSiteDateTime("2026-11-30T20:30:00Z", "Asia/Riyadh"), "30 Nov 2026, 23:30 (Asia/Riyadh)");
    assert.equal(formatSiteDateTime(null), "");
  });
});

describe("local dates (audit 2026-12-09 L3)", () => {
  it("takes the local calendar date, not the UTC one", () => {
    // 01:30 local on 10 March: in Dubai (UTC+4) that is still 9 March in UTC.
    const early = new Date(2031, 2, 10, 1, 30);
    assert.equal(localIsoDate(early), "2031-03-10");
    assert.equal(todayIso(early), "2031-03-10");
  });

  it("finds the Monday of the week", () => {
    assert.equal(mondayOf("2031-03-10"), "2031-03-10"); // a Monday
    assert.equal(mondayOf("2031-03-16"), "2031-03-10"); // the Sunday after
    assert.equal(mondayOf("2031-03-01"), "2031-02-24"); // across a month
    assert.equal(mondayOf("2031-01-01"), "2030-12-30"); // across a year
  });
});
