/**
 * Maps GET /api/v1/dashboard/summary (backend `DashboardSummaryResponse`) to the values the
 * Dashboard cards show. The cards used to read field names the API never returned
 * (`pending_visits.total_open`, `live.*`, `late_arrivals.count`, `overtime.total_ot_hours`),
 * so they always showed 0. Keep this the only place that knows the API field names.
 */

export interface DashboardSummaryApi {
  today_date?: string;
  attendance?: {
    present?: number;
    partial?: number;
    absent?: number;
    not_started?: number;
    total_scheduled?: number;
  };
  live_workers?: {
    active?: number;
    no_recent_signal?: number;
    location_disabled?: number;
    not_scheduled?: number;
    total?: number;
  };
  pending_visits_count?: number;
  pending_visits_escalated_count?: number;
  late_arrivals_count?: number;
  overtime_hours_today?: number;
  open_alerts_count?: number;
  expiring_documents_count?: number;
  pending_approvals_count?: number;
  unassigned_worksites_count?: number | null;
  payroll_draft_reminders?: { country: string; period_start: string; period_end: string }[] | null;
  system_problems?: SystemProblemApi[] | null;
}

/** Admin only (owner, 16 Dec 2026; audit REL-2/3): failed or late jobs and backups, a stopped job runner. */
export interface SystemProblemApi {
  kind: string;
  message: string;
  job_name?: string | null;
  at?: string | null;
  at_label?: string | null;
}

/** One problem as a line: the message, then e.g. "Last failure: 16 Dec 2026, 17:41." */
export function systemProblemText(p: SystemProblemApi, formatAt: (iso: string) => string): string {
  return p.at && p.at_label ? `${p.message} ${p.at_label}: ${formatAt(p.at)}.` : p.message;
}

export interface DashboardCards {
  attendance: { present: number; partial: number; absent: number; notStarted: number; totalScheduled: number };
  live: { active: number; noRecentSignal: number; locationDisabled: number; notScheduled: number; total: number };
  pendingVisits: { open: number; escalated: number };
  lateArrivals: number;
  overtimeHours: number;
  openAlerts: number;
  expiringDocuments: number;
  pendingApprovals: number;
  unassignedWorksites: number;
  /** Admin only: months whose payroll draft hasn't been created yet (H6: drafts are manual). */
  payrollDraftReminders: { country: string; periodStart: string; periodEnd: string }[];
  /** Admin only: what needs attention in the timed jobs and backups; empty when all is well. */
  systemProblems: SystemProblemApi[];
}

const n = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);

export function mapDashboardSummary(api: DashboardSummaryApi | null | undefined): DashboardCards {
  const a = api ?? {};
  return {
    attendance: {
      present: n(a.attendance?.present),
      partial: n(a.attendance?.partial),
      absent: n(a.attendance?.absent),
      notStarted: n(a.attendance?.not_started),
      totalScheduled: n(a.attendance?.total_scheduled),
    },
    live: {
      active: n(a.live_workers?.active),
      noRecentSignal: n(a.live_workers?.no_recent_signal),
      locationDisabled: n(a.live_workers?.location_disabled),
      notScheduled: n(a.live_workers?.not_scheduled),
      total: n(a.live_workers?.total),
    },
    pendingVisits: { open: n(a.pending_visits_count), escalated: n(a.pending_visits_escalated_count) },
    lateArrivals: n(a.late_arrivals_count),
    overtimeHours: n(a.overtime_hours_today),
    openAlerts: n(a.open_alerts_count),
    expiringDocuments: n(a.expiring_documents_count),
    pendingApprovals: n(a.pending_approvals_count),
    unassignedWorksites: n(a.unassigned_worksites_count),
    payrollDraftReminders: (a.payroll_draft_reminders ?? []).map((r) => ({
      country: r.country,
      periodStart: r.period_start,
      periodEnd: r.period_end,
    })),
    systemProblems: a.system_problems ?? [],
  };
}
