import React, { useRef } from "react";
import { Search, X } from "lucide-react";
import { cn } from "./cn";

export interface SearchFieldProps {
  value: string;
  onChange: (value: string) => void;
  /** Read by screen readers; also the placeholder unless one is given. */
  label: string;
  placeholder?: string;
  /** A short result line under the field, e.g. "12 of 32 employees". */
  summary?: React.ReactNode;
  className?: string;
  id?: string;
}

/**
 * A search box (client feedback, 22 Dec 2026: the employee search was narrow, plain and had no
 * way to clear it). A search icon, the text, and a clear (x) button once there is text; Escape
 * clears too. 40px tall, like the page's other filter controls.
 */
export const SearchField: React.FC<SearchFieldProps> = ({ value, onChange, label, placeholder, summary, className, id }) => {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <div className={cn("min-w-0", className)}>
      <div className="relative flex items-center">
        <Search className="pointer-events-none absolute left-3 h-4 w-4 text-fw-text-subtle" aria-hidden="true" />
        <input
          ref={ref}
          id={id}
          type="search"
          role="searchbox"
          aria-label={label}
          placeholder={placeholder ?? label}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape" && value) {
              e.preventDefault();
              onChange("");
            }
          }}
          autoComplete="off"
          spellCheck={false}
          className="h-10 w-full rounded-lg border border-slate-300 bg-white pl-9 pr-10 text-sm text-slate-900 shadow-xs placeholder:text-slate-400 hover:border-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 [&::-webkit-search-cancel-button]:hidden"
        />
        {value && (
          <button
            type="button"
            aria-label="Clear search"
            title="Clear search (Esc)"
            onClick={() => {
              onChange("");
              ref.current?.focus();
            }}
            className="absolute right-2 flex h-6 w-6 items-center justify-center rounded-full text-slate-500 hover:bg-slate-100 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>
      {summary && (
        <div className="mt-1 text-xs text-slate-500" aria-live="polite">
          {summary}
        </div>
      )}
    </div>
  );
};
