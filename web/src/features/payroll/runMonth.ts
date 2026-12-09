/** Payroll runs are one calendar month per country (DEC-79, owner 9 Dec 2026). */
import { dates } from "../../ui";

export interface RunSummary {
  country: string;
  period_start: string;
  period_end: string;
  run_no: number;
  status: string;
}

export type MonthRunState =
  | { kind: "NONE" }
  | { kind: "DRAFT"; runNo: number }
  | { kind: "APPROVED"; runNo: number }
  | { kind: "OVERLAP"; runNo: number; period: string; status: string };

/** What generating a month would meet, from the runs already listed (the server decides; this
 * only tells the Admin before they press Generate). Cancelled runs don't count. */
export function monthRunState(runs: readonly RunSummary[], country: string, ym: dates.YearMonth): MonthRunState {
  const { start, end } = dates.monthPeriod(ym);
  const live = runs.filter((r) => r.country === country && r.status !== "CANCELLED");
  const sameMonth = live
    .filter((r) => r.period_start === start && r.period_end === end)
    .sort((a, b) => b.run_no - a.run_no);
  const approved = sameMonth.find((r) => r.status === "APPROVED");
  if (approved) return { kind: "APPROVED", runNo: approved.run_no };
  const other = live.find(
    (r) => !(r.period_start === start && r.period_end === end) && r.period_start <= end && r.period_end >= start,
  );
  if (other) {
    return { kind: "OVERLAP", runNo: other.run_no, period: `${other.period_start} to ${other.period_end}`, status: other.status };
  }
  if (sameMonth.length) return { kind: "DRAFT", runNo: sameMonth[0].run_no };
  return { kind: "NONE" };
}
