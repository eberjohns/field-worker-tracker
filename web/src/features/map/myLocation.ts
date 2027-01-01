/**
 * "My Location" (owner, 7 Dec 2026): a desktop without GPS gets only a guess from its internet
 * connection, often far away (another country). Move the map only to a position that is precise
 * enough and inside a country we cover; otherwise say why.
 */
import { activeCountries } from "../countries";

/** Coarser than this (metres) is an internet-based guess, not the device's real place. */
export const MAX_ACCURACY_M = 2000;

export type LocationVerdict = { ok: true } | { ok: false; reason: string };

const inside = (lng: number, lat: number, b: readonly number[]) => lng >= b[0] && lng <= b[2] && lat >= b[1] && lat <= b[3];

/**
 * `allowOutside`: the company setting `allow_outside_locations_for_testing` is on (client
 * feedback 22 Dec 2026): any place is fine, only a rough position is still refused.
 */
export function judgeDevicePosition(
  lng: number,
  lat: number,
  accuracyM: number | null | undefined,
  allowOutside = false,
): LocationVerdict {
  const countries = activeCountries();
  const covered = countries.map((c) => c.shortName).join(" or ");
  const boxed = countries.filter((c) => c.mapBounds);
  if (!allowOutside && boxed.length && !boxed.some((c) => c.mapBounds && inside(lng, lat, c.mapBounds))) {
    return {
      ok: false,
      reason: `Your device reported a place outside ${covered}. On a computer without GPS that is usually a guess from the internet connection. Search for the place instead.`,
    };
  }
  if (accuracyM != null && accuracyM > MAX_ACCURACY_M) {
    const km = Math.round(accuracyM / 1000);
    return {
      ok: false,
      reason: `Your device only knows its place to within about ${km} km, too rough to draw a boundary. Search for the place instead, or use a phone or laptop with location turned on.`,
    };
  }
  return { ok: true };
}
