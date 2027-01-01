import React, { useCallback, useEffect, useState } from "react";
import { EmptyState, problemFromBody, useDialogs } from "../../ui";
import { ListChecks } from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import { AddLookupValueForm } from "../../components/lookups/AddLookupValueForm";
import { refreshLookup, useLookup } from "./useLookup";
import {
  EMPLOYEE_ROLES,
  LIST_LABELS,
  canManageLists,
  deactivateLines,
  gradeLevels,
  type ListKey,
  type LookupUsage,
  type LookupValue,
} from "./lookupUtils";

/** "SUPERINTENDENT" -> "Superintendent". */
const roleName = (role: string) => role.charAt(0) + role.slice(1).toLowerCase();

const SOURCE_LABEL: Record<string, string> = {
  SEED: "Seed / existing data",
  SCREEN: "Added in Settings",
  IMPORT: "Added by import (before 23 Nov 2026)",
  REVISION: "Active salary revision",
  IN_USE: "In use, not in list",
};

/**
 * Settings → Managed lists (DEC-60, owner decision 23 Nov 2026). Staff types: Admin adds,
 * deactivates and reactivates; others read. Grade codes: read-only, they follow the active salary
 * revisions.
 */
export const ManagedListsPanel: React.FC = () => {
  const { token, user } = useAuth();
  const dialogs = useDialogs();
  const [listKey, setListKey] = useState<ListKey>("staff_grade_description");
  const [rows, setRows] = useState<LookupValue[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await fetch(`/api/v1/lookups/${listKey}?include_inactive=true`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error();
      setRows(await res.json());
      setError(null);
    } catch {
      setError("Could not load the list.");
    }
  }, [listKey, token]);

  const canEdit = canManageLists(user?.role) && listKey === "staff_grade_description";
  const isDesignations = listKey === "staff_grade_description";
  const levels = gradeLevels(useLookup("grade_code", token));

  // Map a designation to a grade level (client feedback, 22 Dec 2026): its grade dropdowns then
  // offer that level and the adjacent ones.
  const setLevel = async (row: LookupValue, level: string) => {
    if (!row.id || row.version === null) return;
    setBusyId(row.id);
    setError(null);
    try {
      const res = await fetch(`/api/v1/lookups/staff_grade_description/${row.id}/grade-level`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ grade_level: level || null, version: row.version }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(problemFromBody(res.status, body, "Update failed.").message);
      setNotice(level ? `${row.value} is now ${level}: its grade dropdowns offer ${level} and the adjacent grades.` : `${row.value} offers every grade again.`);
      await load();
    } catch (e: any) {
      setError(e.message || "Update failed.");
    } finally {
      setBusyId(null);
    }
  };

  // The roles a designation fits (owner, 2 Jan 2027): the new-employee form lists it only for them.
  const setRoles = async (row: LookupValue, roles: string[]) => {
    if (!row.id || row.version === null) return;
    setBusyId(row.id);
    setError(null);
    try {
      const res = await fetch(`/api/v1/lookups/staff_grade_description/${row.id}/roles`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ roles, version: row.version }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(problemFromBody(res.status, body, "Update failed.").message);
      setNotice(
        roles.length
          ? `${row.value} is now for: ${roles.map(roleName).join(", ")}.`
          : `${row.value} is offered for every role again.`,
      );
      await load();
      await refreshLookup("staff_grade_description", token);
    } catch (e: any) {
      setError(e.message || "Update failed.");
    } finally {
      setBusyId(null);
    }
  };

  useEffect(() => {
    void load();
  }, [load]);

  const toggle = async (row: LookupValue) => {
    if (!row.id || row.version === null) return;
    const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    if (row.is_active) {
      // Before retiring: what uses it, and refuse the last active value (owner, 1 Dec 2026).
      setBusyId(row.id);
      let usage: LookupUsage | null = null;
      try {
        const res = await fetch(`/api/v1/lookups/${listKey}/${row.id}/usage`, { headers: auth });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(problemFromBody(res.status, body, "Could not check where it is used.").message);
        usage = body as LookupUsage;
      } catch (e: any) {
        setError(e.message || "Could not check where it is used.");
      } finally {
        setBusyId(null);
      }
      if (!usage) return;
      if (usage.is_last_active) {
        setError(`'${row.value}' is the last active staff type. Add another one before deactivating it.`);
        return;
      }
      const ok = await dialogs.confirm({
        title: `Deactivate '${row.value}'?`,
        message: (
          <ul className="list-disc space-y-1 pl-4">
            {deactivateLines(usage).map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        ),
        confirmLabel: "Deactivate",
      });
      if (!ok) return;
    }
    setBusyId(row.id);
    try {
      const res = await fetch(`/api/v1/lookups/${listKey}/${row.id}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ is_active: !row.is_active, version: row.version }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(problemFromBody(res.status, body, "Update failed.").message);
      await load();
      await refreshLookup(listKey, token);
    } catch (e: any) {
      setError(e.message || "Update failed.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-6 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
            <ListChecks className="w-4 h-4 text-indigo-600" /> Managed lists
          </h3>
          <p className="text-xs text-slate-500 max-w-2xl">
            Values offered in every Staff Grade Description and Grade Code dropdown (DEC-60).
            {listKey === "staff_grade_description"
              ? " Only an Admin adds staff types, here. Deactivating one takes it out of the dropdowns; records that already use it keep it. Values are never deleted, and imports never add one."
              : " Grade codes come from salary revisions: the list is every grade with a line in an active revision. To add a grade, add a line for it to a revision."}
          </p>
        </div>
        <div className="flex rounded-lg border border-slate-200 overflow-hidden text-xs font-medium">
          {(Object.keys(LIST_LABELS) as ListKey[]).map((k) => (
            <button
              key={k}
              type="button"
              onClick={() => {
                setListKey(k);
                setNotice(null);
              }}
              className={`px-3 py-1.5 ${listKey === k ? "bg-indigo-600 text-white" : "bg-white text-slate-600 hover:bg-slate-50"}`}
            >
              {LIST_LABELS[k]}
            </button>
          ))}
        </div>
      </div>

      <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
        <span className="font-semibold text-slate-700">Deactivate means retired:</span> it can&apos;t be chosen for
        new records; existing records keep it. Filters still list a retired value, marked &quot;(retired)&quot;.
      </p>
      {isDesignations && (
        <p className="rounded-lg border border-indigo-100 bg-indigo-50 px-3 py-2 text-xs text-indigo-900">
          <span className="font-semibold">Grade level:</span> map a designation to its grade (for example Team Leader
          to G3) and its Grade Code dropdowns offer only that grade and the adjacent ones (G2, G3 and G4). Without a
          level, every grade is offered. <span className="font-semibold">Roles:</span> tick the roles a designation is
          for; the new-employee form lists it only for them, and the API and the import refuse other pairs. None
          ticked: every role.
        </p>
      )}

      {canEdit && (
        <div className="max-w-md">
          <AddLookupValueForm
            key={listKey}
            listKey={listKey}
            onAdded={(value, existed) => {
              setNotice(existed ? `'${value}' is already in the list.` : `Added ${value}.`);
              void load();
            }}
          />
        </div>
      )}
      {notice && <div className="text-xs text-emerald-700">{notice}</div>}
      {error && <div className="text-xs text-rose-700">{error}</div>}

      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="bg-slate-50 text-slate-500 uppercase text-[10px] tracking-wider">
            <tr>
              <th className="px-3 py-2 text-left">Value</th>
              {isDesignations && <th className="px-3 py-2 text-left">Grade level</th>}
              {isDesignations && <th className="px-3 py-2 text-left">Roles</th>}
              <th className="px-3 py-2 text-left">Source</th>
              <th className="px-3 py-2 text-left">Status</th>
              {canEdit && <th className="px-3 py-2 text-right">Action</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((r) => (
              <tr key={`${r.id ?? "in-use"}-${r.value}`} className={r.is_active ? "" : "text-slate-400"}>
                <td className={`px-3 py-2 ${listKey === "grade_code" ? "font-mono" : ""}`}>{r.value}</td>
                {isDesignations && (
                  <td className="px-3 py-2">
                    {canEdit && r.id ? (
                      <select
                        aria-label={`Grade level for ${r.value}`}
                        value={r.grade_level ?? ""}
                        disabled={busyId === r.id}
                        onChange={(e) => void setLevel(r, e.target.value)}
                        className="border border-slate-300 rounded px-2 py-1 font-mono bg-white"
                      >
                        <option value="">Any grade</option>
                        {[...new Set([...levels, ...(r.grade_level ? [r.grade_level] : [])])].map((lv) => (
                          <option key={lv} value={lv}>
                            {lv}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="font-mono">{r.grade_level ?? "Any"}</span>
                    )}
                  </td>
                )}
                {isDesignations && (
                  <td className="px-3 py-2" data-testid={`roles-${r.value}`}>
                    {canEdit && r.id ? (
                      <div className="flex flex-wrap gap-x-3 gap-y-1">
                        {EMPLOYEE_ROLES.map((role) => {
                          const current = r.roles ?? [];
                          return (
                            <label key={role} className="inline-flex items-center gap-1 whitespace-nowrap">
                              <input
                                type="checkbox"
                                aria-label={`${roleName(role)} for ${r.value}`}
                                checked={current.includes(role)}
                                disabled={busyId === r.id}
                                onChange={(e) =>
                                  void setRoles(
                                    r,
                                    EMPLOYEE_ROLES.filter((x) =>
                                      x === role ? e.target.checked : current.includes(x),
                                    ),
                                  )
                                }
                              />
                              {roleName(role)}
                            </label>
                          );
                        })}
                      </div>
                    ) : (
                      <span>{r.roles?.length ? r.roles.map(roleName).join(", ") : "Every role"}</span>
                    )}
                  </td>
                )}
                <td className="px-3 py-2">{SOURCE_LABEL[r.source] ?? r.source}</td>
                <td className="px-3 py-2">{r.is_active ? "Active" : "Retired"}</td>
                {canEdit && (
                  <td className="px-3 py-2 text-right">
                    {r.id && (
                      <button
                        type="button"
                        disabled={busyId === r.id}
                        onClick={() => void toggle(r)}
                        className="px-2 py-1 border border-slate-300 rounded hover:bg-slate-50 disabled:opacity-50"
                      >
                        {r.is_active ? "Deactivate" : "Reactivate"}
                      </button>
                    )}
                  </td>
                )}
              </tr>
            ))}
            {rows.length === 0 && !error && (
              <tr>
                <td colSpan={(canEdit ? 4 : 3) + (isDesignations ? 1 : 0)}>
                  <EmptyState compact title="No values yet." />
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
