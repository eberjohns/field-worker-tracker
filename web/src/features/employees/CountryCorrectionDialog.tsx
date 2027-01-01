import React, { useEffect, useMemo, useState } from "react";
import { Wrench } from "lucide-react";

import { AlertBanner, Button, Modal, Select, TextField, ensureOk, useToast } from "../../ui";
import { activeCountries, countryLabel, currencyFor } from "../countries";
import {
  checkCountryCorrectionDraft,
  countryCorrectionBody,
  draftLabel,
  emptyCountryCorrectionDraft,
  type CountryCorrectionCheck,
  type CountryCorrectionDraft,
} from "./countryCorrection";

/** A salary row as GET /employees/{id}/salary lists it (amounts are decimal strings). */
export interface SalaryRowForCorrection {
  id: string;
  effective_from: string;
  basic_salary: string | number;
  special_allowance?: string | number | null;
  fixed_ot_amount?: string | number | null;
  bonus?: string | number | null;
  telephone_allowance?: string | number | null;
  housing_transport_allowance?: string | number | null;
}

const AMOUNTS: { key: keyof SalaryRowForCorrection; label: string }[] = [
  { key: "basic_salary", label: "Basic" },
  { key: "special_allowance", label: "Special allowance" },
  { key: "fixed_ot_amount", label: "Fixed OT" },
  { key: "bonus", label: "Bonus" },
  { key: "telephone_allowance", label: "Telephone" },
  { key: "housing_transport_allowance", label: "Housing & transport" },
];

const amount = (v: unknown) => {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? n.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : String(v);
};

/**
 * Employee › Profile › Correct the country (DEC-87, Admin only): for a country entered by
 * mistake. Not a move: every day, past and future, reads the corrected country, so the Profile
 * offers it only while nothing depends on the current one (no attendance, phone events, approved
 * payroll or move). The salary amounts are shown in the new currency, to be confirmed; draft
 * payroll runs with the worker are listed, to be re-run.
 */
export const CountryCorrectionDialog: React.FC<{
  open: boolean;
  employee: { id: string; tally_id: string; name: string; country: string };
  salaryRows: SalaryRowForCorrection[];
  token: string | null;
  onClose: () => void;
  onCorrected: () => void;
}> = ({ open, employee, salaryRows, token, onClose, onCorrected }) => {
  const toast = useToast();
  const [draft, setDraft] = useState<CountryCorrectionDraft>(emptyCountryCorrectionDraft);
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [check, setCheck] = useState<CountryCorrectionCheck | null>(null);

  const others = activeCountries().filter((c) => c.code !== employee.country);

  useEffect(() => {
    if (!open) return;
    setDraft({ ...emptyCountryCorrectionDraft(), country: others.length === 1 ? others[0].code : "" });
    setTouched(false);
    setCheck(null);
  }, [open, employee.id]);

  // The drafts to re-run depend on the chosen country (the ones the worker joins).
  useEffect(() => {
    if (!open || !draft.country) return;
    let active = true;
    const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    fetch(`/api/v1/employees/${employee.id}/country-correction?country=${encodeURIComponent(draft.country)}`, { headers })
      .then(async (res) => {
        if (active && res.ok) setCheck((await res.json()) as CountryCorrectionCheck);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [open, draft.country, employee.id, token]);

  const errors = useMemo(
    () => checkCountryCorrectionDraft(draft, employee.country, salaryRows.length),
    [draft, employee.country, salaryRows.length],
  );
  const err = (k: keyof CountryCorrectionDraft) => (touched ? errors[k] : undefined);
  const set = <K extends keyof CountryCorrectionDraft>(k: K, v: CountryCorrectionDraft[K]) => setDraft((d) => ({ ...d, [k]: v }));
  const currency = draft.country ? currencyFor(draft.country) : "";
  const oldCurrency = currencyFor(employee.country);
  const drafts = check?.drafts_to_rerun ?? [];

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length > 0) return;
    setSaving(true);
    try {
      const res = await fetch(`/api/v1/employees/${employee.id}/country-correction`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify(countryCorrectionBody(draft)),
      });
      await ensureOk(res, "Could not correct the country.");
      const body = (await res.json()) as { drafts_to_rerun: unknown[] };
      toast.success(
        body.drafts_to_rerun.length > 0
          ? `${employee.tally_id} is now in ${countryLabel(draft.country)}. Re-run the draft payroll runs listed.`
          : `${employee.tally_id} is now in ${countryLabel(draft.country)}.`,
      );
      onCorrected();
    } catch (error) {
      toast.error(error, "Could not correct the country.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      dismissible={!saving}
      size="lg"
      title={
        <span className="inline-flex items-center gap-2">
          <Wrench className="h-5 w-5 text-indigo-600" />
          Correct the country of {employee.tally_id}
        </span>
      }
      description={
        <>
          Now in {countryLabel(employee.country)}. For a country entered by mistake: not a move, so every day, past and future, reads
          the corrected country. A worker who really transfers is moved instead, from the 1st of a month.
        </>
      }
      footer={
        <>
          <Button onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button variant="primary" type="submit" form="country-correction-form" disabled={saving}>
            {saving ? "Saving…" : "Correct the country"}
          </Button>
        </>
      }
    >
      <form id="country-correction-form" onSubmit={submit} className="space-y-4" noValidate>
        <Select
          label="Right country"
          value={draft.country}
          onChange={(v) => set("country", v)}
          options={others.map((c) => ({ value: c.code, label: `${c.name} (${c.code})` }))}
          placeholder="Choose a country"
          error={err("country")}
        />

        <fieldset className="rounded-lg border border-slate-200 p-3">
          <legend className="px-1 text-xs font-semibold text-slate-700">Salary{currency ? ` in ${currency}` : ""}</legend>
          {salaryRows.length === 0 ? (
            <p className="text-[11px] text-slate-500">No salary entered yet. Enter it on the Salary tab, in the new country's currency.</p>
          ) : (
            <>
              <p className="mb-2 text-[11px] text-slate-500">
                Salaries have no currency of their own: after the correction these same amounts are read in {currency || "the new currency"}
                {" "}instead of {oldCurrency}. If they were entered in {oldCurrency}, fix them on the Salary tab first.
              </p>
              <div className="max-h-48 overflow-auto rounded border border-slate-100">
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-2 py-1 font-medium">From</th>
                      {AMOUNTS.map((a) => (
                        <th key={a.key} className="px-2 py-1 text-right font-medium">
                          {a.label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {salaryRows.map((row) => (
                      <tr key={row.id} className="border-t border-slate-100">
                        <td className="whitespace-nowrap px-2 py-1">{row.effective_from}</td>
                        {AMOUNTS.map((a) => (
                          <td key={a.key} className="whitespace-nowrap px-2 py-1 text-right tabular-nums">
                            {amount(row[a.key])} {currency}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <label className="mt-3 flex items-start gap-2 text-xs text-slate-800">
                <input
                  type="checkbox"
                  checked={draft.salaryConfirmed}
                  onChange={(e) => set("salaryConfirmed", e.target.checked)}
                  className="mt-0.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                <span>These amounts are in {currency || "the new country's currency"}.</span>
              </label>
              {err("salaryConfirmed") && <p className="mt-1 text-[11px] text-red-600">{err("salaryConfirmed")}</p>}
            </>
          )}
        </fieldset>

        {drafts.length > 0 && (
          <AlertBanner tone="warning" title="Draft payroll runs to re-run">
            <p>These drafts were made with the old country. Re-run each of them after the correction:</p>
            <ul className="mt-1 list-disc pl-4">
              {drafts.map((d) => (
                <li key={`${d.run_id}-${d.change}`}>{draftLabel(d)}</li>
              ))}
            </ul>
          </AlertBanner>
        )}

        <TextField
          label="Reason"
          required
          value={draft.reason}
          onChange={(e) => set("reason", e.target.value)}
          placeholder="e.g. Entered as UAE by mistake"
          error={err("reason")}
        />
      </form>
    </Modal>
  );
};
