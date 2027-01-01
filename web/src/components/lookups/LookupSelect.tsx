import React from "react";
import { useAuth } from "../../context/AuthContext";
import { lookupLoaded, useDesignationGrades, useLookup } from "../../features/lookups/useLookup";
import { gradeLevelRange, LIST_LABELS, selectOptions, type ListKey } from "../../features/lookups/lookupUtils";

interface Props {
  listKey: ListKey;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  disabled?: boolean;
  placeholder?: string;
  inputClassName?: string;
  id?: string;
  /**
   * Grade codes only: the designation chosen on the same form. A designation mapped to a grade
   * level offers that level and the adjacent ones (client feedback, 22 Dec 2026).
   */
  designation?: string | null;
  /** Designations only: list only the ones that fit this role (owner, 2 Jan 2027). */
  role?: string | null;
}

/**
 * Plain dropdown over a managed list (DEC-60; owner decision 23 Nov 2026: no adding from here).
 * Staff types are added by Admin in Settings > Managed Lists; grade codes come from active salary
 * revisions. The record's current value always stays selectable, marked "(not in list)" when it
 * has left the list.
 */
export const LookupSelect: React.FC<Props> = ({
  listKey,
  value,
  onChange,
  required,
  disabled,
  placeholder,
  inputClassName = "w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white focus:ring-2 focus:ring-indigo-500 focus:outline-none",
  id,
  designation,
  role,
}) => {
  const { token } = useAuth();
  const all = useLookup(listKey, token, listKey === "staff_grade_description" ? role : undefined);
  const byDesignation = listKey === "grade_code" && designation !== undefined;
  // The hook always runs (rules of hooks); its result is used only for a grade with a designation.
  const mapped = useDesignationGrades(byDesignation ? designation : null, token);
  const filtered = byDesignation && mapped?.filtered ? mapped : null;
  const values = filtered ? filtered.grade_codes : all;
  // The current value stays selectable; outside the designation's grades it is not "not in list".
  const options = selectOptions(listKey, values, value, lookupLoaded(listKey) && !filtered);
  const select = (
    <select
      id={id}
      required={required}
      disabled={disabled}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={`${inputClassName} ${disabled ? "bg-slate-100 text-slate-500 cursor-not-allowed" : ""}`}
    >
      <option value="">{placeholder ?? `Select ${LIST_LABELS[listKey]}`}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
  if (!filtered) return select;
  return (
    <div>
      {select}
      <p className="mt-1 text-[11px] text-slate-500" data-testid="grade-by-designation">
        {designation} is {filtered.grade_level}: showing {gradeLevelRange(filtered.grade_codes)}.
      </p>
    </div>
  );
};
