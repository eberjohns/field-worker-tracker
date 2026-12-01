// The five planned points of a calculation with where each came from (owner, 1 Dec 2026): a
// time rule (its name and scope), the company default settings, or, for the break, the crew
// break in the salary structure. Calculations made before v1.44.0 have no sources.

export interface PlannedSource {
  kind: "TIME_RULE" | "COMPANY_DEFAULT" | "SALARY_STRUCTURE" | string;
  label: string;
  rule_id?: string;
  scope_type?: string;
}

export interface PlannedRow {
  key: string;
  label: string;
  value: string;
  source: PlannedSource | null;
}

interface CalcLike {
  planned_accommodation_departure?: string | null;
  planned_first_site_start?: string | null;
  planned_break_minutes?: number | null;
  planned_last_site_end?: string | null;
  planned_accommodation_return?: string | null;
  inputs_snapshot?: Record<string, unknown> | null;
}

const hhmm = (t: string | null | undefined) => (t ? t.slice(0, 5) : "-");

const SCOPE_NAMES: Record<string, string> = {
  COMPANY: "company",
  DRIVERS: "drivers",
  TEAM: "crew",
  EMPLOYEE: "this worker",
};

/** "Ramadan 2027 (company rule)", "Company default settings", "Salary structure (crew break)". */
export function sourceText(source: PlannedSource | null): string {
  if (!source) return "Not recorded (calculated before v1.44.0)";
  if (source.kind === "TIME_RULE") {
    const scope = source.scope_type ? SCOPE_NAMES[source.scope_type] ?? source.scope_type.toLowerCase() : "";
    return scope ? `${source.label} (${scope} rule)` : source.label;
  }
  return source.label;
}

export function plannedRows(calc: CalcLike | null | undefined): PlannedRow[] {
  if (!calc) return [];
  const snap = calc.inputs_snapshot ?? {};
  const sources = (snap.planned_sources ?? {}) as Record<string, PlannedSource>;
  const hasAcc = (snap.has_accommodation as boolean | undefined) ?? true;
  const rows: PlannedRow[] = [];
  if (hasAcc)
    rows.push({ key: "accommodation_start", label: "Leave accommodation", value: hhmm(calc.planned_accommodation_departure), source: sources.accommodation_start ?? null });
  rows.push({ key: "first_site_start", label: "First site start", value: hhmm(calc.planned_first_site_start), source: sources.first_site_start ?? null });
  rows.push({ key: "break_minutes", label: "Break", value: `${calc.planned_break_minutes ?? 0} min`, source: sources.break_minutes ?? null });
  rows.push({ key: "last_site_end", label: "Last site end", value: hhmm(calc.planned_last_site_end), source: sources.last_site_end ?? null });
  if (hasAcc)
    rows.push({ key: "accommodation_end", label: "Back at accommodation", value: hhmm(calc.planned_accommodation_return), source: sources.accommodation_end ?? null });
  return rows;
}
