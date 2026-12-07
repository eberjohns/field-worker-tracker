import React from "react";
import { Globe2 } from "lucide-react";

/**
 * DEC-73 (owner, 7 Dec 2026): assigning someone whose country differs from the worksite's is
 * allowed, with a warning. The server puts the text in the candidate's `warnings`.
 */
export function countryWarningOf(cand: { country_mismatch?: boolean; warnings?: string[] }): string | null {
  if (!cand.country_mismatch) return null;
  return cand.warnings?.find((w) => w.startsWith("Country differs")) ?? "Country differs from the worksite's.";
}

export const CountryMismatchNote: React.FC<{ cand: { country_mismatch?: boolean; warnings?: string[] } }> = ({ cand }) => {
  const text = countryWarningOf(cand);
  if (!text) return null;
  return (
    <div className="mt-0.5 flex items-start gap-1 text-[10px] font-semibold text-amber-700" data-testid="country-mismatch">
      <Globe2 className="mt-px h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{text}</span>
    </div>
  );
};
