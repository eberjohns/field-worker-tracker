/**
 * The central country list (DEC-73). The values come from the backend's
 * `fw/rules/countries.py` through `countries.generated.ts` (tools/export_countries.py); every
 * country picker, currency and map area on the web reads from here.
 */
import { COUNTRIES, DEFAULT_COUNTRY, type CountryInfo } from "./countries.generated";

export { COUNTRIES, DEFAULT_COUNTRY, type CountryInfo };

export const COUNTRY_CODES: readonly string[] = COUNTRIES.map((c) => c.code);

const norm = (code: string | null | undefined) => (code ?? "").trim().toUpperCase();

export function getCountry(code: string | null | undefined): CountryInfo | undefined {
  const n = norm(code);
  return COUNTRIES.find((c) => c.code === n);
}

function orDefault(code: string | null | undefined): CountryInfo {
  return getCountry(code) ?? (getCountry(DEFAULT_COUNTRY) as CountryInfo);
}

/** "United Arab Emirates (AE)"; the code itself when unknown. */
export function countryLabel(code: string | null | undefined): string {
  const c = getCountry(code);
  return c ? `${c.name} (${c.code})` : norm(code);
}

/** "UAE"; the code itself when unknown. */
export function countryShortName(code: string | null | undefined): string {
  return getCountry(code)?.shortName ?? norm(code);
}

/** Picker options: `{ value: "AE", label: "United Arab Emirates (AE)" }`. */
export function countryOptions(labelStyle: "long" | "code" = "long"): { value: string; label: string }[] {
  return COUNTRIES.map((c) => ({ value: c.code, label: labelStyle === "code" ? c.code : `${c.name} (${c.code})` }));
}

/** The country's IANA time zone ("Asia/Riyadh"); the default country's when unknown. */
export function timeZoneFor(code: string | null | undefined): string {
  return orDefault(code).timeZone;
}

/** The country's currency; the default country's when unknown. */
export function currencyFor(code: string | null | undefined): string {
  return orDefault(code).currency;
}

export function mapBoundsFor(code: string | null | undefined): CountryInfo["mapBounds"] | undefined {
  return getCountry(code)?.mapBounds;
}

/** True when both are known and differ (a missing one never warns). */
export function countriesDiffer(a: string | null | undefined, b: string | null | undefined): boolean {
  const na = norm(a);
  const nb = norm(b);
  return Boolean(na && nb && na !== nb);
}

/** The same text as the server's warning (`country_mismatch_message`). */
export function countryMismatchMessage(employeeCountry: string | null | undefined, siteCountry: string | null | undefined): string {
  const e = norm(employeeCountry);
  const s = norm(siteCountry);
  return `Country differs: the employee is ${e}, the worksite is ${s}. Their time zone, public holidays, time rules and pay follow ${e}.`;
}
