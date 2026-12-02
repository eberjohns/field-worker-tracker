import React, { useRef, useState } from "react";
import { Info, ListChecks, MoreHorizontal, Redo2, Undo2 } from "lucide-react";
import { HScroll, Menu, Popover, Tooltip, cn, type MenuEntry } from "../../ui";

// Compact planner header (owner, 1 Dec 2026), shared by the Operational and Base Planner.
// The top bar already names the page, so there is no in-page title; the description sits in an
// info tooltip. Row 1 is the toolbar (one line; it scrolls sideways on a phone instead of
// wrapping). Row 2 holds the actions (a "More" menu below md), status pills, the Legend popover
// and the info button. The header stays sticky so the grid gets the rest of the screen.

export interface PlannerAction {
  key: string;
  label: string;
  icon: React.ReactNode;
  onSelect: () => void;
  disabled?: boolean;
  /** The main action: filled button. */
  primary?: boolean;
  /** A toggle that is on (e.g. a tray that is open). */
  pressed?: boolean;
  title?: string;
}

export interface LegendItem {
  key: string;
  swatch: React.ReactNode;
  label: React.ReactNode;
}

export interface PlannerHeaderProps {
  /** What the page is for, shown from the info button. */
  description: React.ReactNode;
  /** Row 1: week navigation, view switch, filters, search, sort, undo/redo. */
  toolbar: React.ReactNode;
  actions?: PlannerAction[];
  /** Small status pills (draft mode, saving, view only), shown in row 2. */
  status?: React.ReactNode;
  legend: LegendItem[];
  /** Anything that must render outside the rows (dialogs owned by an action). */
  children?: React.ReactNode;
}

const actionClass = (a: PlannerAction) =>
  cn(
    "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-semibold transition",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 disabled:cursor-not-allowed disabled:opacity-50",
    a.primary
      ? "bg-indigo-600 text-white shadow-sm hover:bg-indigo-700"
      : a.pressed
        ? "border border-purple-300 bg-purple-100 text-purple-800"
        : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50",
  );

export const PlannerHeader: React.FC<PlannerHeaderProps> = ({ description, toolbar, actions = [], status, legend, children }) => {
  const legendRef = useRef<HTMLButtonElement>(null);
  const [legendOpen, setLegendOpen] = useState(false);
  const menuItems: MenuEntry[] = actions.map((a) => ({
    label: a.label,
    icon: a.icon,
    onSelect: a.onSelect,
    disabled: a.disabled,
  }));

  return (
    <header className="sticky top-0 z-20 border-b border-slate-200 bg-white px-3 py-2 md:px-6" data-planner-header>
      <HScroll className="items-center gap-2 py-0.5" aria-label="Planner controls">
        {toolbar}
      </HScroll>
      <div className="mt-1.5 flex items-center gap-2">
        {actions.length > 0 && (
          <>
            <div className="hidden min-w-0 flex-wrap items-center gap-2 md:flex">
              {actions.map((a) => (
                <button key={a.key} type="button" onClick={a.onSelect} disabled={a.disabled} title={a.title} aria-pressed={a.pressed} className={actionClass(a)}>
                  {a.icon}
                  {a.label}
                </button>
              ))}
            </div>
            <div className="md:hidden">
              <Menu
                label="More actions"
                items={menuItems}
                align="start"
                className="h-auto rounded-lg border border-slate-200 bg-white py-1.5 text-xs font-semibold text-slate-700"
                trigger={
                  <>
                    <MoreHorizontal className="h-3.5 w-3.5" />
                    More
                  </>
                }
              />
            </div>
          </>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {status}
          <button
            ref={legendRef}
            type="button"
            onClick={() => setLegendOpen((o) => !o)}
            aria-expanded={legendOpen}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
          >
            <ListChecks className="h-3.5 w-3.5 text-slate-500" />
            Legend
          </button>
          <Popover open={legendOpen} onClose={() => setLegendOpen(false)} anchorRef={legendRef} placement="bottom-end" role="dialog" className="w-72 p-3">
            <ul className="space-y-2 text-xs text-slate-600">
              {legend.map((item) => (
                <li key={item.key} className="flex items-center gap-2">
                  <span className="flex w-5 shrink-0 justify-center">{item.swatch}</span>
                  <span>{item.label}</span>
                </li>
              ))}
            </ul>
          </Popover>
          <Tooltip content={<span className="block max-w-xs">{description}</span>} side="bottom">
            <button
              type="button"
              aria-label="About this page"
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
            >
              <Info className="h-4 w-4" />
            </button>
          </Tooltip>
        </div>
      </div>
      {children}
    </header>
  );
};

/** Undo / Redo as two icon buttons with their labels in the tooltip. */
export const UndoRedo: React.FC<{
  onUndo: () => void;
  onRedo: () => void;
  canUndo: boolean;
  canRedo: boolean;
  undoLabel?: string | null;
  redoLabel?: string | null;
  busy?: boolean;
}> = ({ onUndo, onRedo, canUndo, canRedo, undoLabel, redoLabel, busy }) => {
  const btn =
    "rounded-md p-1.5 text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500";
  const undoTitle = undoLabel ? `Undo: ${undoLabel} (Ctrl+Z)` : "Nothing to undo (Ctrl+Z)";
  const redoTitle = redoLabel ? `Redo: ${redoLabel} (Ctrl+Y)` : "Nothing to redo (Ctrl+Y)";
  return (
    <div className="flex shrink-0 items-center rounded-lg border border-slate-200 bg-white p-0.5">
      <button type="button" onClick={onUndo} disabled={!canUndo || busy} title={undoTitle} aria-label={undoTitle} className={btn}>
        <UndoIcon />
      </button>
      <button type="button" onClick={onRedo} disabled={!canRedo || busy} title={redoTitle} aria-label={redoTitle} className={btn}>
        <RedoIcon />
      </button>
    </div>
  );
};

const UndoIcon = () => <Undo2 className="h-4 w-4" />;
const RedoIcon = () => <Redo2 className="h-4 w-4" />;

/** The shared toolbar control look (a bordered pill). */
export const toolbarBox = "flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1";
