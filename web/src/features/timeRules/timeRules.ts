// Time rule levels (DEC-71, owner 2 Dec 2026): Company default, Company season, Worksites,
import { DEFAULT_COUNTRY } from "../countries";
// Drivers, Employee. Most specific first: Employee > Drivers > Worksites > Company season >
// Company default. A rule sets only the times it fills; blank times inherit from the level below.

export type Level = "COMPANY_DEFAULT" | "COMPANY_SEASON" | "WORKSITES" | "DRIVERS" | "EMPLOYEE";

export interface TimeRule {
  id: string;
  name: string;
  country: string | null;
  scope_type: string;
  scope_employee_id: string | null;
  worksite_ids: string[];
  start_date: string;
  end_date: string | null;
  accommodation_start: string | null;
  first_site_start: string | null;
  break_minutes: number | null;
  last_site_end: string | null;
  accommodation_end: string | null;
  standard_hours_change_minutes: number | null;
  notes: string | null;
  is_active: boolean;
  version: number;
  level?: string | null;
  level_label?: string | null;
  is_default?: boolean;
  missing_default_times?: string[];
  employee_label?: string | null;
  worksite_labels?: string[];
}

export const LEVELS: { value: Level; label: string; hint: string }[] = [
  { value: "COMPANY_DEFAULT", label: "Company default", hint: "No end date; sets all five times." },
  { value: "COMPANY_SEASON", label: "Company season", hint: "Has an end date; sets only what changes." },
  { value: "WORKSITES", label: "Worksites", hint: "The chosen worksites." },
  { value: "DRIVERS", label: "Drivers", hint: "Every driver." },
  { value: "EMPLOYEE", label: "Employee", hint: "One person." },
];

export const LEVEL_TONE: Record<Level, "neutral" | "primary" | "info" | "warning" | "success"> = {
  COMPANY_DEFAULT: "neutral",
  COMPANY_SEASON: "primary",
  WORKSITES: "info",
  DRIVERS: "warning",
  EMPLOYEE: "success",
};

export const TIME_FIELDS = [
  { key: "accommodation_start", label: "Leave accommodation", short: "Acc. start" },
  { key: "first_site_start", label: "First site start", short: "1st site" },
  { key: "break_minutes", label: "Break (min)", short: "Break" },
  { key: "last_site_end", label: "Last site end", short: "Last site" },
  { key: "accommodation_end", label: "Back at accommodation", short: "Acc. end" },
] as const;

export type TimeKey = (typeof TIME_FIELDS)[number]["key"];

/** The level of a rule (from the API, or worked out from the scope and end date). */
export function ruleLevel(rule: Pick<TimeRule, "scope_type" | "end_date" | "level">): Level | null {
  if (rule.level && LEVELS.some((l) => l.value === rule.level)) return rule.level as Level;
  switch (rule.scope_type) {
    case "COMPANY":
      return rule.end_date ? "COMPANY_SEASON" : "COMPANY_DEFAULT";
    case "WORKSITES":
    case "DRIVERS":
    case "EMPLOYEE":
      return rule.scope_type;
    default:
      return null;
  }
}

export function levelLabel(level: string | null | undefined): string {
  return LEVELS.find((l) => l.value === level)?.label ?? level ?? "";
}

/** Levels a role may create, edit or end (scope is checked by the server too). */
export function editableLevels(role: string | null | undefined): Level[] {
  if (role === "ADMIN") return LEVELS.map((l) => l.value);
  if (role === "ENGINEER" || role === "SUPERINTENDENT") return ["WORKSITES", "EMPLOYEE"];
  return [];
}

export function canEditRule(role: string | null | undefined, rule: TimeRule): boolean {
  const level = ruleLevel(rule);
  return level !== null && editableLevels(role).includes(level);
}

export type RuleState = "IN_EFFECT" | "UPCOMING" | "ENDED";

export function ruleState(rule: Pick<TimeRule, "start_date" | "end_date">, today: string): RuleState {
  if (rule.start_date > today) return "UPCOMING";
  if (rule.end_date && rule.end_date < today) return "ENDED";
  return "IN_EFFECT";
}

/** In effect today first (the latest start first), then upcoming by start, then ended. */
export function sortForSection(rules: TimeRule[], today: string): TimeRule[] {
  const order: Record<RuleState, number> = { IN_EFFECT: 0, UPCOMING: 1, ENDED: 2 };
  return [...rules].sort((a, b) => {
    const sa = ruleState(a, today);
    const sb = ruleState(b, today);
    if (sa !== sb) return order[sa] - order[sb];
    return sa === "UPCOMING" ? a.start_date.localeCompare(b.start_date) : b.start_date.localeCompare(a.start_date);
  });
}

/** The job kind of a job number: its 3rd character (A outdoor, B indoor, C water feature). */
export function jobKind(jobNumber: string): string {
  return /^\d{2}[ABC]/.test(jobNumber) ? jobNumber[2] : "";
}

export interface SiteOption {
  id: string;
  job_number: string;
  job_name: string;
  group_id?: string | null;
  group_name?: string | null;
  zone_id?: string | null;
  zone_name?: string | null;
}

export interface SiteFilter {
  kinds: string[]; // empty: all
  groupId: string;
  zoneId: string;
  q: string;
}

export function filterSites(sites: SiteOption[], f: SiteFilter): SiteOption[] {
  const q = f.q.trim().toLowerCase();
  return sites.filter(
    (s) =>
      (f.kinds.length === 0 || f.kinds.includes(jobKind(s.job_number))) &&
      (!f.groupId || s.group_id === f.groupId) &&
      (!f.zoneId || s.zone_id === f.zoneId) &&
      (!q || s.job_number.toLowerCase().includes(q) || s.job_name.toLowerCase().includes(q)),
  );
}

// --- the form ------------------------------------------------------------------------------------

export interface RuleForm {
  name: string;
  country: string;
  level: Level | "";
  worksite_ids: string[];
  scope_employee_id: string;
  start_date: string;
  end_date: string;
  accommodation_start: string;
  first_site_start: string;
  break_minutes: string;
  last_site_end: string;
  accommodation_end: string;
  standard_hours_change_minutes: string;
  notes: string;
}

const hhmm = (t: string | null | undefined) => (t ? t.slice(0, 5) : "");

export function emptyForm(preset: Partial<RuleForm> = {}, today = ""): RuleForm {
  return {
    name: "",
    country: DEFAULT_COUNTRY,
    level: "",
    worksite_ids: [],
    scope_employee_id: "",
    start_date: today,
    end_date: "",
    accommodation_start: "",
    first_site_start: "",
    break_minutes: "",
    last_site_end: "",
    accommodation_end: "",
    standard_hours_change_minutes: "",
    notes: "",
    ...preset,
  };
}

export function formFromRule(rule: TimeRule): RuleForm {
  return {
    name: rule.name,
    country: rule.country ?? "",
    level: ruleLevel(rule) ?? "",
    worksite_ids: [...(rule.worksite_ids ?? [])],
    scope_employee_id: rule.scope_employee_id ?? "",
    start_date: rule.start_date,
    end_date: rule.end_date ?? "",
    accommodation_start: hhmm(rule.accommodation_start),
    first_site_start: hhmm(rule.first_site_start),
    break_minutes: rule.break_minutes === null || rule.break_minutes === undefined ? "" : String(rule.break_minutes),
    last_site_end: hhmm(rule.last_site_end),
    accommodation_end: hhmm(rule.accommodation_end),
    standard_hours_change_minutes:
      rule.standard_hours_change_minutes ? String(rule.standard_hours_change_minutes) : "",
    notes: rule.notes ?? "",
  };
}

/** Problems that stop a save, by field ("" when none). */
export function formErrors(form: RuleForm): Partial<Record<keyof RuleForm, string>> {
  const errors: Partial<Record<keyof RuleForm, string>> = {};
  if (!form.name.trim()) errors.name = "Give the rule a name.";
  if (!form.level) errors.level = "Choose the level.";
  if (!form.start_date) errors.start_date = "Choose the date it takes effect.";
  if (form.end_date && form.start_date && form.end_date < form.start_date)
    errors.end_date = "The end date is before the start date.";
  if (form.level === "COMPANY_DEFAULT") {
    if (form.end_date) errors.end_date = "The company default has no end date. A rule with one is a season.";
    for (const f of TIME_FIELDS) if (!form[f.key]) errors[f.key] = "The company default sets all five times.";
  }
  if (form.level === "COMPANY_SEASON" && !form.end_date) errors.end_date = "A season needs an end date.";
  if (form.level === "WORKSITES" && form.worksite_ids.length === 0) errors.worksite_ids = "Choose at least one worksite.";
  if (form.level === "EMPLOYEE" && !form.scope_employee_id) errors.scope_employee_id = "Choose the employee.";
  const brk = form.break_minutes.trim();
  if (brk && (!/^\d+$/.test(brk) || Number(brk) > 600)) errors.break_minutes = "Minutes, 0 to 600.";
  if (form.standard_hours_change_minutes.trim() && !/^-?\d+$/.test(form.standard_hours_change_minutes.trim()))
    errors.standard_hours_change_minutes = "Whole minutes, e.g. -120.";
  return errors;
}

const num = (v: string) => (v.trim() === "" ? null : Number(v));
const txt = (v: string) => (v.trim() === "" ? null : v.trim());

function values(form: RuleForm): Record<string, unknown> {
  return {
    name: form.name.trim(),
    country: txt(form.country),
    end_date: txt(form.end_date),
    accommodation_start: txt(form.accommodation_start),
    first_site_start: txt(form.first_site_start),
    break_minutes: num(form.break_minutes),
    last_site_end: txt(form.last_site_end),
    accommodation_end: txt(form.accommodation_end),
    standard_hours_change_minutes: num(form.standard_hours_change_minutes),
    notes: txt(form.notes),
  };
}

export function createPayload(form: RuleForm): Record<string, unknown> {
  return {
    ...values(form),
    level: form.level,
    start_date: form.start_date,
    worksite_ids: form.level === "WORKSITES" ? form.worksite_ids : [],
    scope_employee_id: form.level === "EMPLOYEE" ? form.scope_employee_id : null,
  };
}

/** Only what changed; a cleared time, end date or note is sent as null (DEC-71: an edit can
 *  clear a field). ``effectiveFrom`` after the start splits the rule on the server. */
export function updatePayload(rule: TimeRule, form: RuleForm, effectiveFrom: string): Record<string, unknown> {
  const before = values(formFromRule(rule));
  const after = values(form);
  const out: Record<string, unknown> = { version: rule.version };
  for (const [k, v] of Object.entries(after)) if (before[k] !== v) out[k] = v;
  if (form.start_date !== rule.start_date && !(effectiveFrom && effectiveFrom > rule.start_date))
    out.start_date = form.start_date;
  if (form.level === "WORKSITES") {
    const a = [...(rule.worksite_ids ?? [])].sort().join(",");
    const b = [...form.worksite_ids].sort().join(",");
    if (a !== b) out.worksite_ids = form.worksite_ids;
  }
  if (form.level === "EMPLOYEE" && form.scope_employee_id !== (rule.scope_employee_id ?? ""))
    out.scope_employee_id = form.scope_employee_id;
  if (effectiveFrom && effectiveFrom > rule.start_date) out.effective_from = effectiveFrom;
  return out;
}

/** The change date the edit form starts with: today, or the start of a rule that hasn't
 *  started yet. */
export function defaultEffectiveFrom(rule: Pick<TimeRule, "start_date">, today: string): string {
  return rule.start_date > today ? rule.start_date : today;
}

export function timeCell(rule: TimeRule, key: TimeKey): string {
  const v = rule[key];
  if (v === null || v === undefined || v === "") return "";
  return key === "break_minutes" ? `${v}m` : String(v).slice(0, 5);
}
