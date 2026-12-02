import React, { useMemo, useState } from "react";
import { X } from "lucide-react";
import { AlertBanner, Button, DatePicker, Modal, Select, TextArea, TextField, dates, describeError, ensureOk, useToast } from "../../ui";
import { EmployeePicker } from "./EmployeePicker";
import { useScopedSites } from "./useTimeRules";
import { WorksiteMultiSelect } from "./WorksiteMultiSelect";
import {
  LEVELS,
  TIME_FIELDS,
  createPayload,
  defaultEffectiveFrom,
  editableLevels,
  emptyForm,
  formErrors,
  formFromRule,
  updatePayload,
  type RuleForm,
  type TimeRule,
} from "./timeRules";

interface Props {
  token: string | null;
  role: string | null | undefined;
  onClose: () => void;
  onSaved: () => void;
  /** Edit this rule; without it the form makes a new rule. */
  rule?: TimeRule | null;
  /** A new rule's starting values (e.g. the level and site on a worksite's page). */
  preset?: Partial<RuleForm>;
  /** The person's label when the preset names an employee. */
  employeeLabel?: string;
}

/** The one "New rule" / "Edit rule" form (DEC-71): level, what it applies to, the dates, the
 *  five times (blank = inherit from the level below) and notes. */
export const TimeRuleForm: React.FC<Props> = ({ token, role, onClose, onSaved, rule, preset, employeeLabel }) => {
  const toast = useToast();
  const today = dates.todayIso();
  const editing = Boolean(rule);
  const started = rule ? rule.start_date <= today : false;
  const [form, setForm] = useState<RuleForm>(() => (rule ? formFromRule(rule) : emptyForm(preset, today)));
  const [effectiveFrom, setEffectiveFrom] = useState(() => (rule ? defaultEffectiveFrom(rule, today) : ""));
  const [tried, setTried] = useState(false);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<ReturnType<typeof describeError> | null>(null);
  const { sites, loading: sitesLoading } = useScopedSites(form.level === "WORKSITES" ? token : null);

  const allowed = editableLevels(role);
  const levelOptions = LEVELS.filter((l) => allowed.includes(l.value) || l.value === form.level).map((l) => ({
    value: l.value,
    label: l.label,
  }));
  const errors = useMemo(() => formErrors(form), [form]);
  const shown = (k: keyof RuleForm) => (tried ? errors[k] : undefined);
  const set = <K extends keyof RuleForm>(k: K, v: RuleForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const hint = LEVELS.find((l) => l.value === form.level)?.hint;
  const isDefault = form.level === "COMPANY_DEFAULT";

  const save = async () => {
    setTried(true);
    setProblem(null);
    if (Object.keys(errors).length) return;
    setSaving(true);
    try {
      const body = rule ? updatePayload(rule, form, started ? effectiveFrom : "") : createPayload(form);
      const res = await fetch(rule ? `/api/v1/time-rules/${rule.id}` : "/api/v1/time-rules", {
        method: rule ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify(body),
      });
      await ensureOk(res, "Could not save the rule.");
      const out = await res.json();
      toast.success(
        Array.isArray(out) && out.length > 1
          ? `Saved. '${form.name}' changes from ${dates.formatDisplayDate(effectiveFrom)}; the earlier days keep the old times.`
          : `Time rule '${form.name}' saved.`,
      );
      onSaved();
      onClose();
    } catch (e) {
      setProblem(describeError(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      dismissible={!saving}
      size="lg"
      title={editing ? `Edit rule: ${rule?.name}` : "New time rule"}
      description="Blank times are inherited from the level below. Most specific first: Employee > Drivers > Worksites > Company season > Company default."
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button onClick={save} loading={saving}>
            {editing ? "Save changes" : "Create rule"}
          </Button>
        </>
      }
    >
      <div className="space-y-4 text-xs">
        {problem && (
          <AlertBanner tone="error" fields={problem.fields}>
            {problem.message}
          </AlertBanner>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <TextField label="Name" required value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="e.g. Summer midday break 2027" error={shown("name")} />
          </div>
          <Select
            label="Country"
            value={form.country}
            onChange={(v) => set("country", v)}
            options={[
              { value: "AE", label: "AE" },
              { value: "SA", label: "SA" },
            ]}
            placeholder="All countries"
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Select
            label="Level"
            required
            value={form.level}
            onChange={(v) => set("level", v as RuleForm["level"])}
            options={levelOptions}
            placeholder="Choose a level"
            disabled={editing}
            hint={hint}
            error={shown("level")}
          />
          <div className="sm:col-span-2">
            <span className="mb-1 block font-medium text-slate-700">Applies to</span>
            {form.level === "WORKSITES" ? (
              <WorksiteMultiSelect sites={sites} loading={sitesLoading} value={form.worksite_ids} onChange={(ids) => set("worksite_ids", ids)} error={shown("worksite_ids")} />
            ) : form.level === "EMPLOYEE" ? (
              <EmployeePicker
                token={token}
                value={form.scope_employee_id}
                onChange={(id) => set("scope_employee_id", id)}
                valueLabel={employeeLabel}
                error={shown("scope_employee_id")}
              />
            ) : form.level === "DRIVERS" ? (
              <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-slate-600">Every driver.</p>
            ) : form.level ? (
              <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-slate-600">Everyone in the company.</p>
            ) : (
              <p className="px-1 py-2 text-slate-400">Choose a level first.</p>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {editing && started ? (
            <DatePicker
              label="Changes take effect from"
              required
              value={effectiveFrom}
              min={rule?.start_date}
              onChange={setEffectiveFrom}
              hint={
                effectiveFrom > (rule?.start_date ?? "")
                  ? "Days before this keep the current times; the rule is split on this date."
                  : "The change applies to the whole rule, from its start."
              }
              size="lg"
            />
          ) : (
            <DatePicker label="Effective from" required value={form.start_date} onChange={(v) => set("start_date", v)} error={shown("start_date")} size="lg" />
          )}
          <DatePicker
            label={isDefault ? "Effective until (none for the default)" : "Effective until"}
            value={form.end_date}
            min={form.start_date}
            onChange={(v) => set("end_date", v)}
            error={shown("end_date")}
            hint={form.level === "COMPANY_SEASON" ? "A season needs an end date." : "Blank: no end date."}
            size="lg"
          />
        </div>

        <fieldset className="space-y-2 border-t border-slate-100 pt-3">
          <legend className="font-medium text-slate-700">
            Times {isDefault ? "(all five required)" : "(blank = inherit)"}
          </legend>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {TIME_FIELDS.map((f) => (
              <TextField
                key={f.key}
                size="sm"
                label={f.label}
                type={f.key === "break_minutes" ? "number" : "time"}
                min={f.key === "break_minutes" ? 0 : undefined}
                value={form[f.key]}
                placeholder={isDefault ? "" : "Inherit"}
                onChange={(e) => set(f.key, e.target.value)}
                error={shown(f.key)}
                className="font-mono"
                trailing={
                  form[f.key] ? (
                    <button type="button" aria-label={`Clear ${f.label}`} onClick={() => set(f.key, "")} className="text-slate-400 hover:text-slate-700">
                      <X className="h-3 w-3" />
                    </button>
                  ) : undefined
                }
              />
            ))}
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            <TextField
              size="sm"
              label="Std hours change (min)"
              type="number"
              value={form.standard_hours_change_minutes}
              placeholder="e.g. -120"
              onChange={(e) => set("standard_hours_change_minutes", e.target.value)}
              error={shown("standard_hours_change_minutes")}
              className="font-mono"
            />
          </div>
        </fieldset>

        <TextArea label="Notes" value={form.notes} onChange={(e) => set("notes", e.target.value)} rows={2} />
      </div>
    </Modal>
  );
};
