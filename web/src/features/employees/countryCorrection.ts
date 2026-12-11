/**
 * Correcting a country entered by mistake (DEC-87, owner 11 Dec 2026). Not a move: every day,
 * past and future, reads the corrected country, so it is allowed only while the worker has no
 * attendance days, phone events, approved payroll or move. Pure helpers for
 * CountryCorrectionDialog and the Profile (tested in countryCorrection.test.ts).
 */
import { countryLabel } from "../countries";

/** GET /employees/{id}/country-correction */
export interface CountryCorrectionCheck {
  allowed: boolean;
  current_country: string;
  message?: string | null;
  blockers: { code: string; message: string }[];
  salary_rows: number;
  drafts_to_rerun: DraftToRerun[];
}

export interface DraftToRerun {
  run_id: string;
  country: string;
  period_start: string;
  period_end: string;
  run_no: number;
  change: "LEAVES" | "JOINS";
}

export interface CountryCorrectionDraft {
  country: string;
  reason: string;
  salaryConfirmed: boolean;
}

export type CountryCorrectionErrors = Partial<Record<keyof CountryCorrectionDraft, string>>;

export const emptyCountryCorrectionDraft = (): CountryCorrectionDraft => ({ country: "", reason: "", salaryConfirmed: false });

/** The salary checkbox is needed only when the worker has salary rows. */
export function checkCountryCorrectionDraft(
  draft: CountryCorrectionDraft,
  currentCountry: string,
  salaryRows: number,
): CountryCorrectionErrors {
  const errors: CountryCorrectionErrors = {};
  if (!draft.country) errors.country = "Choose the right country.";
  else if (draft.country === currentCountry) errors.country = `Already ${countryLabel(currentCountry)}.`;
  if (!draft.reason.trim()) errors.reason = "Give a reason.";
  if (salaryRows > 0 && !draft.salaryConfirmed) errors.salaryConfirmed = "Check the amounts, then confirm them.";
  return errors;
}

export function countryCorrectionBody(draft: CountryCorrectionDraft): { country: string; reason: string; salary_confirmed: boolean } {
  return { country: draft.country, reason: draft.reason.trim(), salary_confirmed: draft.salaryConfirmed };
}

/** "AE November 2026 (run 4): the worker leaves it". */
export function draftLabel(d: DraftToRerun): string {
  const [y, m] = d.period_start.split("-").map(Number);
  const month = new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
  return `${d.country} ${month} (run ${d.run_no}): ${d.change === "LEAVES" ? "the worker leaves it" : "the worker joins it"}`;
}

/** Why the Profile's "Correct the country…" button is off, in one short line. */
export function correctionUnavailableReason(check: CountryCorrectionCheck | null): string | null {
  if (!check || check.allowed) return null;
  const has = check.blockers.map((b) => b.message);
  const list = has.length === 1 ? has[0] : `${has.slice(0, -1).join(", ")} and ${has[has.length - 1]}`;
  return `Can't be corrected: has ${list}. Use Move to another country.`;
}
