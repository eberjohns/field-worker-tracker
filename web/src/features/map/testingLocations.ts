import { REFERENCE_STALE_MS, useApi } from "../../api/apiCache";

/** The company setting that allows places outside every country's map area, for testing
 *  (client feedback 22 Dec 2026; owner 3 Jan 2027). Global, off by default. */
export const TESTING_LOCATIONS_KEY = "allow_outside_locations_for_testing";

interface SettingRow {
  setting_key: string;
  country: string | null;
  value: unknown;
}

export function isOn(value: unknown): boolean {
  if (typeof value === "boolean") return value;
  return ["true", "1", "yes"].includes(String(value ?? "").trim().toLowerCase());
}

/** True while the testing setting is on (read from the resolved company settings). */
export function outsideLocationsAllowed(rows: readonly SettingRow[] | undefined): boolean {
  const row = rows?.find((r) => r.setting_key === TESTING_LOCATIONS_KEY && r.country === null);
  return isOn(row?.value);
}

export function useOutsideLocationsAllowed(): boolean {
  const q = useApi<SettingRow[]>("/api/v1/settings", { staleTime: REFERENCE_STALE_MS });
  return outsideLocationsAllowed(q.data);
}
