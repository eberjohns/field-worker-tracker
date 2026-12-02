// The dashboard's Document expiry section shows the same list as the Documents page
// (GET /documents/expiring?due_only=true): expired first, in red (owner, 1 Dec 2026).

import { PREVIEW_SIZE } from "./actionSections";

export interface DueDocument {
  document_id: string;
  employee_name: string;
  tally_id: string | null;
  document_type: string;
  expiry_date: string;
  days_remaining: number;
  status: "OK" | "EXPIRING" | "EXPIRED";
}

export interface DueDocumentRow {
  id: string;
  primary: string;
  secondary: string;
  expired: boolean;
  when: string;
}

/** Expired first (the oldest expiry first), then the soonest to expire; the first ``n``. */
export function dueDocumentRows(items: DueDocument[], n = PREVIEW_SIZE): DueDocumentRow[] {
  return items
    .filter((d) => d.status !== "OK")
    .sort((a, b) => a.days_remaining - b.days_remaining)
    .slice(0, n)
    .map((d) => {
      const expired = d.days_remaining < 0;
      return {
        id: d.document_id,
        primary: `${d.employee_name}${d.tally_id ? ` (${d.tally_id})` : ""} · ${d.document_type.replace(/_/g, " ")}`,
        secondary: `Expiry: ${d.expiry_date}`,
        expired,
        when: expired ? `Expired ${Math.abs(d.days_remaining)}d ago` : d.days_remaining === 0 ? "Expires today" : `${d.days_remaining}d left`,
      };
    });
}
