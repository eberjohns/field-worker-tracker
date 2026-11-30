/**
 * Public holidays page (Batch 10 C): one row per holiday date from the API, shown as holidays.
 * Consecutive days with the same name (and moon-sighting flag) are one holiday: "20–22 Mar".
 */
export interface HolidayRow {
  id: string;
  holiday_date: string;
  name: string;
  country: string;
  is_tentative?: boolean;
}

export interface HolidayGroup {
  ids: string[];
  name: string;
  from: string;
  to: string;
  days: number;
  isTentative: boolean;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function nextDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + 1));
  return dt.toISOString().slice(0, 10);
}

/** Group consecutive days of the same holiday. Input in any order; output by first day. */
export function groupHolidays(rows: readonly HolidayRow[]): HolidayGroup[] {
  const sorted = [...rows].sort((a, b) => a.holiday_date.localeCompare(b.holiday_date));
  const groups: HolidayGroup[] = [];
  for (const r of sorted) {
    const last = groups.at(-1);
    const tentative = !!r.is_tentative;
    if (last && last.name === r.name && last.isTentative === tentative && nextDay(last.to) === r.holiday_date) {
      last.ids.push(r.id);
      last.to = r.holiday_date;
      last.days += 1;
    } else {
      groups.push({ ids: [r.id], name: r.name, from: r.holiday_date, to: r.holiday_date, days: 1, isTentative: tentative });
    }
  }
  return groups;
}

const dayMonth = (iso: string) => ({ d: Number(iso.slice(8)), m: MONTHS[Number(iso.slice(5, 7)) - 1] });

/** "1 Jan", "20–22 Mar", "30 Mar – 1 Apr". */
export function formatRange(from: string, to: string): string {
  const a = dayMonth(from);
  if (from === to) return `${a.d} ${a.m}`;
  const b = dayMonth(to);
  return a.m === b.m && from.slice(0, 4) === to.slice(0, 4) ? `${a.d}–${b.d} ${a.m}` : `${a.d} ${a.m} – ${b.d} ${b.m}`;
}

/** The holiday that a date belongs to, if any. */
export function groupOn(groups: readonly HolidayGroup[], iso: string): HolidayGroup | undefined {
  return groups.find((g) => g.from <= iso && iso <= g.to);
}

/** Total holiday days (each date counts once). */
export function totalDays(groups: readonly HolidayGroup[]): number {
  return groups.reduce((n, g) => n + g.days, 0);
}
