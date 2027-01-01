import React, { useCallback, useEffect, useState } from "react";
import { Pencil, Plus } from "lucide-react";

import { Badge, Button, EmptyState, Modal, Select, SkeletonText, TextField, problemFromBody, useDialogs, useToast } from "../../ui";
import { loadCountries, type CountryRow } from "./index";

/**
 * Settings › Countries (Admin, DEC-96; owner brief for release 2): add, edit, deactivate a
 * country. A new country starts with every company setting and the company and drivers time
 * rules of the country chosen in "Copy settings from". The server refuses a currency code or
 * time zone change once the country is used, and deactivating the default country or one still
 * used by active employees or worksites; its message is shown as it comes.
 */

const WEEKDAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"] as const;
const dayLabel = (d: string) => d.charAt(0) + d.slice(1).toLowerCase();
const WEEKDAY_OPTIONS = WEEKDAYS.map((d) => ({ value: d, label: dayLabel(d) }));

interface Form {
  code: string;
  name: string;
  short_name: string;
  currency_code: string;
  currency_symbol: string;
  time_zone: string;
  weekly_off_day: string;
  map_bounds: string;
  copy_settings_from: string;
}

const EMPTY: Form = {
  code: "",
  name: "",
  short_name: "",
  currency_code: "",
  currency_symbol: "",
  time_zone: "",
  weekly_off_day: "FRIDAY",
  map_bounds: "",
  copy_settings_from: "AE",
};

function formOf(r: CountryRow): Form {
  return {
    code: r.code,
    name: r.name,
    short_name: r.short_name,
    currency_code: r.currency_code,
    currency_symbol: r.currency_symbol,
    time_zone: r.time_zone,
    weekly_off_day: r.weekly_off_day,
    map_bounds: r.map_bounds ? r.map_bounds.join(", ") : "",
    copy_settings_from: "",
  };
}

/** "51, 22.4, 56.6, 26.4" → four numbers; "" → null; anything else → an error text. */
export function parseBounds(text: string): number[] | null | string {
  const t = text.trim();
  if (!t) return null;
  const parts = t.split(/[\s,]+/).filter(Boolean).map(Number);
  if (parts.length !== 4 || parts.some((n) => !Number.isFinite(n))) {
    return "Four numbers: west, south, east, north (for the UAE: 51, 22.4, 56.6, 26.4).";
  }
  return parts;
}

interface Props {
  token: string | null;
}

export const CountriesPanel: React.FC<Props> = ({ token }) => {
  const toast = useToast();
  const dialogs = useDialogs();
  const [rows, setRows] = useState<CountryRow[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [mode, setMode] = useState<"add" | "edit" | null>(null);
  const [editing, setEditing] = useState<CountryRow | null>(null);
  const [form, setForm] = useState<Form>(EMPTY);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [busyCode, setBusyCode] = useState<string | null>(null);

  const headers = { "Content-Type": "application/json", Authorization: `Bearer ${token}` };

  const refresh = useCallback(async () => {
    try {
      const res = await fetch("/api/v1/countries", { headers: { Authorization: `Bearer ${token}` } });
      if (!res.ok) throw new Error(`Countries could not be loaded (${res.status}).`);
      setRows((await res.json()) as CountryRow[]);
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Countries could not be loaded.");
    }
  }, [token]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // After a change: this page's table, and the app-wide list every picker reads.
  const afterChange = async (message: string) => {
    toast.success(message);
    await refresh();
    await loadCountries().catch(() => undefined);
  };

  const set = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const openAdd = () => {
    setForm(EMPTY);
    setEditing(null);
    setFormError(null);
    setMode("add");
  };
  const openEdit = (r: CountryRow) => {
    setForm(formOf(r));
    setEditing(r);
    setFormError(null);
    setMode("edit");
  };

  const save = async () => {
    const bounds = parseBounds(form.map_bounds);
    if (typeof bounds === "string") {
      setFormError(bounds);
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      const common = {
        name: form.name.trim(),
        short_name: form.short_name.trim() || form.name.trim(),
        currency_code: form.currency_code.trim().toUpperCase(),
        currency_symbol: form.currency_symbol.trim() || form.currency_code.trim().toUpperCase(),
        time_zone: form.time_zone.trim(),
        weekly_off_day: form.weekly_off_day,
        map_bounds: bounds,
      };
      const res =
        mode === "add"
          ? await fetch("/api/v1/countries", {
              method: "POST",
              headers,
              body: JSON.stringify({ ...common, code: form.code.trim().toUpperCase(), copy_settings_from: form.copy_settings_from }),
            })
          : await fetch(`/api/v1/countries/${editing?.code}`, { method: "PATCH", headers, body: JSON.stringify(common) });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        setFormError(problemFromBody(null, body, "The country could not be saved.").message);
        return;
      }
      const saved = body as CountryRow;
      setMode(null);
      await afterChange(
        mode === "add"
          ? `${saved.name} added with the settings of ${form.copy_settings_from}.`
          : `${saved.name} saved.`,
      );
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "The country could not be saved.");
    } finally {
      setSaving(false);
    }
  };

  const setActive = async (r: CountryRow, active: boolean) => {
    if (!active) {
      const ok = await dialogs.confirm({
        title: `Deactivate ${r.name}?`,
        message:
          "It leaves every country picker, the daily jobs and the import's allowed values. Its past records keep it. Allowed only when no active employee or worksite uses it.",
        confirmLabel: "Deactivate",
      });
      if (!ok) return;
    }
    setBusyCode(r.code);
    try {
      const res = await fetch(`/api/v1/countries/${r.code}`, { method: "PATCH", headers, body: JSON.stringify({ is_active: active }) });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        toast.error(problemFromBody(null, body, "The country could not be changed.").message);
        return;
      }
      await afterChange(`${r.name} ${active ? "reactivated" : "deactivated"}.`);
    } finally {
      setBusyCode(null);
    }
  };

  const sources = (rows ?? []).map((r) => ({ value: r.code, label: `${r.name} (${r.code})` }));

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4" data-testid="countries-panel">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-slate-900">Countries</h3>
          <p className="text-xs text-slate-500 max-w-2xl">
            The countries employees, worksites, holidays and payroll can use. Each has its own time zone, currency and
            weekly off. A new country starts with every company setting and the company and drivers time rules of the
            country you copy from; change them afterwards in Company Settings and Time Rules.
          </p>
        </div>
        <Button onClick={openAdd} icon={<Plus className="w-4 h-4" />}>
          Add country
        </Button>
      </div>

      {loadError && <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">{loadError}</div>}

      {rows === null && !loadError ? (
        <SkeletonText lines={3} />
      ) : rows && rows.length === 0 ? (
        <EmptyState title="No countries" description="Add the first country." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm text-slate-600">
            <thead className="bg-slate-50 text-slate-700 font-semibold text-xs uppercase border-b border-slate-200">
              <tr>
                <th className="py-2.5 px-3">Country</th>
                <th className="py-2.5 px-3">Currency</th>
                <th className="py-2.5 px-3">Time zone</th>
                <th className="py-2.5 px-3">Weekly off</th>
                <th className="py-2.5 px-3">Status</th>
                <th className="py-2.5 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(rows ?? []).map((r) => (
                <tr key={r.code} data-testid={`country-row-${r.code}`}>
                  <td className="py-2.5 px-3">
                    <span className="font-medium text-slate-900">{r.name}</span>
                    <span className="ml-2 font-mono text-3xs text-slate-400">{r.code}</span>
                    {r.short_name !== r.name && <span className="block text-3xs text-slate-500">{r.short_name}</span>}
                  </td>
                  <td className="py-2.5 px-3">
                    {r.currency_code}
                    {r.currency_symbol !== r.currency_code && <span className="ml-1 text-slate-500">({r.currency_symbol})</span>}
                  </td>
                  <td className="py-2.5 px-3">{r.time_zone}</td>
                  <td className="py-2.5 px-3">{dayLabel(r.weekly_off_day)}</td>
                  <td className="py-2.5 px-3">
                    <Badge tone={r.is_active ? "success" : "neutral"}>{r.is_active ? "Active" : "Inactive"}</Badge>
                  </td>
                  <td className="py-2.5 px-3 text-right whitespace-nowrap">
                    <Button variant="ghost" size="sm" icon={<Pencil className="w-3.5 h-3.5" />} onClick={() => openEdit(r)} aria-label={`Edit ${r.name}`}>
                      Edit
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      loading={busyCode === r.code}
                      onClick={() => setActive(r, !r.is_active)}
                      aria-label={`${r.is_active ? "Deactivate" : "Reactivate"} ${r.name}`}
                    >
                      {r.is_active ? "Deactivate" : "Reactivate"}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal
        open={mode !== null}
        onClose={() => !saving && setMode(null)}
        dismissible={!saving}
        title={mode === "add" ? "Add country" : `Edit ${editing?.name ?? ""}`}
        description={
          mode === "edit"
            ? "The code never changes. The currency code and time zone can change only while no employee, worksite or payroll run uses the country."
            : undefined
        }
        size="lg"
        footer={
          <>
            <Button variant="secondary" onClick={() => setMode(null)} disabled={saving}>
              Cancel
            </Button>
            <Button onClick={save} loading={saving}>
              {mode === "add" ? "Add country" : "Save"}
            </Button>
          </>
        }
      >
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <TextField label="Name" required value={form.name} onChange={set("name")} id="country-name" />
          <TextField
            label="Code"
            required
            value={form.code}
            onChange={set("code")}
            disabled={mode === "edit"}
            maxLength={2}
            hint="Two letters (ISO 3166), such as QA."
            id="country-code"
          />
          <TextField label="Short name" value={form.short_name} onChange={set("short_name")} hint="Used in short labels; the name when blank." id="country-short-name" />
          <TextField label="Time zone" required value={form.time_zone} onChange={set("time_zone")} hint="IANA name, such as Asia/Qatar." id="country-time-zone" />
          <TextField
            label="Currency code"
            required
            value={form.currency_code}
            onChange={set("currency_code")}
            maxLength={3}
            hint="Three letters (ISO 4217), such as QAR."
            id="country-currency-code"
          />
          <TextField
            label="Currency symbol"
            value={form.currency_symbol}
            onChange={set("currency_symbol")}
            maxLength={10}
            hint="Shown next to amounts; the code when blank."
            id="country-currency-symbol"
          />
          <Select
            label="Weekly off"
            value={form.weekly_off_day}
            onChange={(v) => setForm((f) => ({ ...f, weekly_off_day: v }))}
            options={WEEKDAY_OPTIONS}
            id="country-weekly-off"
          />
          {mode === "add" && (
            <Select
              label="Copy settings from"
              required
              value={form.copy_settings_from}
              onChange={(v) => setForm((f) => ({ ...f, copy_settings_from: v }))}
              options={sources}
              hint="Company settings and the company and drivers time rules."
              id="country-copy-from"
            />
          )}
          <TextField
            label="Map area"
            value={form.map_bounds}
            onChange={set("map_bounds")}
            hint="West, south, east, north (longitude, latitude), for the boundary check. Blank: no check."
            fieldClassName="sm:col-span-2"
            id="country-map-bounds"
          />
        </div>
        {formError && (
          <div className="mt-3 p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800" role="alert">
            {formError}
          </div>
        )}
      </Modal>
    </div>
  );
};
