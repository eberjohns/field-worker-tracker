// DOC-1 (pre-pilot audit): mirrors the server's purge rules so the dialog can explain them.
// The server checks them again; this only decides what the dialog shows.

/** Raw location data stays live for 13 months after the end of its year (DEC-38). */
export const LIVE_MONTHS_AFTER_YEAR_END = 13;

/** The first day a year's location data may be purged, as YYYY-MM-DD. */
export function purgeAllowedFrom(year: number): string {
  const monthIndex = 12 + LIVE_MONTHS_AFTER_YEAR_END; // months after 1 Jan of `year`
  const y = year + Math.floor(monthIndex / 12);
  const m = (monthIndex % 12) + 1;
  return `${y}-${String(m).padStart(2, "0")}-01`;
}

/** Whether `today` (YYYY-MM-DD) is on or after the day the year may be purged. */
export function canPurgeYear(year: number, today: string): boolean {
  return today >= purgeAllowedFrom(year);
}

/** The text the Admin must type to purge a year. */
export function purgeConfirmationText(year: number): string {
  return `PURGE ${year}`;
}

export function purgeConfirmed(year: number, typed: string): boolean {
  return typed.trim() === purgeConfirmationText(year);
}
