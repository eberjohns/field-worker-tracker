import React, { useMemo, useState } from "react";
import { AlertCircle, Plus } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { Badge, Button, EmptyState, Select, SkeletonText, dates } from "../../ui";
import { EndRuleModal, useRemoveRule } from "./RuleActions";
import { TimeRuleForm } from "./TimeRuleForm";
import { useScopedSites, useTimeRules } from "./useTimeRules";
import {
  LEVELS,
  LEVEL_TONE,
  TIME_FIELDS,
  canEditRule,
  editableLevels,
  ruleLevel,
  ruleState,
  timeCell,
  type Level,
  type TimeRule,
} from "./timeRules";

const POINT_NAMES: Record<string, string> = Object.fromEntries(TIME_FIELDS.map((f) => [f.key, f.label.toLowerCase()]));

/** Settings > Time Rules (DEC-71): every level in one list, filtered by level and worksite. */
export const TimeRulesPanel: React.FC<{ country?: string }> = ({ country }) => {
  const { token, user } = useAuth();
  const role = user?.role;
  const [level, setLevel] = useState("");
  const [worksiteId, setWorksiteId] = useState("");
  const { rules, loading, error, reload } = useTimeRules(token, {
    level: level || undefined,
    worksite_id: worksiteId || undefined,
    country: country && country !== "ALL" ? country : undefined,
  });
  const { sites } = useScopedSites(token);
  const [editing, setEditing] = useState<TimeRule | null>(null);
  const [creating, setCreating] = useState(false);
  const [ending, setEnding] = useState<TimeRule | null>(null);
  const remove = useRemoveRule(token, reload);
  const today = dates.todayIso();
  const siteOptions = useMemo(() => sites.map((s) => ({ value: s.id, label: `${s.job_number} ${s.job_name}` })), [sites]);
  const canCreate = editableLevels(role).length > 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <p className="max-w-3xl text-xs text-slate-500">
          Most specific first: <strong className="text-slate-700">Employee &gt; Drivers &gt; Worksites &gt; Company season &gt; Company default</strong>.
          Each rule sets only the times it fills; the rest come from the next level. On a day with sites under different Worksites
          rules, the start times follow the first site, the end times the last site, and the break is the longest. The crew break in the
          salary structure is the break unless a season or Worksites rule has a longer one.
        </p>
        {canCreate && (
          <Button icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>
            New rule
          </Button>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Select
          label="Level"
          size="sm"
          value={level}
          onChange={setLevel}
          options={LEVELS.map((l) => ({ value: l.value, label: l.label }))}
          placeholder="All levels"
        />
        <Select label="Worksite" size="sm" value={worksiteId} onChange={setWorksiteId} options={siteOptions} placeholder="All worksites" hint={worksiteId ? "Worksites rules covering this site." : undefined} />
      </div>

      {rules
        .filter((r) => r.is_default && (r.missing_default_times?.length ?? 0) > 0)
        .map((r) => (
          <div key={r.id} role="alert" className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-amber-900">
            <AlertCircle className="h-5 w-5 flex-shrink-0 text-amber-600" />
            <span>
              Company default <strong>{r.name}</strong>
              {r.country ? ` (${r.country})` : ""} is missing: {(r.missing_default_times ?? []).map((f) => POINT_NAMES[f] ?? f).join(", ")}.
              Days use the company default settings for these until the rule is completed.
            </span>
          </div>
        ))}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm text-slate-600">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase text-slate-700">
              <tr>
                <th className="px-4 py-3">Name</th>
                <th className="px-4 py-3">Level</th>
                <th className="px-4 py-3">Applies to</th>
                <th className="px-4 py-3">Effective</th>
                {TIME_FIELDS.map((f) => (
                  <th key={f.key} className="px-3 py-3">
                    {f.short}
                  </th>
                ))}
                <th className="px-3 py-3">Std change</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={11} className="p-4">
                    <SkeletonText lines={3} />
                  </td>
                </tr>
              ) : error ? (
                <tr>
                  <td colSpan={11} className="p-4 text-sm text-rose-600">
                    {error}
                  </td>
                </tr>
              ) : rules.length === 0 ? (
                <tr>
                  <td colSpan={11}>
                    <EmptyState compact title="No time rules match." />
                  </td>
                </tr>
              ) : (
                rules.map((rule) => {
                  const lv = ruleLevel(rule) as Level | null;
                  const state = ruleState(rule, today);
                  return (
                    <tr key={rule.id} className="align-top hover:bg-slate-50">
                      <td className="min-w-[12rem] px-4 py-3 font-medium text-slate-900">
                        {rule.name}
                        {rule.country && <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">{rule.country}</span>}
                        {rule.notes && <div className="mt-0.5 max-w-xs text-[11px] font-normal text-slate-400">{rule.notes}</div>}
                      </td>
                      <td className="px-4 py-3">{lv && <Badge tone={LEVEL_TONE[lv]}>{rule.level_label ?? lv}</Badge>}</td>
                      <td className="px-4 py-3 text-xs">
                        <AppliesTo rule={rule} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs">
                        {dates.formatRange(rule.start_date, rule.end_date) || rule.start_date}
                        {!rule.end_date && " onwards"}
                        <div className={state === "IN_EFFECT" ? "text-emerald-600" : state === "UPCOMING" ? "text-indigo-600" : "text-slate-400"}>
                          {state === "IN_EFFECT" ? "In effect" : state === "UPCOMING" ? "Upcoming" : "Ended"}
                        </div>
                      </td>
                      {TIME_FIELDS.map((f) => (
                        <td key={f.key} className="px-3 py-3 font-mono text-xs">
                          {timeCell(rule, f.key) || <span className="text-slate-300" title="Inherited">·</span>}
                        </td>
                      ))}
                      <td className="px-3 py-3 text-xs">{rule.standard_hours_change_minutes ? `${rule.standard_hours_change_minutes} min` : <span className="text-slate-300">·</span>}</td>
                      <td className="whitespace-nowrap px-4 py-3 text-right">
                        {canEditRule(role, rule) && (
                          <div className="inline-flex gap-1">
                            <Button size="sm" variant="ghost" onClick={() => setEditing(rule)}>
                              Edit
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => setEnding(rule)} disabled={state === "ENDED"}>
                              End
                            </Button>
                            <Button size="sm" variant="ghost" className="text-rose-600" onClick={() => remove(rule)}>
                              Remove
                            </Button>
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
      <p className="text-[11px] text-slate-400">· = not set by this rule (inherited from the level below).</p>

      {creating && <TimeRuleForm token={token} role={role} onClose={() => setCreating(false)} onSaved={reload} />}
      {editing && <TimeRuleForm token={token} role={role} rule={editing} employeeLabel={editing.employee_label ?? undefined} onClose={() => setEditing(null)} onSaved={reload} />}
      {ending && <EndRuleModal token={token} rule={ending} onClose={() => setEnding(null)} onDone={reload} />}
    </div>
  );
};

export const AppliesTo: React.FC<{ rule: TimeRule }> = ({ rule }) => {
  const lv = ruleLevel(rule);
  if (lv === "WORKSITES") {
    const labels = rule.worksite_labels ?? [];
    const n = rule.worksite_ids.length;
    return (
      <span title={labels.join("\n")}>
        {n} site{n === 1 ? "" : "s"}
        {labels.length > 0 && (
          <span className="block max-w-[14rem] truncate text-slate-400">
            {labels
              .slice(0, 3)
              .map((l) => l.split(" ")[0])
              .join(", ")}
            {labels.length > 3 ? ` +${labels.length - 3}` : ""}
          </span>
        )}
      </span>
    );
  }
  if (lv === "EMPLOYEE") return <span>{rule.employee_label ?? "One employee"}</span>;
  if (lv === "DRIVERS") return <span>Every driver</span>;
  return <span className="text-slate-500">Everyone</span>;
};
