/** Pure checks for the New / Edit accommodation form (owner, 7 Dec 2026). */
import { COUNTRIES } from "../countries";

export interface AccommodationDraft {
  code: string;
  name: string;
  address: string;
  latitude: string;
  longitude: string;
}

export interface AccommodationFormCheck {
  errors: Partial<Record<keyof AccommodationDraft, string>>;
  /** Not blocking: the point is outside every country's map area. */
  warning: string | null;
  location: { latitude: number; longitude: number } | null;
}

const inside = (lng: number, lat: number, b: readonly number[]) => lng >= b[0] && lng <= b[2] && lat >= b[1] && lat <= b[3];

export function checkAccommodationDraft(d: AccommodationDraft, mode: "create" | "edit"): AccommodationFormCheck {
  const errors: AccommodationFormCheck["errors"] = {};
  if (mode === "create" && !d.code.trim()) errors.code = "Enter a code.";
  if (mode === "create" && d.code.trim().length > 50) errors.code = "At most 50 characters.";
  if (!d.name.trim()) errors.name = "Enter a name.";

  const latText = d.latitude.trim();
  const lngText = d.longitude.trim();
  let location: AccommodationFormCheck["location"] = null;
  let warning: string | null = null;
  if (latText || lngText) {
    const lat = Number(latText);
    const lng = Number(lngText);
    if (!latText) errors.latitude = "Enter the latitude too, or clear both.";
    else if (Number.isNaN(lat) || lat < -90 || lat > 90) errors.latitude = "A number from -90 to 90.";
    if (!lngText) errors.longitude = "Enter the longitude too, or clear both.";
    else if (Number.isNaN(lng) || lng < -180 || lng > 180) errors.longitude = "A number from -180 to 180.";
    if (!errors.latitude && !errors.longitude) {
      location = { latitude: lat, longitude: lng };
      if (!COUNTRIES.some((c) => inside(lng, lat, c.mapBounds))) {
        const swapped = COUNTRIES.some((c) => inside(lat, lng, c.mapBounds));
        warning = swapped
          ? "This point is outside every country we cover, but would be inside one with latitude and longitude swapped. Check the order."
          : `This point is outside ${COUNTRIES.map((c) => c.shortName).join(" and ")}.`;
      }
    }
  }
  return { errors, warning, location };
}

/** Six decimals (about 10 cm) for a picked point. */
export const formatCoordinate = (v: number) => v.toFixed(6);
