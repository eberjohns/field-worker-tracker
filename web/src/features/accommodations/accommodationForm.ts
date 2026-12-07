/** Pure checks for the New / Edit accommodation form (owner, 7 Dec 2026). */

export interface AccommodationDraft {
  code: string;
  name: string;
  address: string;
}

export type AccommodationErrors = Partial<Record<keyof AccommodationDraft, string>>;

/**
 * Code (new only) and name are needed. There is no location field: the map point comes from the
 * boundary drawn next (owner, 7 Dec 2026).
 */
export function checkAccommodationDraft(d: AccommodationDraft, mode: "create" | "edit"): AccommodationErrors {
  const errors: AccommodationErrors = {};
  if (mode === "create" && !d.code.trim()) errors.code = "Enter a code.";
  if (mode === "create" && d.code.trim().length > 50) errors.code = "At most 50 characters.";
  if (!d.name.trim()) errors.name = "Enter a name.";
  return errors;
}
