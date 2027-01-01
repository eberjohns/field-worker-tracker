// Managed lists (DEC-60): staff types and grade codes. Pure helpers, tested with node:test.
// Owner decision 23 Nov 2026: dropdowns are plain; Admin adds staff types in Settings; grade codes
// come only from active salary revisions.

export type ListKey = "staff_grade_description" | "grade_code";

export interface LookupValue {
  id: string | null;
  value: string;
  is_active: boolean;
  source: string;
  version: number | null;
  created_at?: string | null;
  /** Designations only: the grade level it maps to, e.g. "G3" (client feedback, 22 Dec 2026). */
  grade_level?: string | null;
  /** Designations only: the roles it fits (owner, 2 Jan 2027); empty: every role. */
  roles?: string[];
}

/** Employee roles, in the order the forms list them. */
export const EMPLOYEE_ROLES = ["WORKER", "SUPERVISOR", "SUPERINTENDENT", "ENGINEER"] as const;

/** Designated Driver: Workers, Supervisors and Superintendents only (owner, 2 Jan 2027). */
export function canBeDriver(role: string | null | undefined): boolean {
  return ["WORKER", "SUPERVISOR", "SUPERINTENDENT"].includes((role ?? "").toUpperCase());
}

/** A designation fits a role when it lists it, or lists no roles (owner, 2 Jan 2027). */
export function designationFits(role: string | null | undefined, roles: readonly string[] | null | undefined): boolean {
  return !roles || roles.length === 0 || roles.includes((role ?? "").toUpperCase());
}

/** The grade levels the active grade codes have, in order: ["G1", "G2", ..., "G16"]. */
export function gradeLevels(codes: readonly string[]): string[] {
  const nums = new Set<number>();
  for (const c of codes) {
    const m = /^G(\d{1,2})/.exec(c);
    if (m) nums.add(Number(m[1]));
  }
  return [...nums].sort((a, b) => a - b).map((n) => `G${n}`);
}

export const LIST_LABELS: Record<ListKey, string> = {
  staff_grade_description: "Staff Grade Description",
  grade_code: "Grade code",
};

/** Case- and space-insensitive key, the same rule as the server ("Gardener  helper" == "GardenerHelper"). */
export function valueKey(v: string): string {
  return (v || "").replace(/\s+/g, "").toLowerCase();
}

const GRADE_RE = /^G(\d+)([A-Z]?)$/;

export function gradeSortKey(code: string): [number, string] {
  const m = GRADE_RE.exec(code);
  return m ? [Number(m[1]), m[2]] : [10_000, code];
}

export function compareGrades(a: string, b: string): number {
  const [na, la] = gradeSortKey(a);
  const [nb, lb] = gradeSortKey(b);
  return na !== nb ? na - nb : la.localeCompare(lb);
}

/** Grades in natural order (G1A < G2A < G10A); staff types alphabetically. */
export function sortValues(listKey: ListKey, values: readonly string[]): string[] {
  const copy = [...values];
  return listKey === "grade_code"
    ? copy.sort(compareGrades)
    : copy.sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
}

/** Dropdown options: the list, de-duplicated, plus the record's current value (even if deactivated). */
export function optionsWithCurrent(
  listKey: ListKey,
  values: readonly string[],
  current?: string | null,
): string[] {
  const byKey = new Map<string, string>();
  for (const v of values) {
    if (typeof v === "string" && v.trim() !== "" && !byKey.has(valueKey(v))) byKey.set(valueKey(v), v.trim());
  }
  if (current && current.trim() !== "" && !byKey.has(valueKey(current))) {
    byKey.set(valueKey(current), current.trim());
  }
  return sortValues(listKey, [...byKey.values()]);
}

export interface SelectOption {
  value: string;
  label: string;
}

/**
 * Options for a plain dropdown: the active values, plus the record's current value when it is
 * not in the list any more, marked "(not in list)" once the list has loaded.
 */
export function selectOptions(
  listKey: ListKey,
  values: readonly string[],
  current: string | null | undefined,
  loaded: boolean,
): SelectOption[] {
  const listed = new Set(values.map(valueKey));
  return optionsWithCurrent(listKey, values, current).map((v) => ({
    value: v,
    label: loaded && !listed.has(valueKey(v)) ? `${v} (not in list)` : v,
  }));
}

/** Only Admin adds, deactivates and reactivates staff types (Settings > Managed Lists). */
export function canManageLists(role: string | null | undefined): boolean {
  return role === "ADMIN";
}

/** "G3C" + "2026" -> "G3C-2026"; the stored value stays the base code (DEC-58). */
export function displayGrade(base: string, suffixLabel?: string | null): string {
  return suffixLabel ? `${base}-${suffixLabel}` : base;
}

export type AddOutcome =
  | { kind: "added"; value: string; body: any }
  | { kind: "exists"; value: string; existingId: string | null; isActive: boolean; message: string }
  | { kind: "near"; value: string; suggestions: string[]; message: string }
  | { kind: "error"; message: string };

const DUPLICATE_CODES = new Set(["LOOKUP_DUPLICATE", "DUPLICATE_NAME"]);
const NEAR_CODES = new Set(["LOOKUP_NEAR_MATCH", "NEAR_MATCH"]);

/**
 * Turn an "add" response into what an add form shows. Shared by the staff type form
 * (POST /lookups) and the group and zone forms (POST /groups, /zones).
 */
export function addOutcome(status: number, body: any): AddOutcome {
  if (status === 201 || status === 200) {
    return { kind: "added", value: String(body?.value ?? body?.name ?? ""), body };
  }
  if (status === 409 && DUPLICATE_CODES.has(body?.code)) {
    return {
      kind: "exists",
      value: String(body.existing ?? ""),
      existingId: body.existing_id ? String(body.existing_id) : null,
      isActive: body.is_active !== false,
      message: String(body.detail ?? "Already in the list."),
    };
  }
  if (status === 422 && NEAR_CODES.has(body?.code)) {
    return {
      kind: "near",
      value: String(body.value ?? ""),
      suggestions: Array.isArray(body.suggestions) ? body.suggestions.map(String) : [],
      message: String(body.detail ?? ""),
    };
  }
  const msg = typeof body?.detail === "string" ? body.detail : "Could not add the value.";
  return { kind: "error", message: msg };
}

/**
 * Budget-only staff types (Settings): which saved values match an active staff type and which
 * are not in the list (compared like the server: ignoring case and spaces). A value not in the
 * list can be added to the list (Admin) or removed from the setting.
 */
export function splitBudgetOnly(
  saved: readonly string[],
  listValues: readonly string[],
): { inList: string[]; notInList: string[] } {
  const known = new Set(listValues.map(valueKey));
  const inList: string[] = [];
  const notInList: string[] = [];
  for (const v of saved) (known.has(valueKey(v)) ? inList : notInList).push(v);
  return { inList, notInList };
}

/** Is `value` one of the saved budget-only values (ignoring case and spaces)? */
export function isBudgetOnly(saved: readonly string[], value: string): boolean {
  const key = valueKey(value);
  return saved.some((v) => valueKey(v) === key);
}

/** A filter option: a value present in the data being filtered (owner, 1 Dec 2026). */
export interface FilterOption {
  value: string;
  retired: boolean;
}

/** "Hedge Trimmer (retired)" for a value deactivated in the list; filters still offer it. */
export function filterOptionLabel(o: FilterOption): string {
  return o.retired ? `${o.value} (retired)` : o.value;
}

/** What uses a value, from GET /lookups/{list}/{id}/usage. */
export interface LookupUsage {
  value: string;
  employees: number;
  job_items: number;
  budget_only_countries: string[];
  is_last_active: boolean;
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** The lines of the deactivate confirm. */
export function deactivateLines(u: LookupUsage): string[] {
  const lines = [
    `Used by ${plural(u.employees, "active employee", "active employees")} and ${plural(
      u.job_items,
      "active job item",
      "active job items",
    )}. They keep it.`,
  ];
  lines.push(
    u.budget_only_countries.length
      ? `It is in the budget-only roles setting (${u.budget_only_countries.join(", ")}); it stays there until you remove it.`
      : "It is not in the budget-only roles setting.",
  );
  lines.push("Once retired it can't be chosen for new records. Filters still list it as \"(retired)\".");
  return lines;
}

/** "G2–G4" for the levels a designation's grades span; "" when there are none. */
export function gradeLevelRange(codes: readonly string[]): string {
  const levels = [...new Set(codes.map((c) => /^G(\d{1,2})/.exec(c)?.[1]).filter(Boolean))].map(Number).sort((a, b) => a - b);
  if (levels.length === 0) return "";
  return levels.length === 1 ? `G${levels[0]}` : `G${levels[0]}–G${levels[levels.length - 1]}`;
}
