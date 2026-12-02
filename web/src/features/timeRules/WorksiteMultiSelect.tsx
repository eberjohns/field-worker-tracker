import React, { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { Select, TextField, cn } from "../../ui";
import { filterSites, jobKind, type SiteOption } from "./timeRules";

const KINDS = [
  { value: "A", label: "A · outdoor" },
  { value: "B", label: "B · indoor" },
  { value: "C", label: "C · water feature" },
];

interface Props {
  sites: SiteOption[];
  loading?: boolean;
  value: string[];
  onChange: (ids: string[]) => void;
  error?: string;
}

/** Worksites for a Worksites rule: filter by job kind, group, zone or search, then tick sites
 *  (or "Select all shown"). Only worksites in the user's scope are listed (DEC-57). */
export const WorksiteMultiSelect: React.FC<Props> = ({ sites, loading, value, onChange, error }) => {
  const [kinds, setKinds] = useState<string[]>([]);
  const [groupId, setGroupId] = useState("");
  const [zoneId, setZoneId] = useState("");
  const [q, setQ] = useState("");
  const selected = useMemo(() => new Set(value), [value]);

  const groups = useMemo(() => options(sites, "group_id", "group_name"), [sites]);
  const zones = useMemo(() => options(sites, "zone_id", "zone_name"), [sites]);
  const shown = useMemo(() => filterSites(sites, { kinds, groupId, zoneId, q }), [sites, kinds, groupId, zoneId, q]);
  const allShownSelected = shown.length > 0 && shown.every((s) => selected.has(s.id));

  const toggle = (id: string) => onChange(selected.has(id) ? value.filter((v) => v !== id) : [...value, id]);
  const selectShown = () => {
    const next = new Set(value);
    if (allShownSelected) shown.forEach((s) => next.delete(s.id));
    else shown.forEach((s) => next.add(s.id));
    onChange([...next]);
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Job kind">
        {KINDS.map((k) => {
          const on = kinds.includes(k.value);
          return (
            <button
              key={k.value}
              type="button"
              aria-pressed={on}
              onClick={() => setKinds(on ? kinds.filter((x) => x !== k.value) : [...kinds, k.value])}
              className={cn(
                "rounded-full border px-2.5 py-0.5 text-xs font-medium transition",
                on ? "border-indigo-300 bg-indigo-50 text-indigo-700" : "border-slate-200 text-slate-600 hover:bg-slate-50",
              )}
            >
              {k.label}
            </button>
          );
        })}
      </div>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <Select size="sm" value={groupId} onChange={setGroupId} options={groups} placeholder="All groups" aria-label="Group" />
        <Select size="sm" value={zoneId} onChange={setZoneId} options={zones} placeholder="All zones" aria-label="Zone" />
        <TextField size="sm" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Job number or name" leading={<Search className="h-3.5 w-3.5" />} aria-label="Search worksites" />
      </div>
      <div className="flex items-center justify-between text-xs text-slate-500">
        <span>
          {value.length} selected · {shown.length} shown
        </span>
        <button type="button" onClick={selectShown} disabled={shown.length === 0} className="font-medium text-indigo-600 hover:underline disabled:text-slate-300">
          {allShownSelected ? "Unselect all shown" : "Select all shown"}
        </button>
      </div>
      <div className={cn("max-h-48 overflow-y-auto rounded-lg border divide-y divide-slate-100", error ? "border-rose-300" : "border-slate-200")}>
        {loading ? (
          <p className="p-3 text-xs text-slate-400">Loading worksites…</p>
        ) : shown.length === 0 ? (
          <p className="p-3 text-xs text-slate-400">No worksites match.</p>
        ) : (
          shown.map((s) => (
            <label key={s.id} className="flex cursor-pointer items-center gap-2 px-3 py-1.5 text-xs hover:bg-slate-50">
              <input type="checkbox" checked={selected.has(s.id)} onChange={() => toggle(s.id)} />
              <span className="font-mono text-slate-800">{s.job_number}</span>
              <span className="truncate text-slate-600">{s.job_name}</span>
              <span className="ml-auto shrink-0 text-[10px] text-slate-400">
                {jobKind(s.job_number)} · {s.group_name ?? ""}
                {s.zone_name ? ` / ${s.zone_name}` : ""}
              </span>
            </label>
          ))
        )}
      </div>
      {error && <p className="text-xs text-rose-600">{error}</p>}
    </div>
  );
};

function options(sites: SiteOption[], idKey: "group_id" | "zone_id", nameKey: "group_name" | "zone_name") {
  const seen = new Map<string, string>();
  for (const s of sites) {
    const id = s[idKey];
    if (id && !seen.has(id)) seen.set(id, s[nameKey] ?? id);
  }
  return [...seen.entries()].sort((a, b) => a[1].localeCompare(b[1])).map(([value, label]) => ({ value, label }));
}
