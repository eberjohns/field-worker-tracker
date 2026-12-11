/**
 * Moving a worker to another country (DEC-86, owner 11 Dec 2026): from the 1st of a month,
 * never in the past, with the salary in the new country's currency. Pure helpers for
 * CountryMoveDialog (tested in countryMove.test.ts).
 */
import { toIso } from "../../ui/dates";

export interface CountryMoveDraft {
  country: string;
  effectiveFrom: string;
  reason: string;
  basicSalary: number | null;
  specialAllowance: number | null;
  fixedOtAmount: number | null;
  bonus: number | null;
  telephoneAllowance: number | null;
  housingTransportAllowance: number | null;
  standardHours: number | null;
}

export type CountryMoveErrors = Partial<Record<keyof CountryMoveDraft, string>>;

export const emptyCountryMoveDraft = (): CountryMoveDraft => ({
  country: "",
  effectiveFrom: "",
  reason: "",
  basicSalary: null,
  specialAllowance: null,
  fixedOtAmount: null,
  bonus: null,
  telephoneAllowance: null,
  housingTransportAllowance: null,
  standardHours: 8,
});

/** Today's date in a time zone ("YYYY-MM-DD"): the worker's own day, not the viewer's. */
export function todayInZone(timeZone: string, now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(now);
  const get = (t: string) => Number(parts.find((p) => p.type === t)?.value);
  return toIso(get("year"), get("month"), get("day"));
}

/**
 * The dates a move may start: the 1st of the current month only when today is the 1st, then
 * the 1st of each following month (``count`` choices). ``today`` is the worker's site date.
 */
export function moveDateOptions(today: string, count = 12): { value: string; label: string }[] {
  const [y, m, d] = today.split("-").map(Number);
  const out: { value: string; label: string }[] = [];
  let year = y;
  let month = d === 1 ? m : m + 1;
  while (out.length < count) {
    if (month > 12) {
      month = 1;
      year += 1;
    }
    const iso = toIso(year, month, 1);
    const label = new Date(Date.UTC(year, month - 1, 1)).toLocaleDateString("en-GB", {
      day: "numeric",
      month: "long",
      year: "numeric",
      timeZone: "UTC",
    });
    out.push({ value: iso, label: iso === today ? `${label} (today)` : label });
    month += 1;
  }
  return out;
}

export function checkCountryMoveDraft(draft: CountryMoveDraft, currentCountry: string | null | undefined): CountryMoveErrors {
  const e: CountryMoveErrors = {};
  if (!draft.country) e.country = "Choose the new country.";
  else if (draft.country === (currentCountry ?? "")) e.country = "The worker is already in this country.";
  if (!draft.effectiveFrom) e.effectiveFrom = "Choose the month the move starts.";
  if (!draft.reason.trim()) e.reason = "A reason is needed (it goes in the audit log).";
  else if (draft.reason.trim().length > 255) e.reason = "At most 255 characters.";
  if (draft.basicSalary === null) e.basicSalary = "The basic salary in the new currency is needed.";
  else if (draft.basicSalary < 0) e.basicSalary = "Can't be negative.";
  if (draft.standardHours === null || draft.standardHours < 1 || draft.standardHours > 24) {
    e.standardHours = "Between 1 and 24 hours.";
  }
  for (const k of ["specialAllowance", "fixedOtAmount", "bonus", "telephoneAllowance", "housingTransportAllowance"] as const) {
    const v = draft[k];
    if (v !== null && v < 0) e[k] = "Can't be negative.";
  }
  return e;
}

const money = (v: number | null) => (v ?? 0).toFixed(2);

/** The body of POST /employees/{id}/country-move. */
export function countryMoveBody(draft: CountryMoveDraft) {
  return {
    country: draft.country,
    effective_from: draft.effectiveFrom,
    reason: draft.reason.trim(),
    salary: {
      basic_salary: money(draft.basicSalary),
      special_allowance: money(draft.specialAllowance),
      fixed_ot_amount: money(draft.fixedOtAmount),
      bonus: money(draft.bonus),
      telephone_allowance: money(draft.telephoneAllowance),
      housing_transport_allowance: money(draft.housingTransportAllowance),
      standard_hours: String(draft.standardHours ?? 8),
    },
  };
}
