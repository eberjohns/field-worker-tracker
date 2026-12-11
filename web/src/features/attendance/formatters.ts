import { DEFAULT_COUNTRY, timeZoneFor } from "../countries";
import * as dates from "../../ui/dates";

/**
 * Format minutes as HH:MM
 * e.g. 510 -> "08:30", 0 -> "00:00"
 */
export function formatMinutes(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined || isNaN(minutes)) {
    return "-";
  }
  const isNeg = minutes < 0;
  const abs = Math.abs(minutes);
  const h = Math.floor(abs / 60);
  const m = abs % 60;
  const padH = String(h).padStart(2, "0");
  const padM = String(m).padStart(2, "0");
  return `${isNeg ? "-" : ""}${padH}:${padM}`;
}

/**
 * Format signed variation in minutes
 * e.g. -30 -> "-00:30", +30 -> "+00:30", 0 -> "00:00"
 */
export function formatSignedMinutes(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined || isNaN(minutes)) {
    return "-";
  }
  if (minutes === 0) {
    return "00:00";
  }
  const isNeg = minutes < 0;
  const abs = Math.abs(minutes);
  const h = Math.floor(abs / 60);
  const m = abs % 60;
  const padH = String(h).padStart(2, "0");
  const padM = String(m).padStart(2, "0");
  return `${isNeg ? "-" : "+"}${padH}:${padM}`;
}

/**
 * A time of the employee's day as "HH:MM".
 *
 * A planned time ("07:00:00") is already local and is shown as it is. An actual time is an
 * instant (ISO, from the API): it is shown in `timeZone`, the employee's own country zone
 * (`record.time_zone`), never UTC or the viewing computer's zone (client feedback, 11 Dec 2026).
 * Without a zone, the default country's is used.
 */
export function formatTime(timeStr: string | null | undefined, timeZone?: string | null): string {
  if (!timeStr) return "-";
  if (timeStr.includes("T")) {
    return dates.formatZonedTime(timeStr, timeZone || timeZoneFor(DEFAULT_COUNTRY)) || "-";
  }
  const parts = timeStr.split(":");
  if (parts.length >= 2) {
    return `${parts[0].padStart(2, "0")}:${parts[1].padStart(2, "0")}`;
  }
  return timeStr;
}

/**
 * Format date string "YYYY-MM-DD"
 */
export function formatDate(dateStr: string | null | undefined): string {
  if (!dateStr) return "-";
  try {
    const [y, m, d] = dateStr.split("-").map(Number);
    const date = new Date(Date.UTC(y, m - 1, d));
    return date.toLocaleDateString("en-GB", {
      weekday: "short",
      day: "2-digit",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
  } catch {
    return dateStr;
  }
}

/** An instant as "11 Dec 2026, 07:04 Dubai": comments, versions, calculation time. */
export function formatDateTimeIn(iso: string | null | undefined, timeZone: string): string {
  const text = dates.formatZonedDateTime(iso, timeZone);
  return text ? `${text} ${dates.zoneCity(timeZone)}` : "-";
}
