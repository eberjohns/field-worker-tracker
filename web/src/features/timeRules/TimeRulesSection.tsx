import React, { useMemo, useState } from "react";
import { Clock, Plus } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { Badge, Button, SkeletonText, dates } from "../../ui";
import { EndRuleModal, useRemoveRule } from "./RuleActions";
import { TimeRuleForm } from "./TimeRuleForm";
import { useTimeRules } from "./useTimeRules";
import { LEVEL_TONE, TIME_FIELDS, canEditRule, editableLevels, ruleLevel, ruleState, sortForSection, timeCell, type Level, type TimeRule } from "./timeRules";
import { DEFAULT_COUNTRY } from "../countries";

interface Props {
  /** A worksite's page: its Worksites rules. */
  worksiteId?: string;
  /** An employee's page: their Employee rules. */
  employeeId?: string;
  /** "12A11159 Park" or "T1234 · Name", for the form. */
  targetLabel?: string;
  country?: string | null;
}

/** "Time rules" on a worksite's or an employee's page (DEC-71): the rule in effect today,
 *  upcoming ones, and "Add rule for this site / person". Ended rules on request. */
export const TimeRulesSection: React.FC<Props> = ({ worksiteId, employeeId, targetLabel, country }) => {
  const { token, user } = useAuth();
  const role = user?.role;
  const forSite = Boolean(worksiteId);
  const { rules, loading, error, reload } = useTimeRules(token, {
    level: forSite ? "WORKSITES" : "EMPLOYEE",
    worksite_id: worksiteId,
    employee_id: employeeId,
  });
  const [showEnded, setShowEnded] = useState(false);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<TimeRule | null>(null);
  const [ending, setEnding] = useState<TimeRule | null>(null);
  const remove = useRemoveRule(token, reload);
  const today = dates.todayIso();
  const sorted = useMemo(() => sortForSection(rules, today), [rules, today]);
  const current = sorted.filter((r) => ruleState(r, today) === "IN_EFFECT");
  const upcoming = sorted.filter((r) => ruleState(r, today) === "UPCOMING");
  const ended = sorted.filter((r) => ruleState(r, today) === "ENDED");
  const canAdd = editableLevels(role).includes(forSite ? "WORKSITES" : "EMPLOYEE");

  return (
    <section aria-labelledby="time-rules-heading" className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <h3 id="time-rules-heading" className="flex items-center gap-1.5 text-sm font-semibold text-slate-800">
          <Clock className="h-4 w-4 text-slate-500" />
          Time rules
        </h3>
        {canAdd && (
          <Button size="sm" variant="secondary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setAdding(true)}>
            {forSite ? "Add rule for this site" : "Add rule for this person"}
          </Button>
        )}
      </div>
      <p className="text-xs text-slate-500">
        {forSite
          ? "Worksites rules for this site. Times a rule leaves blank come from the company season or default. An Employee or Drivers rule still wins for that person."
          : "Rules for this person only; they win over every other level. Blank times come from the next level (Drivers, Worksites, season, default)."}
      </p>
      {loading ? (
        <SkeletonText lines={2} />
      ) : error ? (
        <p className="text-xs text-rose-600">{error}</p>
      ) : (
        <div className="space-y-3">
          <Group title="In effect today" empty={forSite ? "No rule for this site today: the company rules apply." : "No personal rule today: the other levels apply."} rules={current} />
          {upcoming.length > 0 && <Group title="Upcoming" rules={upcoming} />}
          {ended.length > 0 && (
            <button type="button" onClick={() => setShowEnded(!showEnded)} className="text-xs font-medium text-indigo-600 hover:underline">
              {showEnded ? "Hide ended rules" : `Show ended rules (${ended.length})`}
            </button>
          )}
          {showEnded && <Group title="Ended" rules={ended} />}
        </div>
      )}

      {adding && (
        <TimeRuleForm
          token={token}
          role={role}
          preset={
            forSite
              ? { level: "WORKSITES", worksite_ids: [worksiteId as string], country: country ?? DEFAULT_COUNTRY }
              : { level: "EMPLOYEE", scope_employee_id: employeeId as string, country: country ?? DEFAULT_COUNTRY }
          }
          employeeLabel={forSite ? undefined : targetLabel}
          onClose={() => setAdding(false)}
          onSaved={reload}
        />
      )}
      {editing && <TimeRuleForm token={token} role={role} rule={editing} employeeLabel={editing.employee_label ?? targetLabel} onClose={() => setEditing(null)} onSaved={reload} />}
      {ending && <EndRuleModal token={token} rule={ending} onClose={() => setEnding(null)} onDone={reload} />}
    </section>
  );

  function Group({ title, rules: list, empty }: { title: string; rules: TimeRule[]; empty?: string }) {
    return (
      <div className="space-y-1.5">
        <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{title}</h4>
        {list.length === 0 ? (
          <p className="text-xs text-slate-400">{empty}</p>
        ) : (
          list.map((rule) => {
            const lv = ruleLevel(rule) as Level | null;
            const set = TIME_FIELDS.filter((f) => timeCell(rule, f.key));
            return (
              <div key={rule.id} className="rounded-lg border border-slate-100 bg-slate-50/60 p-3 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-slate-900">{rule.name}</span>
                  {lv && <Badge tone={LEVEL_TONE[lv]}>{rule.level_label ?? lv}</Badge>}
                  <span className="text-slate-500">
                    {dates.formatRange(rule.start_date, rule.end_date)}
                    {!rule.end_date && " onwards"}
                  </span>
                  {forSite && rule.worksite_ids.length > 1 && <span className="text-slate-400">· also {rule.worksite_ids.length - 1} other site{rule.worksite_ids.length > 2 ? "s" : ""}</span>}
                  {canEditRule(role, rule) && (
                    <span className="ml-auto inline-flex gap-1">
                      <Button size="sm" variant="ghost" onClick={() => setEditing(rule)}>
                        Edit
                      </Button>
                      {ruleState(rule, today) !== "ENDED" && (
                        <Button size="sm" variant="ghost" onClick={() => setEnding(rule)}>
                          End
                        </Button>
                      )}
                      <Button size="sm" variant="ghost" className="text-rose-600" onClick={() => remove(rule)}>
                        Remove
                      </Button>
                    </span>
                  )}
                </div>
                <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-slate-600">
                  {set.length === 0 ? (
                    <span className="text-slate-400">Sets no times (inherits all).</span>
                  ) : (
                    set.map((f) => (
                      <span key={f.key}>
                        {f.label.replace(" (min)", "")}: <span className="font-mono font-semibold text-slate-800">{timeCell(rule, f.key)}</span>
                      </span>
                    ))
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    );
  }
};
