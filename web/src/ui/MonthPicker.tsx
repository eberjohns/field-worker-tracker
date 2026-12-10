import React from "react";

import { MONTHS_LONG, type YearMonth } from "./dates";
import { Select } from "./Select";

export interface MonthPickerProps {
  value: YearMonth;
  onChange: (value: YearMonth) => void;
  /** Labels of the two fields. */
  monthLabel?: React.ReactNode;
  yearLabel?: React.ReactNode;
  /** Years offered, newest first (default: three years back to next year). */
  fromYear?: number;
  toYear?: number;
  disabled?: boolean;
  className?: string;
}

/** A calendar month: a month field and a year field (payroll runs are whole months, DEC-79). */
export const MonthPicker: React.FC<MonthPickerProps> = ({
  value,
  onChange,
  monthLabel = "Month",
  yearLabel = "Year",
  fromYear,
  toYear,
  disabled,
  className,
}) => {
  const thisYear = new Date().getFullYear();
  const last = Math.max(toYear ?? thisYear + 1, value.year);
  const first = Math.min(fromYear ?? thisYear - 3, value.year);
  const years: { value: string; label: string }[] = [];
  for (let y = last; y >= first; y -= 1) years.push({ value: String(y), label: String(y) });
  const months = MONTHS_LONG.map((name, i) => ({ value: String(i + 1), label: name }));
  return (
    <div className={`grid grid-cols-[2fr_1fr] gap-3 ${className ?? ""}`}>
      <Select
        label={monthLabel}
        value={String(value.month)}
        onChange={(v) => onChange({ year: value.year, month: Number(v) })}
        options={months}
        disabled={disabled}
      />
      <Select
        label={yearLabel}
        value={String(value.year)}
        onChange={(v) => onChange({ year: Number(v), month: value.month })}
        options={years}
        disabled={disabled}
      />
    </div>
  );
};
