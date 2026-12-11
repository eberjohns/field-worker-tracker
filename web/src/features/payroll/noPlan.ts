/**
 * A worker with no scheduled work in the payroll month (client feedback, 10 Dec 2026).
 *
 * The rule doesn't change: a worker is paid the monthly salary, less the planned hours they
 * missed (DEC-30, DEC-75) and approved unpaid leave, plus approved overtime. With no plan
 * there are no planned hours to miss, so the gross is the monthly salary. The payroll screen
 * says so under Gross Pay, and the draft issue NO_SCHEDULED_WORK lists who it applies to.
 *
 * Same test as the server's issue: role WORKER and no scheduled hours. A record without a
 * salary structure shows no pay at all, so it gets no line either.
 */
export interface NoPlanRecord {
  employee_role?: string | null;
  role?: string | null;
  scheduled_hours?: number | string | null;
  missing_salary_structure?: boolean | null;
}

export function hasNoScheduledWork(r: NoPlanRecord): boolean {
  const role = (r.employee_role || r.role || "WORKER").toUpperCase();
  if (role !== "WORKER" || r.missing_salary_structure === true) return false;
  return !(Number(r.scheduled_hours ?? 0) > 0);
}

/** The one line under Gross Pay. */
export const NO_PLAN_LINE = "No scheduled work: monthly salary";

/** The longer explanation, for hover text and the record's breakdown. */
export const NO_PLAN_EXPLANATION =
  "No scheduled work this month, so no planned hours could be missed: the gross is the monthly " +
  "salary, plus approved overtime, less approved unpaid leave.";
