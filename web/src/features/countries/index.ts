/**
 * The country list (DEC-73; Settings › Countries, DEC-96). Once signed in, the Shell loads it
 * from `GET /api/v1/countries` (`loadCountries`) before showing a page; until then, and if that
 * fails, it is the seed list in `countries.generated.ts` (tools/export_countries.py). Every
 * country picker, currency and map area on the web reads from here, through the functions
 * below: read them when rendering, never copy the list into a module constant.
 */
import { getJson } from "../../api/apiCache";
import { DEFAULT_COUNTRY, SEED_COUNTRIES, type CountryInfo } from "./countries.generated";

export { DEFAULT_COUNTRY, SEED_COUNTRIES, type CountryInfo };

let current: readonly CountryInfo[] = SEED_COUNTRIES;

/** Every known country, active or not (an inactive one still labels its old records). */
export function allCountries(): readonly CountryInfo[] {
  return current;
}

/** The countries in use: what pickers offer. */
export function activeCountries(): readonly CountryInfo[] {
  return current.filter((c) => c.active);
}

export function countryCodes(): string[] {
  return activeCountries().map((c) => c.code);
}

export function setCountries(list: readonly CountryInfo[]): void {
  if (list.length) current = list;
}

/** One row of `GET /api/v1/countries`. */
export interface CountryRow {
  code: string;
  name: string;
  short_name: string;
  currency_code: string;
  currency_symbol: string;
  time_zone: string;
  weekly_off_day: string;
  map_bounds: number[] | null;
  sort_order: number;
  is_active: boolean;
}

export function fromRow(r: CountryRow): CountryInfo {
  const b = r.map_bounds;
  return {
    code: r.code,
    name: r.name,
    shortName: r.short_name,
    timeZone: r.time_zone,
    currency: r.currency_code,
    defaultWeeklyOffDay: r.weekly_off_day,
    mapBounds: b && b.length === 4 ? [b[0], b[1], b[2], b[3]] : null,
    currencySymbol: r.currency_symbol || r.currency_code,
    active: r.is_active,
  };
}

/** Load the list from the server (after sign-in, and after a change in Settings › Countries). */
export async function loadCountries(): Promise<void> {
  const rows = await getJson<CountryRow[]>("/api/v1/countries");
  setCountries(rows.map(fromRow));
}

const norm = (code: string | null | undefined) => (code ?? "").trim().toUpperCase();

export function getCountry(code: string | null | undefined): CountryInfo | undefined {
  const n = norm(code);
  return current.find((c) => c.code === n);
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
  return activeCountries().map((c) => ({ value: c.code, label: labelStyle === "code" ? c.code : `${c.name} (${c.code})` }));
}

/** The country's IANA time zone ("Asia/Riyadh"); the default country's when unknown. */
export function timeZoneFor(code: string | null | undefined): string {
  return orDefault(code).timeZone;
}

/** The country's currency; the default country's when unknown. */
export function currencyFor(code: string | null | undefined): string {
  return orDefault(code).currency;
}

/**
 * How an amount in this currency is labelled: the symbol of the country that uses it
 * (Settings › Countries), else the code itself. "AED" stays "AED" until the Admin sets a symbol.
 */
export function symbolForCurrency(currency: string | null | undefined): string {
  const code = norm(currency);
  const c = current.find((x) => x.currency === code && x.currencySymbol);
  return c ? c.currencySymbol : code;
}

/** The country's currency symbol (the currency code unless the Admin set one). */
export function currencySymbolFor(code: string | null | undefined): string {
  const c = orDefault(code);
  return c.currencySymbol || c.currency;
}

export function mapBoundsFor(code: string | null | undefined): CountryInfo["mapBounds"] | undefined {
  return getCountry(code)?.mapBounds ?? undefined;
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
