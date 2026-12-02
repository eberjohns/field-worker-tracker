import { test } from "node:test";
import assert from "node:assert/strict";
import {
  canEditRule,
  createPayload,
  defaultEffectiveFrom,
  editableLevels,
  emptyForm,
  filterSites,
  formErrors,
  formFromRule,
  jobKind,
  ruleLevel,
  ruleState,
  sortForSection,
  updatePayload,
  type TimeRule,
} from "./timeRules";

const rule = (over: Partial<TimeRule> = {}): TimeRule => ({
  id: "r1",
  name: "Summer",
  country: "AE",
  scope_type: "WORKSITES",
  scope_employee_id: null,
  worksite_ids: ["w1", "w2"],
  start_date: "2026-06-15",
  end_date: "2026-09-15",
  accommodation_start: "05:00:00",
  first_site_start: "06:00:00",
  break_minutes: 150,
  last_site_end: "16:30:00",
  accommodation_end: null,
  standard_hours_change_minutes: 0,
  notes: null,
  is_active: true,
  version: 3,
  ...over,
});

test("levels from the scope and the end date", () => {
  assert.equal(ruleLevel({ scope_type: "COMPANY", end_date: null }), "COMPANY_DEFAULT");
  assert.equal(ruleLevel({ scope_type: "COMPANY", end_date: "2026-09-01" }), "COMPANY_SEASON");
  assert.equal(ruleLevel({ scope_type: "TEAM", end_date: null }), null);
  assert.equal(ruleLevel({ scope_type: "COMPANY", end_date: null, level: "COMPANY_SEASON" }), "COMPANY_SEASON");
});

test("who may change which level", () => {
  assert.equal(editableLevels("ADMIN").length, 5);
  assert.deepEqual(editableLevels("ENGINEER"), ["WORKSITES", "EMPLOYEE"]);
  assert.deepEqual(editableLevels("SUPERINTENDENT"), ["WORKSITES", "EMPLOYEE"]);
  assert.deepEqual(editableLevels("SUPERVISOR"), []);
  assert.equal(canEditRule("ENGINEER", rule({ scope_type: "COMPANY", end_date: null })), false);
  assert.equal(canEditRule("ENGINEER", rule()), true);
});

test("in effect, upcoming and ended; the section order", () => {
  const today = "2026-07-01";
  assert.equal(ruleState(rule(), today), "IN_EFFECT");
  assert.equal(ruleState(rule({ start_date: "2026-08-01" }), today), "UPCOMING");
  assert.equal(ruleState(rule({ end_date: "2026-06-30" }), today), "ENDED");
  const sorted = sortForSection(
    [
      rule({ id: "ended", end_date: "2026-06-30" }),
      rule({ id: "later", start_date: "2026-09-01" }),
      rule({ id: "soon", start_date: "2026-08-01" }),
      rule({ id: "now" }),
    ],
    today,
  );
  assert.deepEqual(sorted.map((r) => r.id), ["now", "soon", "later", "ended"]);
});

test("worksite filters: kind from the job number, group, zone, search", () => {
  const sites = [
    { id: "a", job_number: "12A11159", job_name: "Park", group_id: "g1", zone_id: "z1" },
    { id: "b", job_number: "12B10001", job_name: "Mall", group_id: "g1", zone_id: "z2" },
    { id: "c", job_number: "12C10002", job_name: "Fountain", group_id: "g2", zone_id: "z1" },
  ];
  assert.equal(jobKind("12C10002"), "C");
  const ids = (f: Partial<Parameters<typeof filterSites>[1]>) =>
    filterSites(sites, { kinds: [], groupId: "", zoneId: "", q: "", ...f }).map((s) => s.id);
  assert.deepEqual(ids({ kinds: ["A", "C"] }), ["a", "c"]);
  assert.deepEqual(ids({ groupId: "g1" }), ["a", "b"]);
  assert.deepEqual(ids({ zoneId: "z1", kinds: ["B"] }), []);
  assert.deepEqual(ids({ q: "mall" }), ["b"]);
  assert.deepEqual(ids({ q: "12c" }), ["c"]);
});

test("form checks per level", () => {
  const base = emptyForm({ name: "X", start_date: "2026-01-01" });
  assert.ok(formErrors({ ...base }).level);
  const def = formErrors({ ...base, level: "COMPANY_DEFAULT", first_site_start: "06:00" });
  assert.ok(def.accommodation_start && def.break_minutes && !def.first_site_start);
  assert.ok(formErrors({ ...base, level: "COMPANY_DEFAULT", end_date: "2026-02-01" }).end_date);
  assert.ok(formErrors({ ...base, level: "COMPANY_SEASON" }).end_date);
  assert.deepEqual(formErrors({ ...base, level: "COMPANY_SEASON", end_date: "2026-02-01", break_minutes: "90" }), {});
  assert.ok(formErrors({ ...base, level: "WORKSITES" }).worksite_ids);
  assert.ok(formErrors({ ...base, level: "EMPLOYEE" }).scope_employee_id);
  assert.ok(formErrors({ ...base, level: "DRIVERS", break_minutes: "x" }).break_minutes);
});

test("create sends blanks as null (inherit) and only the level's target", () => {
  const p = createPayload(
    emptyForm({ name: "Hot sites", level: "WORKSITES", worksite_ids: ["w1"], scope_employee_id: "e9", start_date: "2026-06-01", break_minutes: "120" }),
  );
  assert.equal(p.level, "WORKSITES");
  assert.deepEqual(p.worksite_ids, ["w1"]);
  assert.equal(p.scope_employee_id, null);
  assert.equal(p.break_minutes, 120);
  assert.equal(p.first_site_start, null);
});

test("an edit sends only what changed; clearing sends null; a later change date splits", () => {
  const r = rule();
  const form = formFromRule(r);
  assert.equal(form.first_site_start, "06:00");
  assert.deepEqual(updatePayload(r, form, r.start_date), { version: 3 });

  const cleared = updatePayload(r, { ...form, last_site_end: "", end_date: "" }, r.start_date);
  assert.deepEqual(cleared, { version: 3, last_site_end: null, end_date: null });

  const split = updatePayload(r, { ...form, break_minutes: "120", worksite_ids: ["w2", "w1", "w3"] }, "2026-08-01");
  assert.deepEqual(split, { version: 3, break_minutes: 120, worksite_ids: ["w2", "w1", "w3"], effective_from: "2026-08-01" });
  assert.equal(defaultEffectiveFrom(r, "2026-07-01"), "2026-07-01");
  assert.equal(defaultEffectiveFrom(r, "2026-05-01"), "2026-06-15");
});
