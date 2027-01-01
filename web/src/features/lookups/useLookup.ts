import { useEffect, useReducer, useState } from "react";
import { addOutcome, designationFits, type AddOutcome, type FilterOption, type ListKey, type LookupValue } from "./lookupUtils";

// One shared copy of each list for the whole app, so a staff type added in Settings shows up in
// every open form at once (DEC-60).
const cache = new Map<ListKey, LookupValue[]>();
const pending = new Map<ListKey, Promise<void>>();
const listeners = new Map<ListKey, Set<() => void>>();

function notify(listKey: ListKey) {
  listeners.get(listKey)?.forEach((fn) => fn());
}

function authHeaders(token: string | null | undefined): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** Reload one list (its active values). */
export function refreshLookup(listKey: ListKey, token: string | null | undefined): Promise<void> {
  const running = pending.get(listKey);
  if (running) return running;
  const p = fetch(`/api/v1/lookups/${listKey}`, { headers: authHeaders(token) })
    .then((res) => (res.ok ? res.json() : []))
    .then((data: unknown) => {
      cache.set(listKey, Array.isArray(data) ? (data as LookupValue[]) : []);
      notify(listKey);
    })
    .catch((err) => console.error(`Failed to load list ${listKey}`, err))
    .finally(() => pending.delete(listKey));
  pending.set(listKey, p);
  return p;
}

/** True once the list has been loaded at least once. */
export function lookupLoaded(listKey: ListKey): boolean {
  return cache.has(listKey);
}

/** The loaded rows of a list (active and not), or [] before it loads. */
export function lookupRows(listKey: ListKey): LookupValue[] {
  return cache.get(listKey) ?? [];
}

/**
 * Active values of a managed list, for dropdowns. With ``role``, designations are limited to the
 * ones that fit it (owner, 2 Jan 2027).
 */
export function useLookup(listKey: ListKey, token: string | null | undefined, role?: string | null): string[] {
  const [, rerender] = useReducer((x: number) => x + 1, 0);
  useEffect(() => {
    let set = listeners.get(listKey);
    if (!set) {
      set = new Set();
      listeners.set(listKey, set);
    }
    set.add(rerender);
    if (!cache.has(listKey)) void refreshLookup(listKey, token);
    return () => {
      set?.delete(rerender);
    };
  }, [listKey, token]);
  return (cache.get(listKey) ?? [])
    .filter((v) => v.is_active && (role == null || designationFits(role, v.roles)))
    .map((v) => v.value);
}

/** POST a new staff type (Admin, Settings); on success every open dropdown reloads. */
export async function addLookupValue(
  listKey: ListKey,
  token: string | null | undefined,
  value: string,
  confirmNearMatch: boolean,
): Promise<AddOutcome> {
  try {
    const res = await fetch(`/api/v1/lookups/${listKey}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders(token) },
      body: JSON.stringify({ value, confirm_near_match: confirmNearMatch }),
    });
    const body = await res.json().catch(() => ({}));
    const outcome = addOutcome(res.status, body);
    if (outcome.kind === "added") await refreshLookup(listKey, token);
    return outcome;
  } catch {
    return { kind: "error", message: "Could not add the value." };
  }
}

/**
 * Options for a staff type or grade filter: the distinct values present in the data being
 * filtered, retired ones flagged (owner, 1 Dec 2026). Create and edit dropdowns use useLookup.
 */
export function useFilterOptions(
  listKey: ListKey,
  source: "employees" | "job_items",
  token: string | null | undefined,
  worksiteId?: string,
): FilterOption[] {
  const [options, setOptions] = useState<FilterOption[]>([]);
  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    const params = new URLSearchParams({ source });
    if (worksiteId) params.set("worksite_id", worksiteId);
    fetch(`/api/v1/lookups/${listKey}/filter-options?${params.toString()}`, { headers: authHeaders(token) })
      .then((res) => (res.ok ? res.json() : []))
      .then((data: unknown) => {
        if (!cancelled) setOptions(Array.isArray(data) ? (data as FilterOption[]) : []);
      })
      .catch((err) => console.error(`Failed to load filter options for ${listKey}`, err));
    return () => {
      cancelled = true;
    };
  }, [listKey, source, token, worksiteId]);
  return options;
}

export interface DesignationGrades {
  designation: string | null;
  grade_level: string | null;
  grade_codes: string[];
  filtered: boolean;
}

/**
 * The grade codes to offer for a designation (client feedback, 22 Dec 2026): its grade level and
 * the adjacent ones, e.g. Team Leader -> G3 offers G2, G3 and G4. Null until loaded; a designation
 * with no level comes back unfiltered (every active grade).
 */
export function useDesignationGrades(
  designation: string | null | undefined,
  token: string | null | undefined,
): DesignationGrades | null {
  const [result, setResult] = useState<DesignationGrades | null>(null);
  useEffect(() => {
    let live = true;
    setResult(null);
    const qs = designation ? `?designation=${encodeURIComponent(designation)}` : "";
    fetch(`/api/v1/lookups/grade_code/for-designation${qs}`, { headers: authHeaders(token) })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: DesignationGrades | null) => {
        if (live) setResult(data);
      })
      .catch(() => {
        if (live) setResult(null);
      });
    return () => {
      live = false;
    };
  }, [designation, token]);
  return result;
}
