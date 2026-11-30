import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { formatRange, groupHolidays, groupOn, totalDays, type HolidayRow } from "./group";

const row = (id: string, holiday_date: string, name: string, is_tentative = false): HolidayRow => ({
  id,
  holiday_date,
  name,
  country: "AE",
  is_tentative,
});

describe("holiday grouping", () => {
  const rows = [
    row("c", "2026-03-22", "Eid Al Fitr", true),
    row("a", "2026-03-20", "Eid Al Fitr", true),
    row("b", "2026-03-21", "Eid Al Fitr", true),
    row("n", "2026-01-01", "New Year's Day"),
    row("x", "2026-12-02", "National Day"),
    row("y", "2026-12-03", "National Day"),
    row("z", "2026-12-05", "National Day"),
  ];
  const groups = groupHolidays(rows);

  it("joins consecutive days of the same holiday, in date order", () => {
    assert.deepEqual(
      groups.map((g) => [g.name, g.from, g.to, g.days, g.isTentative]),
      [
        ["New Year's Day", "2026-01-01", "2026-01-01", 1, false],
        ["Eid Al Fitr", "2026-03-20", "2026-03-22", 3, true],
        ["National Day", "2026-12-02", "2026-12-03", 2, false],
        ["National Day", "2026-12-05", "2026-12-05", 1, false],
      ],
    );
    assert.deepEqual(groups[1].ids, ["a", "b", "c"]);
  });

  it("keeps different names or flags apart even on consecutive days", () => {
    const g = groupHolidays([row("1", "2026-06-15", "Arafat Day"), row("2", "2026-06-16", "Eid Al Adha", true)]);
    assert.equal(g.length, 2);
    const f = groupHolidays([row("1", "2026-06-15", "Eid"), row("2", "2026-06-16", "Eid", true)]);
    assert.equal(f.length, 2);
  });

  it("formats ranges like the mockup and counts days", () => {
    assert.equal(formatRange("2026-01-01", "2026-01-01"), "1 Jan");
    assert.equal(formatRange("2026-03-20", "2026-03-22"), "20–22 Mar");
    assert.equal(formatRange("2026-03-30", "2026-04-01"), "30 Mar – 1 Apr");
    assert.equal(totalDays(groups), 7);
    assert.equal(groupOn(groups, "2026-03-21")?.name, "Eid Al Fitr");
    assert.equal(groupOn(groups, "2026-12-04"), undefined);
  });

  it("joins across a month end", () => {
    const g = groupHolidays([row("1", "2026-03-31", "Eid"), row("2", "2026-04-01", "Eid")]);
    assert.equal(g.length, 1);
    assert.equal(formatRange(g[0].from, g[0].to), "31 Mar – 1 Apr");
  });
});
