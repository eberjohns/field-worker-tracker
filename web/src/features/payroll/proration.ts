/**
 * Joiners and leavers (DEC-90, owner answer O11, 16 Dec 2026).
 *
 * A worker who joins or leaves in the month is paid for the calendar days employed, from the
 * join date up to the last working day: the fixed monthly pay (basic and every fixed allowance)
 * and the employer provisions are prorated, amount / days in the month x days employed. The
 * draft's snapshot carries the days (`snapshot.employment`), and the draft issues list each
 * joiner and leaver as an information line (JOINED_IN_MONTH, LEFT_IN_MONTH).
 */
export interface ProratedRecord {
  snapshot?: {
    employment?: { days_employed?: number; days_in_month?: number } | null;
  } | null;
}

/** True when the record pays fewer days than the month has. */
export function isProrated(r: ProratedRecord): boolean {
  const e = r.snapshot?.employment;
  if (!e || e.days_employed == null || e.days_in_month == null) return false;
  return e.days_employed < e.days_in_month;
}

export interface JoinersLeaversCounts {
  joined_in_month_count?: number;
  left_in_month_count?: number;
}

/** Joiners plus leavers (a worker who joined and left in the month counts once, as a leaver). */
export function joinersLeaversCount(c: JoinersLeaversCounts): number {
  return (c.joined_in_month_count ?? 0) + (c.left_in_month_count ?? 0);
}
