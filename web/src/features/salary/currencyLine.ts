import { currencyForCountry } from "../format/money";

/** The one line above the salary table that says what currency the amounts are in (owner,
 *  2 Dec 2026: no Currency column). Mixed countries: each currency with its country, and
 *  `mixed` so the rows can show their country. */
export function currencyLine(countries: (string | null | undefined)[]): { text: string; mixed: boolean } {
  const byCurrency = new Map<string, Set<string>>();
  for (const c of countries) {
    const country = (c ?? "").toUpperCase();
    const cur = currencyForCountry(country);
    if (!byCurrency.has(cur)) byCurrency.set(cur, new Set());
    if (country) byCurrency.get(cur)?.add(country);
  }
  if (byCurrency.size === 0) return { text: "", mixed: false };
  if (byCurrency.size === 1) return { text: `All amounts in ${[...byCurrency.keys()][0]}`, mixed: false };
  const parts = [...byCurrency.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([cur, cs]) => `${cur} for ${[...cs].sort().join(", ")} rows`);
  return { text: `Amounts in ${parts.join(" and ")}`, mixed: true };
}
