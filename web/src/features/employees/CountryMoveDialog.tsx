import React, { useEffect, useMemo, useState } from "react";
import { Globe2 } from "lucide-react";

import { Button, Modal, NumberField, Select, TextField, ensureOk, useToast } from "../../ui";
import { activeCountries, countryLabel, currencyFor, timeZoneFor } from "../countries";
import {
  checkCountryMoveDraft,
  countryMoveBody,
  emptyCountryMoveDraft,
  moveDateOptions,
  todayInZone,
  type CountryMoveDraft,
} from "./countryMove";

/**
 * Employee › Profile › Move to another country (DEC-86, Admin only). From the 1st of a month,
 * never in the past, so a payroll month is never split and past days keep their country. The
 * salary is entered in the new country's currency and starts on the same date. A move dated
 * today applies now; a later one is listed under pending changes until the daily job applies it.
 */
export const CountryMoveDialog: React.FC<{
  open: boolean;
  employee: { id: string; tally_id: string; name: string; country: string };
  token: string | null;
  onClose: () => void;
  onMoved: (status: "APPLIED" | "PENDING") => void;
}> = ({ open, employee, token, onClose, onMoved }) => {
  const toast = useToast();
  const [draft, setDraft] = useState<CountryMoveDraft>(emptyCountryMoveDraft);
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);

  const today = todayInZone(timeZoneFor(employee.country));
  const dateOptions = useMemo(() => moveDateOptions(today), [today]);
  const others = activeCountries().filter((c) => c.code !== employee.country);

  useEffect(() => {
    if (!open) return;
    setDraft({ ...emptyCountryMoveDraft(), country: others.length === 1 ? others[0].code : "" });
    setTouched(false);
  }, [open, employee.id]);

  const errors = useMemo(() => checkCountryMoveDraft(draft, employee.country), [draft, employee.country]);
  const err = (k: keyof CountryMoveDraft) => (touched ? errors[k] : undefined);
  const set = <K extends keyof CountryMoveDraft>(k: K, v: CountryMoveDraft[K]) => setDraft((d) => ({ ...d, [k]: v }));
  const currency = draft.country ? currencyFor(draft.country) : "";

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length > 0) return;
    setSaving(true);
    try {
      const res = await fetch(`/api/v1/employees/${employee.id}/country-move`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify(countryMoveBody(draft)),
      });
      await ensureOk(res, "Could not move the worker.");
      const body = (await res.json()) as { status: "APPLIED" | "PENDING"; effective_from: string };
      toast.success(
        body.status === "APPLIED"
          ? `${employee.tally_id} moved to ${countryLabel(draft.country)} from today.`
          : `${employee.tally_id} moves to ${countryLabel(draft.country)} on ${body.effective_from}.`,
      );
      onMoved(body.status);
    } catch (error) {
      toast.error(error, "Could not move the worker.");
    } finally {
      setSaving(false);
    }
  };

  const money = (k: keyof CountryMoveDraft, label: string, required = false) => (
    <NumberField
      label={label}
      value={draft[k] as number | null}
      onChange={(v) => set(k, v as never)}
      min={0}
      step={0.01}
      required={required}
      suffix={currency || undefined}
      error={err(k)}
    />
  );

  return (
    <Modal
      open={open}
      onClose={onClose}
      dismissible={!saving}
      size="lg"
      title={
        <span className="inline-flex items-center gap-2">
          <Globe2 className="h-5 w-5 text-indigo-600" />
          Move {employee.tally_id} to another country
        </span>
      }
      description={
        <>
          Now in {countryLabel(employee.country)}. A move starts on the 1st of a month, so a payroll month is never split. Days before it
          keep {countryLabel(employee.country)}: their times, holidays, rules and payroll don't change.
        </>
      }
      footer={
        <>
          <Button onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button variant="primary" type="submit" form="country-move-form" disabled={saving}>
            {saving ? "Saving…" : draft.effectiveFrom === today ? "Move now" : "Schedule the move"}
          </Button>
        </>
      }
    >
      <form id="country-move-form" onSubmit={submit} className="space-y-4" noValidate>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Select
            label="New country"
            value={draft.country}
            onChange={(v) => set("country", v)}
            options={others.map((c) => ({ value: c.code, label: `${c.name} (${c.code})` }))}
            placeholder="Choose a country"
            error={err("country")}
          />
          <Select
            label="From"
            value={draft.effectiveFrom}
            onChange={(v) => set("effectiveFrom", v)}
            options={dateOptions}
            placeholder="Choose the month"
            hint="The 1st of a month. A later date waits until then (listed under pending changes)."
            error={err("effectiveFrom")}
          />
        </div>

        <fieldset className="rounded-lg border border-slate-200 p-3">
          <legend className="px-1 text-xs font-semibold text-slate-700">
            Salary in the new currency{currency ? ` (${currency})` : ""}, from the same date
          </legend>
          <p className="mb-3 text-[11px] text-slate-500">
            Salaries have no currency of their own: they are paid in the worker's country's. The amounts before the move stay as
            they are.
          </p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {money("basicSalary", "Basic salary", true)}
            {money("specialAllowance", "Special allowance")}
            {money("fixedOtAmount", "Fixed OT amount")}
            {money("bonus", "Bonus")}
            {money("telephoneAllowance", "Telephone allowance")}
            {money("housingTransportAllowance", "Housing & transport allowance")}
            <NumberField
              label="Standard hours per day"
              value={draft.standardHours}
              onChange={(v) => set("standardHours", v)}
              min={1}
              max={24}
              step={0.5}
              required
              error={err("standardHours")}
            />
          </div>
        </fieldset>

        <TextField
          label="Reason"
          required
          value={draft.reason}
          onChange={(e) => set("reason", e.target.value)}
          placeholder="e.g. Transferred to the Riyadh team"
          error={err("reason")}
        />
      </form>
    </Modal>
  );
};
