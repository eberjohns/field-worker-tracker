/**
 * A day is approved or rejected only after its scheduled end plus grace, in the employee's
 * country time (client feedback, 22 Dec 2026). The server sends `decision_opens_at` and
 * refuses earlier decisions (409 DAY_NOT_OVER); the screens wait for it and say when.
 */

/** Why the day can't be decided yet, or null when it can. */
export function decisionWait(
  opensAt: string | null | undefined,
  timeZone: string | null | undefined,
  now: Date = new Date(),
): string | null {
  if (!opensAt) return null;
  const at = new Date(opensAt);
  if (Number.isNaN(at.getTime()) || now >= at) return null;
  const zone = timeZone || "Asia/Dubai";
  const time = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: zone }).format(at);
  const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: zone }).format(at);
  const city = zone.split("/").pop()?.replace(/_/g, " ") ?? zone;
  return `Can be decided from ${time} ${city} time on ${day}, after the scheduled end and grace.`;
}
