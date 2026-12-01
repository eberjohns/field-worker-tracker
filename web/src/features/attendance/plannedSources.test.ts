import { test } from "node:test";
import assert from "node:assert/strict";
import { plannedRows, sourceText } from "./plannedSources";

const calc = {
  planned_accommodation_departure: "06:00:00",
  planned_first_site_start: "07:00:00",
  planned_break_minutes: 0,
  planned_last_site_end: "14:00:00",
  planned_accommodation_return: "16:30:00",
  inputs_snapshot: {
    has_accommodation: true,
    planned_sources: {
      accommodation_start: { kind: "TIME_RULE", label: "Standard Day", rule_id: "r1", scope_type: "COMPANY" },
      first_site_start: { kind: "TIME_RULE", label: "Standard Day", rule_id: "r1", scope_type: "COMPANY" },
      break_minutes: { kind: "TIME_RULE", label: "Ramadan", rule_id: "r2", scope_type: "COMPANY" },
      last_site_end: { kind: "TIME_RULE", label: "Ramadan", rule_id: "r2", scope_type: "COMPANY" },
      accommodation_end: { kind: "COMPANY_DEFAULT", label: "Company default settings" },
    },
  },
};

test("each planned point shows its value and the rule that supplied it", () => {
  const rows = plannedRows(calc);
  assert.deepEqual(
    rows.map((r) => [r.label, r.value, sourceText(r.source)]),
    [
      ["Leave accommodation", "06:00", "Standard Day (company rule)"],
      ["First site start", "07:00", "Standard Day (company rule)"],
      ["Break", "0 min", "Ramadan (company rule)"],
      ["Last site end", "14:00", "Ramadan (company rule)"],
      ["Back at accommodation", "16:30", "Company default settings"],
    ],
  );
});

test("no accommodation: only the site points; old calculations say the source wasn't recorded", () => {
  const rows = plannedRows({ ...calc, inputs_snapshot: { has_accommodation: false } });
  assert.deepEqual(rows.map((r) => r.key), ["first_site_start", "break_minutes", "last_site_end"]);
  assert.equal(sourceText(rows[0].source), "Not recorded (calculated before v1.44.0)");
  assert.equal(sourceText({ kind: "TIME_RULE", label: "Night crew", scope_type: "TEAM" }), "Night crew (crew rule)");
});
