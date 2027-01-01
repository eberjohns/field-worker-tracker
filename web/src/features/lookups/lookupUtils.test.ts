import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  addOutcome,
  canBeDriver,
  designationFits,
  canManageLists,
  deactivateLines,
  filterOptionLabel,
  displayGrade,
  gradeLevelRange,
  gradeLevels,
  isBudgetOnly,
  optionsWithCurrent,
  selectOptions,
  sortValues,
  splitBudgetOnly,
  valueKey,
} from "./lookupUtils.ts";

describe("managed list helpers (DEC-60)", () => {
  it("compares values ignoring case and spaces, like the server", () => {
    assert.equal(valueKey("Gardener  Helper"), valueKey("gardenerhelper"));
  });

  it("sorts grades naturally, including grades above G7C", () => {
    assert.deepEqual(sortValues("grade_code", ["G10A", "G2A", "G25", "G1C", "G16A"]), [
      "G1C",
      "G2A",
      "G10A",
      "G16A",
      "G25",
    ]);
    assert.deepEqual(sortValues("staff_grade_description", ["team Leader", "Admin"]), ["Admin", "team Leader"]);
  });

  it("keeps the record's current value selectable, drops blanks and duplicates", () => {
    assert.deepEqual(optionsWithCurrent("grade_code", ["G1A", "", "g1a"], "G20A"), ["G1A", "G20A"]);
    assert.deepEqual(optionsWithCurrent("grade_code", [], null), []);
    assert.deepEqual(
      optionsWithCurrent("staff_grade_description", ["Gardener Helper"], "gardener helper"),
      ["Gardener Helper"],
    );
  });

  it("marks a current value that left the list, once the list has loaded", () => {
    assert.deepEqual(selectOptions("grade_code", ["G2A", "G1A"], "G20A", true), [
      { value: "G1A", label: "G1A" },
      { value: "G2A", label: "G2A" },
      { value: "G20A", label: "G20A (not in list)" },
    ]);
    // While loading, nothing is marked.
    assert.deepEqual(selectOptions("grade_code", [], "G20A", false), [{ value: "G20A", label: "G20A" }]);
  });

  it("only Admin manages the staff type list", () => {
    assert.ok(canManageLists("ADMIN"));
    assert.ok(!canManageLists("ENGINEER") && !canManageLists("SUPERVISOR") && !canManageLists(undefined));
  });

  it("reads add responses: added, duplicate, near match, error", () => {
    const added = addOutcome(201, { value: "Fountain Technician", id: "1" });
    assert.ok(added.kind === "added" && added.value === "Fountain Technician");
    const group = addOutcome(201, { id: "g1", code: "152", name: "Marina Parks" });
    assert.ok(group.kind === "added" && group.value === "Marina Parks" && group.body.code === "152");
    const dup = addOutcome(409, { code: "LOOKUP_DUPLICATE", existing: "Gardener Helper", is_active: true, detail: "x" });
    assert.equal(dup.kind, "exists");
    const dupGroup = addOutcome(409, { code: "DUPLICATE_NAME", existing: "Emaar", existing_id: "g2", is_active: true });
    assert.ok(dupGroup.kind === "exists" && dupGroup.existingId === "g2");
    const near = addOutcome(422, { code: "LOOKUP_NEAR_MATCH", value: "Gardner Helper", suggestions: ["Gardener Helper"] });
    assert.ok(near.kind === "near" && near.suggestions[0] === "Gardener Helper");
    assert.equal(addOutcome(422, { code: "NEAR_MATCH", suggestions: ["Emaar"] }).kind, "near");
    assert.deepEqual(addOutcome(409, { code: "DUPLICATE_CODE", detail: "Zone code 2 is already used" }), {
      kind: "error",
      message: "Zone code 2 is already used",
    });
  });

  it("formats the revision display suffix", () => {
    assert.equal(displayGrade("G3C", "2026"), "G3C-2026");
    assert.equal(displayGrade("G3C", null), "G3C");
  });
});

describe("budget-only staff types (v1.16.0)", () => {
  const list = ["Gardener Helper", "Project Manager", "HSE Engineer"];

  it("flags saved values that are not in the staff type list", () => {
    const { inList, notInList } = splitBudgetOnly(
      ["Project Manager", "QA/QC Engineer", "hse  engineer"],
      list,
    );
    assert.deepEqual(inList, ["Project Manager", "hse  engineer"]);
    assert.deepEqual(notInList, ["QA/QC Engineer"]);
  });

  it("matches ignoring case and spaces", () => {
    assert.ok(isBudgetOnly(["HSE Engineer"], "hse engineer"));
    assert.ok(!isBudgetOnly(["HSE Engineer"], "QA/QC Engineer"));
    assert.deepEqual(splitBudgetOnly([], list), { inList: [], notInList: [] });
  });
});

describe("filters and the deactivate confirm (owner, 1 Dec 2026)", () => {
  it("labels retired values", () => {
    assert.equal(filterOptionLabel({ value: "Hedge Trimmer", retired: true }), "Hedge Trimmer (retired)");
    assert.equal(filterOptionLabel({ value: "Gardener", retired: false }), "Gardener");
  });

  it("says what uses a value and whether it is budget-only", () => {
    const lines = deactivateLines({
      value: "Gardener",
      employees: 1,
      job_items: 12,
      budget_only_countries: ["AE"],
      is_last_active: false,
    });
    assert.match(lines[0], /1 active employee and 12 active job items/);
    assert.match(lines[1], /budget-only roles setting \(AE\)/);
    const none = deactivateLines({ value: "X", employees: 0, job_items: 0, budget_only_countries: [], is_last_active: false });
    assert.match(none[1], /not in the budget-only/);
  });
});

describe("designation grade levels (client feedback 22 Dec 2026)", () => {
  it("lists the levels the grades have, in order", () => {
    assert.deepEqual(gradeLevels(["G3C", "G1A", "G16A", "G3A", "G11A"]), ["G1", "G3", "G11", "G16"]);
  });
  it("describes the span a designation's grades cover", () => {
    assert.equal(gradeLevelRange(["G2A", "G3A", "G3B", "G4A"]), "G2–G4");
    assert.equal(gradeLevelRange(["G16A"]), "G16");
    assert.equal(gradeLevelRange([]), "");
  });
});

// Owner, 2 Jan 2027 (client feedback 22 Dec): drivers and designations by role.
it("canBeDriver: workers, supervisors and superintendents, never an engineer", () => {
  assert.equal(canBeDriver("WORKER"), true);
  assert.equal(canBeDriver("SUPERVISOR"), true);
  assert.equal(canBeDriver("superintendent"), true);
  assert.equal(canBeDriver("ENGINEER"), false);
  assert.equal(canBeDriver(null), false);
});

it("designationFits: the roles it lists, or every role when it lists none", () => {
  assert.equal(designationFits("WORKER", ["WORKER", "SUPERVISOR"]), true);
  assert.equal(designationFits("ENGINEER", ["WORKER", "SUPERVISOR"]), false);
  assert.equal(designationFits("ENGINEER", []), true);
  assert.equal(designationFits("ENGINEER", undefined), true);
});
