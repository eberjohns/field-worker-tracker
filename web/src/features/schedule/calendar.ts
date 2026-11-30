/**
 * Worksite schedule calendar (Batch 10 C): the day status rule and the Job Items filter.
 *
 * The server sends per-day and per-item figures with statuses for all items. When the user
 * unticks items, the page recomputes each day's status and the four cards from the per-item
 * figures with the same rule as the backend (fw.rules.scheduling.day_status), so no new
 * request is needed.
 */
import type { components } from "../../api/schema";

export type CalendarResponse = components["schemas"]["WorksiteCalendarResponse"];
export type CalendarDay = components["schemas"]["CalendarDay"];
export type CalendarItemDay = components["schemas"]["CalendarItemDay"];
export type CalendarItem = components["schemas"]["CalendarItem"];

export type DayStatus = "NOT_APPLICABLE" | "GAP" | "PARTLY_COVERED" | "COVERED" | "DONE";

export const STATUS_ORDER: readonly DayStatus[] = ["DONE", "COVERED", "PARTLY_COVERED", "GAP", "NOT_APPLICABLE"];

export const STATUS_LABEL: Record<DayStatus, string> = {
  DONE: "Done",
  COVERED: "Covered",
  PARTLY_COVERED: "Partly covered",
  GAP: "Gap",
  NOT_APPLICABLE: "Not applicable",
};

const EPS = 0.005;

/**
 * Mirror of fw.rules.scheduling.day_status: nothing required → not applicable; a past day with
 * approved attendance → done when it reaches the requirement, else partly covered; otherwise by
 * planned hours (none → gap, less → partly covered, enough → covered).
 */
export function dayStatus(day: string, today: string, required: number, planned: number, attended: number): DayStatus {
  if (required <= EPS) return "NOT_APPLICABLE";
  if (day < today && attended > EPS) return attended + EPS >= required ? "DONE" : "PARTLY_COVERED";
  if (planned <= EPS) return "GAP";
  if (planned + EPS < required) return "PARTLY_COVERED";
  return "COVERED";
}

export interface DayView {
  date: string;
  status: DayStatus;
  required: number;
  planned: number;
  attended: number;
  dueMarker: boolean;
  items: CalendarItemDay[];
}

export interface PeriodTotals {
  required: number;
  planned: number;
  gapDays: number;
  done: number;
}

const num = (v: string | number | null | undefined): number => Number(v ?? 0) || 0;

/**
 * A day seen through the Job Items filter. `selected` null means all items: then hours
 * attended with nothing planned that day count too (they belong to no item).
 */
export function filterDay(day: CalendarDay, today: string, selected: ReadonlySet<string> | null): DayView {
  const items = selected === null ? day.items : day.items.filter((i) => selected.has(i.job_item_id));
  let required = 0;
  let planned = 0;
  let attended = selected === null ? num(day.unassigned_attended_hours) : 0;
  let dueMarker = false;
  for (const i of items) {
    required += num(i.required_hours);
    planned += num(i.planned_hours);
    attended += num(i.attended_hours);
    dueMarker = dueMarker || (i.due_windows?.length ?? 0) > 0;
  }
  return {
    date: day.date,
    status: dayStatus(day.date, today, required, planned, attended),
    required,
    planned,
    attended,
    dueMarker,
    items,
  };
}

/** The four cards for the days in view. "Done" is approved attended hours. */
export function periodTotals(days: readonly DayView[]): PeriodTotals {
  return days.reduce<PeriodTotals>(
    (t, d) => ({
      required: t.required + d.required,
      planned: t.planned + d.planned,
      gapDays: t.gapDays + (d.status === "GAP" ? 1 : 0),
      done: t.done + d.attended,
    }),
    { required: 0, planned: 0, gapDays: 0, done: 0 },
  );
}

// ---- dates (ISO strings, no time zones) ----

const pad = (n: number) => String(n).padStart(2, "0");

export function isoDate(d: Date): string {
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

export function parseIso(s: string): Date {
  const [y, m, d] = s.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

export function addDays(s: string, n: number): string {
  const d = parseIso(s);
  d.setUTCDate(d.getUTCDate() + n);
  return isoDate(d);
}

/** Monday of the week that holds `s`. */
export function mondayOf(s: string): string {
  const wd = (parseIso(s).getUTCDay() + 6) % 7; // Mon = 0
  return addDays(s, -wd);
}

/** "2026-05" → first and last day of that month. */
export function monthRange(month: string): { from: string; to: string } {
  const [y, m] = month.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { from: `${month}-01`, to: `${month}-${pad(last)}` };
}

export function shiftMonth(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + n, 1));
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}`;
}

/** Mon–Sun rows covering the month; days of other months are marked `inMonth: false`. */
export function monthGrid(month: string): { date: string; inMonth: boolean }[][] {
  const { from, to } = monthRange(month);
  const weeks: { date: string; inMonth: boolean }[][] = [];
  let d = mondayOf(from);
  while (d <= to) {
    const week = [];
    for (let i = 0; i < 7; i += 1) {
      week.push({ date: d, inMonth: d >= from && d <= to });
      d = addDays(d, 1);
    }
    weeks.push(week);
  }
  return weeks;
}

/** The seven days from `monday`. */
export function weekDays(monday: string): string[] {
  return Array.from({ length: 7 }, (_, i) => addDays(monday, i));
}

/** Hours for display: "176 h", "7.5 h". */
export function fmtH(h: number): string {
  const r = Math.round(h * 10) / 10;
  return `${Number.isInteger(r) ? r.toFixed(0) : r.toFixed(1)} h`;
}
