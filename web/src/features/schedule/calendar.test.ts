import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  dayStatus,
  filterDay,
  fmtH,
  mondayOf,
  monthGrid,
  monthRange,
  periodTotals,
  shiftMonth,
  weekDays,
  type CalendarDay,
} from "./calendar";

const TODAY = "2026-03-15";

describe("dayStatus (mirror of fw.rules.scheduling.day_status)", () => {
  it("gives each of the five statuses", () => {
    assert.equal(dayStatus("2026-03-20", TODAY, 0, 8, 0), "NOT_APPLICABLE");
    assert.equal(dayStatus("2026-03-20", TODAY, 8, 0, 0), "GAP");
    assert.equal(dayStatus("2026-03-20", TODAY, 8, 4, 0), "PARTLY_COVERED");
    assert.equal(dayStatus("2026-03-20", TODAY, 8, 8, 0), "COVERED");
    assert.equal(dayStatus("2026-03-02", TODAY, 8, 8, 8), "DONE");
  });
  it("judges past days by approved attendance alone once there is some", () => {
    assert.equal(dayStatus("2026-03-02", TODAY, 8, 8, 8, true), "DONE");
    assert.equal(dayStatus("2026-03-02", TODAY, 8, 8, 4, true), "PARTLY_COVERED");
    // Approved with no hours (an approved absence): a gap, whatever was planned.
    assert.equal(dayStatus("2026-03-02", TODAY, 8, 8, 0, true), "GAP");
    // Approved hours count as approved attendance even without the flag.
    assert.equal(dayStatus("2026-03-02", TODAY, 8, 8, 4), "PARTLY_COVERED");
  });
  it("judges past days without approved attendance by plan", () => {
    assert.equal(dayStatus("2026-03-02", TODAY, 8, 8, 0), "COVERED");
    assert.equal(dayStatus("2026-03-02", TODAY, 8, 4, 0), "PARTLY_COVERED");
    assert.equal(dayStatus("2026-03-02", TODAY, 8, 0, 0), "GAP");
  });
  it("never judges today by attendance", () => {
    assert.equal(dayStatus(TODAY, TODAY, 8, 8, 8, true), "COVERED");
    assert.equal(dayStatus(TODAY, TODAY, 8, 8, 0, true), "COVERED");
  });
});

const day = (over: Partial<CalendarDay> = {}): CalendarDay =>
  ({
    date: "2026-03-02",
    status: "DONE",
    required_hours: "16",
    planned_hours: "16",
    attended_hours: "12",
    unassigned_attended_hours: "4",
    due_marker: true,
    items: [
      {
        job_item_id: "A",
        status: "DONE",
        required_staff: 1,
        planned_staff: 1,
        required_hours: "8",
        planned_hours: "8",
        attended_hours: "8",
        due_windows: [],
        people: [],
      },
      {
        job_item_id: "B",
        status: "PARTLY_COVERED",
        required_staff: 1,
        planned_staff: 1,
        required_hours: "8",
        planned_hours: "8",
        attended_hours: "4",
        due_windows: [{ window_start: "2026-03-01", window_end: "2026-03-31" }],
        people: [],
      },
    ],
    ...over,
  }) as CalendarDay;

describe("Job Items filter", () => {
  it("all items: unplanned attended hours count", () => {
    const v = filterDay(day(), TODAY, null);
    assert.equal(v.required, 16);
    assert.equal(v.attended, 16);
    assert.equal(v.status, "DONE");
    assert.equal(v.dueMarker, true);
  });
  it("recomputes status, hours and the due marker for the chosen items", () => {
    const a = filterDay(day(), TODAY, new Set(["A"]));
    assert.deepEqual([a.status, a.required, a.attended, a.dueMarker], ["DONE", 8, 8, false]);
    const b = filterDay(day(), TODAY, new Set(["B"]));
    assert.deepEqual([b.status, b.attended, b.dueMarker], ["PARTLY_COVERED", 4, true]);
    const none = filterDay(day(), TODAY, new Set());
    assert.equal(none.status, "NOT_APPLICABLE");
  });
  it("carries approved attendance per item (an approved absence is a gap)", () => {
    const [a, b] = day().items;
    const absent = day({
      unassigned_attended_hours: "0",
      has_approved_attendance: true,
      items: [
        { ...a, attended_hours: "0", has_approved_attendance: true },
        { ...b, attended_hours: "0", has_approved_attendance: false },
      ],
    });
    assert.equal(filterDay(absent, TODAY, new Set(["A"])).status, "GAP");
    assert.equal(filterDay(absent, TODAY, new Set(["B"])).status, "COVERED"); // not approved yet
    const all = filterDay(absent, TODAY, null);
    assert.deepEqual([all.status, all.approved], ["GAP", true]);
  });
  it("totals the cards over the days in view", () => {
    const future = day({ date: "2026-03-20", unassigned_attended_hours: "0" });
    const gap = filterDay(
      day({ date: "2026-03-21", items: [{ ...day().items[0], planned_hours: "0", attended_hours: "0" }] }),
      TODAY,
      null,
    );
    const t = periodTotals([filterDay(day(), TODAY, null), filterDay(future, TODAY, new Set(["A"])), gap]);
    // 16+8+8 required; 16+8+0 planned; done 16 + 8 + 4 (the gap day's unplanned hours, all items shown).
    assert.deepEqual(t, { required: 32, planned: 24, gapDays: 1, done: 28 });
  });
});

describe("dates", () => {
  it("month grid runs Mon–Sun and greys other months", () => {
    const g = monthGrid("2026-05"); // 1 May 2026 is a Friday
    assert.equal(g[0][0].date, "2026-04-27");
    assert.equal(g[0][0].inMonth, false);
    assert.equal(g[0][4].date, "2026-05-01");
    assert.equal(g.at(-1)!.at(-1)!.date, "2026-05-31");
    assert.ok(g.every((w) => w.length === 7));
  });
  it("ranges and weeks", () => {
    assert.deepEqual(monthRange("2028-02"), { from: "2028-02-01", to: "2028-02-29" });
    assert.equal(shiftMonth("2026-01", -1), "2025-12");
    assert.equal(mondayOf("2026-03-15"), "2026-03-09");
    assert.equal(weekDays("2026-03-09").at(-1), "2026-03-15");
    assert.equal(fmtH(176), "176 h");
    assert.equal(fmtH(7.46), "7.5 h");
  });
});
