import React, { useState } from "react";
import { History, Info } from "lucide-react";

import { problemFromBody, useToast } from "../../ui";
import {
  DEFAULT_PAID_LEAVE_TYPES,
  LEAVE_TYPES,
  parsePaidLeaveTypes,
  withLeavePaid,
  type LeaveTypeCode,
} from "./leaveTypes";

interface PaidLeaveSetting {
  country: string | null;
  value: unknown;
  effective_from: string;
  effective_to?: string | null;
}

interface Props {
  /** The resolved `paid_leave_types` setting for the country and date in view, if any. */
  setting: PaidLeaveSetting | undefined;
  /** "ALL" edits the global value; a country code edits that country's value. */
  countryFilter: string;
  asOfDate: string;
  token: string | null;
  onSaved: () => Promise<void> | void;
  onHistory: (key: string, country: string | null) => void;
}

const NOTES: Partial<Record<LeaveTypeCode, string>> = {
  SICK: "How sick leave is paid over a year (full, half, unpaid after a number of days) is still to be confirmed with the client (C6).",
  EMERGENCY: "Paid or unpaid is still to be confirmed with the client (C6).",
};

/** Settings › Leave Types (Admin only, DEC-78): which leave types payroll pays. */
export const LeaveTypesPanel: React.FC<Props> = ({ setting, countryFilter, asOfDate, token, onSaved, onHistory }) => {
  const toast = useToast();
  const [saving, setSaving] = useState<LeaveTypeCode | null>(null);
  const [error, setError] = useState<string | null>(null);

  const stored = parsePaidLeaveTypes(setting?.value);
  const paid = stored ?? DEFAULT_PAID_LEAVE_TYPES;
  const country = countryFilter !== "ALL" ? countryFilter : null;

  const setPaid = async (code: LeaveTypeCode, isPaid: boolean) => {
    if (paid.includes(code) === isPaid) return;
    setSaving(code);
    setError(null);
    try {
      const res = await fetch("/api/v1/settings/paid_leave_types", {
        method: "PUT",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          value: withLeavePaid(paid, code, isPaid),
          country,
          effective_from: asOfDate || new Date().toISOString().split("T")[0],
          unit: "list",
        }),
      });
      if (res.ok) {
        toast.success(`${LEAVE_TYPES.find((t) => t.code === code)?.label} is now ${isPaid ? "paid" : "unpaid"}.`);
        await onSaved();
      } else {
        const body = await res.json().catch(() => ({}));
        setError(problemFromBody(null, body, "Failed to update the leave types.").message);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update the leave types.");
    } finally {
      setSaving(null);
    }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4 max-w-3xl">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-slate-900">Leave types: paid or unpaid</h3>
          <p className="text-xs text-slate-500">
            Payroll pays approved leave of a paid type. Approved leave of an unpaid type is deducted as missed hours
            (basic salary / 208 per hour). The change applies from{" "}
            <span className="font-semibold">{asOfDate}</span> to {country ? country : "every country without its own value"};
            drafts pick it up when they are recalculated, approved payrolls never change.
          </p>
        </div>
        <button
          type="button"
          onClick={() => onHistory("paid_leave_types", country)}
          className="px-2 py-1 text-xs text-indigo-600 hover:bg-indigo-50 rounded transition inline-flex items-center gap-1"
        >
          <History className="w-3.5 h-3.5" />
          History
        </button>
      </div>

      <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-xs text-amber-800 flex items-start gap-2">
        <Info className="w-4 h-4 flex-shrink-0 text-amber-600 mt-0.5" />
        <span>
          <span className="font-semibold">Pending client confirmation (DEC-78, C6).</span> Defaults: annual and sick leave
          paid; emergency, unpaid and other leave unpaid.
          {stored === null && " No value is saved for this country and date yet, so the defaults apply."}
          {setting && (
            <>
              {" "}
              In force from {setting.effective_from}
              {setting.country ? ` (${setting.country})` : " (all countries)"}.
            </>
          )}
        </span>
      </div>

      {error && <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">{error}</div>}

      <table className="w-full text-left text-sm text-slate-600">
        <thead className="bg-slate-50 text-slate-700 font-semibold text-xs uppercase border-b border-slate-200">
          <tr>
            <th className="py-2.5 px-3">Leave type</th>
            <th className="py-2.5 px-3">Payroll</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {LEAVE_TYPES.map((t) => {
            const isPaid = paid.includes(t.code);
            return (
              <tr key={t.code}>
                <td className="py-2.5 px-3">
                  <span className="font-medium text-slate-900">{t.label}</span>
                  <span className="ml-2 font-mono text-3xs text-slate-400">{t.code}</span>
                  {NOTES[t.code] && <span className="block text-3xs text-slate-500 mt-0.5">{NOTES[t.code]}</span>}
                </td>
                <td className="py-2.5 px-3">
                  <div className="inline-flex rounded-lg border border-slate-200 overflow-hidden" role="group" aria-label={`${t.label} pay`}>
                    {[true, false].map((option) => (
                      <button
                        key={String(option)}
                        type="button"
                        disabled={saving !== null}
                        aria-pressed={isPaid === option}
                        onClick={() => setPaid(t.code, option)}
                        className={`px-3 py-1 text-xs font-semibold transition disabled:opacity-60 ${
                          isPaid === option
                            ? option
                              ? "bg-emerald-600 text-white"
                              : "bg-slate-700 text-white"
                            : "bg-white text-slate-600 hover:bg-slate-50"
                        }`}
                      >
                        {saving === t.code && isPaid !== option ? "Saving…" : option ? "Paid" : "Unpaid"}
                      </button>
                    ))}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};
