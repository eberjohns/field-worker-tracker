import { useCallback, useEffect, useState } from "react";
import { ensureOk } from "../../ui";
import type { SiteOption, TimeRule } from "./timeRules";

export interface TimeRuleQuery {
  level?: string;
  worksite_id?: string;
  employee_id?: string;
  country?: string;
}

/** Active time rules the user may see (DEC-71), optionally of one level, site or person. */
export function useTimeRules(token: string | null, query: TimeRuleQuery) {
  const [rules, setRules] = useState<TimeRule[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const key = JSON.stringify(query);

  const reload = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams(
        Object.entries(JSON.parse(key) as Record<string, string | undefined>).filter(
          (e): e is [string, string] => Boolean(e[1]),
        ),
      );
      const res = await ensureOk(
        await fetch(`/api/v1/time-rules?${params}`, { headers: { Authorization: `Bearer ${token}` } }),
        "Could not load the time rules.",
      );
      setRules(await res.json());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the time rules.");
    } finally {
      setLoading(false);
    }
  }, [token, key]);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { rules, loading, error, reload };
}

/** Every worksite in the user's scope (paged by 500), for the Worksites picker and filter. */
export function useScopedSites(token: string | null) {
  const [sites, setSites] = useState<SiteOption[]>([]);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    (async () => {
      const all: SiteOption[] = [];
      try {
        for (let offset = 0; offset < 20000; offset += 500) {
          const res = await fetch(`/api/v1/worksites?limit=500&offset=${offset}`, {
            headers: { Authorization: `Bearer ${token}` },
          });
          if (!res.ok) break;
          const page = (await res.json()) as SiteOption[];
          all.push(...page);
          if (page.length < 500) break;
        }
      } finally {
        if (!cancelled) {
          setSites(all.sort((a, b) => a.job_number.localeCompare(b.job_number)));
          setLoading(false);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token]);
  return { sites, loading };
}
