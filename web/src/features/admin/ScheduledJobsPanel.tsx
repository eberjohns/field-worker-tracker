// Settings > System (Admin): the timed jobs (day close, pending visits, roster fill, profile
// changes, alerts, retention, archive). When each last ran, what is still due, and a
// "Run due jobs now" button. On single-process hosting (Render) the API runs them and catches
// up when it wakes; elsewhere the worker container does (runbook 09).

import React, { useState } from "react";
import { Clock3, Play } from "lucide-react";
import { markAllStale, useApi } from "../../api/apiCache";
import { AlertBanner, Badge, Button, Skeleton, useToast } from "../../ui";

interface ScheduledJob {
  job_name: string;
  due: boolean;
  pending_days: string[];
  last_started_at: string | null;
  last_success_at: string | null;
  last_covered_date: string | null;
  last_failure_at: string | null;
  last_error: string | null;
  success_count: number;
}

interface ScheduledJobsResponse {
  runs_in_api: boolean;
  deployment_country: string;
  jobs: ScheduledJob[];
}

const LABELS: Record<string, string> = {
  profile_changes: "Future-dated profile changes",
  watchdogs: "No-activity and silent-phone alerts",
  roster_materialise: "Base Planner roster fill",
  document_expiry: "Document expiry alerts",
  retention_purge: "Retention clean-up",
  yearly_archive: "Yearly archive",
  backup: "Backup (database and files; run by the backup container)",
};

function label(name: string): string {
  if (name.startsWith("day_close_")) return `Day close (${name.slice(10)})`;
  if (name.startsWith("pending_visits_")) return `Pending visits (${name.slice(15)})`;
  return LABELS[name] ?? name;
}

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : "Never";
}

export const ScheduledJobsPanel: React.FC = () => {
  const toast = useToast();
  const { data, isLoading, error, refetch } = useApi<ScheduledJobsResponse>("/api/v1/scheduled-jobs", {
    staleTime: 0,
  });
  const [running, setRunning] = useState(false);

  const runDue = async () => {
    setRunning(true);
    try {
      const token = localStorage.getItem("fwt_token");
      const res = await fetch("/api/v1/scheduled-jobs/run-due", {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.message || "Could not run the due jobs.");
      const count = Object.keys(body.ran ?? {}).length;
      toast.success(count ? `Ran ${count} due job${count === 1 ? "" : "s"}.` : "Nothing was due.");
      markAllStale();
      await refetch();
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : "Could not run the due jobs.");
    } finally {
      setRunning(false);
    }
  };

  const dueCount = data?.jobs.filter((j) => j.due).length ?? 0;

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <Clock3 className="h-5 w-5 text-indigo-600 mt-0.5" />
          <div>
            <h2 className="text-base font-semibold text-slate-900">Scheduled jobs</h2>
            <p className="text-xs text-slate-500">
              {data?.runs_in_api
                ? "This server runs them itself and catches up on missed days when it starts or wakes."
                : "The worker process runs them every minute; a missed day is caught up on its next start."}{" "}
              Only one runner works at a time.
            </p>
          </div>
        </div>
        <Button onClick={runDue} disabled={running || isLoading} size="sm">
          <Play className="h-4 w-4" />
          {running ? "Running…" : "Run due jobs now"}
        </Button>
      </div>

      {error && <AlertBanner tone="error">Could not load the scheduled jobs.</AlertBanner>}
      {data && dueCount > 0 && (
        <AlertBanner tone="warning">
          {dueCount} job{dueCount === 1 ? " is" : "s are"} due. They run within a minute when a runner is up.
        </AlertBanner>
      )}

      {isLoading || !data ? (
        <Skeleton className="h-40 w-full" />
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-slate-500 border-b border-slate-200">
              <th className="py-2 pr-4 font-medium">Job</th>
              <th className="py-2 pr-4 font-medium">Last success</th>
              <th className="py-2 pr-4 font-medium">Last day done</th>
              <th className="py-2 font-medium">State</th>
            </tr>
          </thead>
          <tbody>
            {data.jobs.map((j) => (
              <tr key={j.job_name} className="border-b border-slate-100 last:border-b-0 align-top">
                <td className="py-2 pr-4 text-slate-800">{label(j.job_name)}</td>
                <td className="py-2 pr-4 text-slate-600 tabular-nums">{when(j.last_success_at)}</td>
                <td className="py-2 pr-4 text-slate-600 tabular-nums">{j.last_covered_date ?? "—"}</td>
                <td className="py-2">
                  {j.last_error && j.last_failure_at && (!j.last_success_at || j.last_failure_at > j.last_success_at) ? (
                    <Badge tone="danger">Failed {when(j.last_failure_at)}</Badge>
                  ) : j.due ? (
                    <Badge tone="warning">
                      Due{j.pending_days.length > 1 ? ` (${j.pending_days.length} days)` : ""}
                    </Badge>
                  ) : (
                    <Badge tone="success">Up to date</Badge>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
};
