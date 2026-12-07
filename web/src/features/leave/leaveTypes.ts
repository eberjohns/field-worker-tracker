/** Leave types and which of them payroll pays (DEC-78, pending client confirmation, C6). */

export const LEAVE_TYPES = [
  { code: "ANNUAL", label: "Annual leave" },
  { code: "SICK", label: "Sick leave" },
  { code: "EMERGENCY", label: "Emergency leave" },
  { code: "UNPAID", label: "Unpaid leave" },
  { code: "OTHER", label: "Other leave" },
] as const;

export type LeaveTypeCode = (typeof LEAVE_TYPES)[number]["code"];

/** The server's defaults until the client confirms (seeded by migration 0039). */
export const DEFAULT_PAID_LEAVE_TYPES: LeaveTypeCode[] = ["ANNUAL", "SICK"];

const CODES = new Set<string>(LEAVE_TYPES.map((t) => t.code));

/** The `paid_leave_types` setting value as known codes, in the list's order; null when unset. */
export function parsePaidLeaveTypes(value: unknown): LeaveTypeCode[] | null {
  if (value === null || value === undefined) return null;
  const items = Array.isArray(value) ? value : [];
  const wanted = new Set(items.map((v) => String(v).trim().toUpperCase()).filter((v) => CODES.has(v)));
  return LEAVE_TYPES.map((t) => t.code).filter((c) => wanted.has(c));
}

/** The list with ``code`` paid or unpaid. */
export function withLeavePaid(list: LeaveTypeCode[], code: LeaveTypeCode, paid: boolean): LeaveTypeCode[] {
  const next = new Set(list);
  if (paid) next.add(code);
  else next.delete(code);
  return LEAVE_TYPES.map((t) => t.code).filter((c) => next.has(c));
}
