import React, { useEffect, useState } from "react";
import { Search, X } from "lucide-react";
import { TextField, cn } from "../../ui";

interface EmployeeLite {
  id: string;
  tally_id: string;
  name: string;
  role: string;
}

interface Props {
  token: string | null;
  value: string;
  onChange: (id: string) => void;
  /** Shown for the current value before anything is searched (e.g. on an employee's page). */
  valueLabel?: string;
  error?: string;
  disabled?: boolean;
}

/** One employee, searched by Tally ID or name among the people the user can see. */
export const EmployeePicker: React.FC<Props> = ({ token, value, onChange, valueLabel, error, disabled }) => {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<EmployeeLite[]>([]);
  const [label, setLabel] = useState(valueLabel ?? "");

  useEffect(() => {
    if (!token || !value || label) return;
    let cancelled = false;
    fetch(`/api/v1/employees/${value}`, { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : null))
      .then((e: EmployeeLite | null) => {
        if (!cancelled && e) setLabel(`${e.tally_id} · ${e.name}`);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [token, value, label]);

  useEffect(() => {
    if (!token || q.trim().length < 2) {
      setResults([]);
      return;
    }
    const t = window.setTimeout(async () => {
      try {
        const res = await fetch(`/api/v1/employees?is_active=true&limit=20&q=${encodeURIComponent(q.trim())}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) setResults(await res.json());
      } catch {
        setResults([]);
      }
    }, 250);
    return () => window.clearTimeout(t);
  }, [token, q]);

  if (value && label) {
    return (
      <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
        <span className="font-medium text-slate-800">{label}</span>
        {!disabled && (
          <button
            type="button"
            aria-label="Change employee"
            onClick={() => {
              onChange("");
              setLabel("");
            }}
            className="text-slate-400 hover:text-slate-700"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    );
  }
  return (
    <div className="space-y-1">
      <TextField
        size="sm"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Tally ID or name (2+ letters)"
        leading={<Search className="h-3.5 w-3.5" />}
        aria-label="Search employees"
        error={error}
        disabled={disabled}
      />
      {results.length > 0 && (
        <ul className={cn("max-h-40 overflow-y-auto rounded-lg border border-slate-200 divide-y divide-slate-100")}>
          {results.map((e) => (
            <li key={e.id}>
              <button
                type="button"
                onClick={() => {
                  onChange(e.id);
                  setLabel(`${e.tally_id} · ${e.name}`);
                  setQ("");
                  setResults([]);
                }}
                className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs hover:bg-slate-50"
              >
                <span className="font-mono text-slate-800">{e.tally_id}</span>
                <span className="text-slate-600">{e.name}</span>
                <span className="ml-auto text-[10px] text-slate-400">{e.role}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
