/**
 * Worksite Schedule tab (Batch 10 C, docs/design/mockups/10c-worksite-calendar.png).
 *
 * One request per month or week shown (GET /worksites/{id}/calendar). The Job Items filter
 * recomputes statuses and cards in the browser from the per-item figures (features/schedule).
 * Money is never shown here.
 */
import React, { useMemo, useState } from "react";
import { Link } from "@tanstack/react-router";
import { AlertTriangle, CalendarCheck2, CalendarClock, CalendarDays, CheckCircle2, ChevronLeft, ChevronRight } from "lucide-react";
import { useApi } from "../../api/apiCache";
import { AlertBanner, Badge, cn, describeError, EmptyState, IconButton, Select, SidePanel, Skeleton, Tooltip } from "../../ui";
import {
  STATUS_HELP,
  STATUS_LABEL,
  STATUS_ORDER,
  addDays,
  filterDay,
  fmtH,
  mondayOf,
  monthGrid,
  monthRange,
  parseIso,
  periodTotals,
  shiftMonth,
  weekDays,
  type CalendarItem,
  type CalendarResponse,
  type DayStatus,
  type DayView,
} from "../../features/schedule/calendar";

/** Roles that can open the Operational Planner (same as the menu). */
const PLANNER_ROLES = ["ADMIN", "ENGINEER", "SUPERINTENDENT", "SUPERVISOR"];

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** Cell, text and legend colours per status (tokens only). */
const TONE: Record<DayStatus, { cell: string; text: string; dot: string; badge: "success" | "warning" | "danger" | "neutral" }> = {
  DONE: { cell: "bg-fw-success-soft/40", text: "text-fw-success", dot: "bg-fw-success", badge: "success" },
  COVERED: { cell: "bg-fw-surface", text: "text-fw-success-text/80", dot: "bg-fw-success-muted", badge: "success" },
  PARTLY_COVERED: {
    cell: "bg-fw-warning-soft ring-1 ring-inset ring-fw-warning/30",
    text: "text-fw-warning-text",
    dot: "bg-fw-warning",
    badge: "warning",
  },
  GAP: { cell: "bg-fw-danger-soft ring-1 ring-inset ring-fw-danger/30", text: "text-fw-danger", dot: "bg-fw-danger", badge: "danger" },
  NOT_APPLICABLE: { cell: "bg-fw-surface", text: "text-fw-text-subtle", dot: "bg-fw-border-strong", badge: "neutral" },
};

const monthTitle = (month: string) =>
  parseIso(`${month}-01`).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const dayTitle = (d: string) =>
  parseIso(d).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const shortDay = (d: string) => parseIso(d).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const itemLabel = (i: CalendarItem | undefined) =>
  i ? [i.sub_item_code, i.staff_grade_description].filter(Boolean).join(" ") : "Job item";

export interface ScheduleCalendarProps {
  worksiteId: string;
  role?: string | null;
  /** Today in the site's country (YYYY-MM-DD); the server's value wins once loaded. */
  initialToday?: string;
}

export const ScheduleCalendar: React.FC<ScheduleCalendarProps> = ({ worksiteId, role, initialToday }) => {
  const today0 = initialToday ?? new Date().toISOString().slice(0, 10);
  const [view, setView] = useState<"month" | "week">("month");
  const [month, setMonth] = useState(today0.slice(0, 7));
  const [weekStart, setWeekStart] = useState(mondayOf(today0));
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [openDay, setOpenDay] = useState<string | null>(null);

  const range = view === "month" ? monthRange(month) : { from: weekStart, to: addDays(weekStart, 6) };
  const { data, error, isLoading } = useApi<CalendarResponse>(
    `/api/v1/worksites/${worksiteId}/calendar?from_date=${range.from}&to_date=${range.to}`,
  );
  const today = data?.today ?? today0;
  const items = data?.items ?? [];
  const itemById = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);
  const views = useMemo(() => {
    const selected = hidden.size === 0 ? null : new Set(items.map((i) => i.id).filter((id) => !hidden.has(id)));
    const m = new Map<string, DayView>();
    for (const d of data?.days ?? []) m.set(d.date, filterDay(d, today, selected));
    return m;
  }, [data, items, today, hidden]);
  const totals = periodTotals([...views.values()]);

  const monthOptions = useMemo(() => {
    const base = today0.slice(0, 7);
    const opts = Array.from({ length: 25 }, (_, i) => shiftMonth(base, i - 12));
    if (!opts.includes(month)) opts.push(month);
    return opts.sort().map((m) => ({ value: m, label: monthTitle(m) }));
  }, [today0, month]);

  const switchView = (next: "month" | "week") => {
    if (next === view) return;
    if (next === "week") {
      const anchor = today.slice(0, 7) === month ? today : `${month}-01`;
      setWeekStart(mondayOf(anchor));
    } else {
      setMonth(weekStart.slice(0, 7));
    }
    setView(next);
  };
  const step = (n: number) => (view === "month" ? setMonth(shiftMonth(month, n)) : setWeekStart(addDays(weekStart, 7 * n)));

  const cards = [
    { label: "Required hours", value: fmtH(totals.required), icon: <CalendarDays className="h-4 w-4" />, tone: "bg-fw-success-soft text-fw-success" },
    { label: "Planned hours", value: fmtH(totals.planned), icon: <CalendarClock className="h-4 w-4" />, tone: "bg-fw-success-soft text-fw-success" },
    {
      label: "Gaps",
      value: `${totals.gapDays} ${totals.gapDays === 1 ? "day" : "days"}`,
      icon: <AlertTriangle className="h-4 w-4" />,
      tone: totals.gapDays > 0 ? "bg-fw-danger-soft text-fw-danger" : "bg-fw-muted text-fw-text-subtle",
    },
    { label: "Done", value: fmtH(totals.done), icon: <CheckCircle2 className="h-4 w-4" />, tone: "bg-fw-success-soft text-fw-success" },
  ];

  return (
    <div className="space-y-4">
      {/* Header: period navigation, month picker, Month/Week toggle */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1">
          <IconButton size="sm" variant="ghost" label={view === "month" ? "Previous month" : "Previous week"} icon={<ChevronLeft />} onClick={() => step(-1)} />
          <IconButton size="sm" variant="ghost" label={view === "month" ? "Next month" : "Next week"} icon={<ChevronRight />} onClick={() => step(1)} />
          <h3 className="ml-1 text-fw-lg font-semibold text-fw-text">
            {view === "month" ? monthTitle(month) : `${shortDay(range.from)} – ${shortDay(range.to)} ${range.to.slice(0, 4)}`}
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {view === "month" && (
            <div className="w-44">
              <Select value={month} onChange={setMonth} options={monthOptions} aria-label="Month" />
            </div>
          )}
          <div role="group" aria-label="Calendar view" className="flex rounded-fw-lg border border-fw-border bg-fw-surface p-0.5">
            {(["month", "week"] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={view === v}
                onClick={() => switchView(v)}
                className={cn(
                  "rounded-fw-md px-4 py-1.5 text-fw-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fw-focus",
                  view === v ? "bg-fw-success text-white" : "text-fw-text-muted hover:bg-fw-muted",
                )}
              >
                {v === "month" ? "Month" : "Week"}
              </button>
            ))}
          </div>
        </div>
      </div>

      {error && <AlertBanner tone="error" title="Could not load the schedule">{describeError(error).message}</AlertBanner>}

      {/* Four stat cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {cards.map((c) => (
          <div key={c.label} className="flex items-center gap-3 rounded-fw-xl border border-fw-border bg-fw-surface p-3 shadow-fw-sm">
            <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-fw-lg", c.tone)} aria-hidden="true">
              {c.icon}
            </span>
            <div className="min-w-0">
              <div className="text-fw-xs text-fw-text-muted">{c.label}</div>
              {isLoading ? <Skeleton width={64} height={20} /> : <div className="text-fw-lg font-semibold text-fw-text">{c.value}</div>}
            </div>
          </div>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_220px]">
        <div className="min-w-0">
          {isLoading ? (
            <CalendarSkeleton rows={view === "month" ? 5 : 4} />
          ) : data && items.length === 0 ? (
            <EmptyState
              icon={<CalendarDays className="h-6 w-6" />}
              title="No job items"
              description="Add job items to this worksite to see its schedule."
            />
          ) : view === "month" ? (
            <MonthGrid month={month} views={views} onOpen={setOpenDay} />
          ) : (
            <WeekTable days={weekDays(weekStart)} items={items.filter((i) => !hidden.has(i.id))} views={views} today={today} onOpen={setOpenDay} />
          )}
        </div>

        {/* Legend and Job Items filter */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-1 lg:content-start">
          <div className="rounded-fw-xl border border-fw-border bg-fw-surface p-3 shadow-fw-sm">
            <h4 className="mb-2 text-fw-sm font-semibold text-fw-text">Legend</h4>
            <ul className="space-y-1.5 text-fw-sm text-fw-text-muted">
              {STATUS_ORDER.map((s) => (
                <li key={s}>
                  <Tooltip content={STATUS_HELP[s]} side="bottom">
                    <span
                      tabIndex={0}
                      className="flex cursor-help items-center gap-2 rounded-fw-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fw-primary"
                    >
                      <span className={cn("h-2.5 w-2.5 rounded-full", TONE[s].dot)} aria-hidden="true" />
                      {STATUS_LABEL[s]}
                    </span>
                  </Tooltip>
                </li>
              ))}
              <li className="flex items-center gap-2">
                <DueDot />
                Due this week (not scheduled yet)
              </li>
            </ul>
          </div>
          <div className="rounded-fw-xl border border-fw-border bg-fw-surface p-3 shadow-fw-sm">
            <div className="mb-2 flex items-center justify-between gap-2">
              <h4 className="text-fw-sm font-semibold text-fw-text">Job Items</h4>
              {hidden.size > 0 && (
                <button type="button" className="text-fw-xs font-medium text-fw-primary-text hover:underline" onClick={() => setHidden(new Set())}>
                  Show all
                </button>
              )}
            </div>
            {isLoading ? (
              <div className="space-y-2">
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} height={16} />
                ))}
              </div>
            ) : items.length === 0 ? (
              <p className="text-fw-xs text-fw-text-subtle">None</p>
            ) : (
              <ul className="max-h-72 space-y-1.5 overflow-y-auto text-fw-sm">
                {items.map((i) => (
                  <li key={i.id}>
                    <label className="flex cursor-pointer items-start gap-2 text-fw-text">
                      <input
                        type="checkbox"
                        className="mt-0.5 h-4 w-4 rounded border-fw-border-strong text-fw-success focus:ring-fw-focus"
                        checked={!hidden.has(i.id)}
                        onChange={(e) => {
                          const next = new Set(hidden);
                          if (e.target.checked) next.delete(i.id);
                          else next.add(i.id);
                          setHidden(next);
                        }}
                      />
                      <span className="min-w-0">
                        <span className="font-medium">{i.sub_item_code}</span>{" "}
                        <span className="text-fw-text-muted">{i.staff_grade_description}</span>
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>

      <DayPanel
        day={openDay ? views.get(openDay) ?? null : null}
        unassigned={openDay && hidden.size === 0 ? Number(data?.days.find((d) => d.date === openDay)?.unassigned_attended_hours ?? 0) : 0}
        itemById={itemById}
        canPlan={!!role && PLANNER_ROLES.includes(role)}
        onClose={() => setOpenDay(null)}
      />
    </div>
  );
};

const DueDot: React.FC = () => (
  <span className="inline-flex h-2.5 w-2.5 items-center justify-center rounded-full border-2 border-fw-warning" aria-hidden="true" />
);

const CalendarSkeleton: React.FC<{ rows: number }> = ({ rows }) => (
  <div className="overflow-hidden rounded-fw-xl border border-fw-border bg-fw-surface" aria-busy="true" aria-label="Loading schedule">
    <div className="grid grid-cols-7 border-b border-fw-border">
      {WEEKDAYS.map((d) => (
        <div key={d} className="px-2 py-2 text-center text-fw-xs font-semibold text-fw-text-muted">
          {d}
        </div>
      ))}
    </div>
    {Array.from({ length: rows }, (_, r) => (
      <div key={r} className="grid grid-cols-7">
        {WEEKDAYS.map((d) => (
          <div key={d} className="flex h-16 flex-col items-center justify-center gap-1.5 border-b border-r border-fw-border last:border-r-0 sm:h-20">
            <Skeleton width={18} height={12} />
            <Skeleton width={40} height={10} className="hidden sm:block" />
          </div>
        ))}
      </div>
    ))}
  </div>
);

const MonthGrid: React.FC<{ month: string; views: Map<string, DayView>; onOpen: (d: string) => void }> = ({ month, views, onOpen }) => (
  <div className="overflow-hidden rounded-fw-xl border border-fw-border bg-fw-surface shadow-fw-sm">
    <div className="grid grid-cols-7 border-b border-fw-border bg-fw-bg/60">
      {WEEKDAYS.map((d) => (
        <div key={d} className="px-1 py-2 text-center text-fw-xs font-semibold text-fw-text-muted">
          {d}
        </div>
      ))}
    </div>
    {monthGrid(month).map((week) => (
      <div key={week[0].date} className="grid grid-cols-7">
        {week.map(({ date, inMonth }) => {
          const v = inMonth ? views.get(date) : undefined;
          const dayNo = Number(date.slice(8));
          if (!inMonth || !v) {
            return (
              <div key={date} className="flex h-16 items-start justify-center border-b border-r border-fw-border bg-fw-muted/60 pt-2 text-fw-sm text-fw-text-subtle last:border-r-0 sm:h-20">
                {dayNo}
              </div>
            );
          }
          const t = TONE[v.status];
          return (
            <button
              key={date}
              type="button"
              onClick={() => onOpen(date)}
              aria-label={`${dayTitle(date)}: ${STATUS_LABEL[v.status]}${v.dueMarker ? ", due this week" : ""}`}
              className={cn(
                "relative flex h-16 flex-col items-center justify-start gap-0.5 border-b border-r border-fw-border pt-2 text-center last:border-r-0 hover:brightness-[0.97] focus-visible:z-10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-fw-focus sm:h-20",
                t.cell,
              )}
            >
              <span className="text-fw-sm font-semibold text-fw-text">{dayNo}</span>
              <span className={cn("hidden text-fw-xs font-semibold leading-tight sm:block", t.text)}>
                {v.status === "NOT_APPLICABLE" ? "–" : STATUS_LABEL[v.status]}
              </span>
              <span className={cn("h-2 w-2 rounded-full sm:hidden", t.dot)} aria-hidden="true" />
              {v.dueMarker && (
                <span className="absolute right-1 top-1" title="Due this week, not scheduled yet">
                  <DueDot />
                </span>
              )}
            </button>
          );
        })}
      </div>
    ))}
  </div>
);

const WeekTable: React.FC<{
  days: string[];
  items: CalendarItem[];
  views: Map<string, DayView>;
  today: string;
  onOpen: (d: string) => void;
}> = ({ days, items, views, today, onOpen }) => (
  <div className="overflow-x-auto rounded-fw-xl border border-fw-border bg-fw-surface shadow-fw-sm">
    <table className="w-full min-w-[640px] border-collapse text-fw-sm">
      <thead>
        <tr className="border-b border-fw-border bg-fw-bg/60">
          <th className="px-3 py-2 text-left text-fw-xs font-semibold text-fw-text-muted">Job item</th>
          {days.map((d, i) => (
            <th key={d} className={cn("px-1 py-2 text-center text-fw-xs font-semibold", d === today ? "text-fw-primary-text" : "text-fw-text-muted")}>
              {WEEKDAYS[i]} {Number(d.slice(8))}
            </th>
          ))}
        </tr>
        <tr className="border-b border-fw-border">
          <th className="px-3 py-1.5 text-left text-fw-xs font-medium text-fw-text-muted">Day</th>
          {days.map((d) => {
            const v = views.get(d);
            if (!v) return <td key={d} />;
            const t = TONE[v.status];
            return (
              <td key={d} className="p-1">
                <button
                  type="button"
                  onClick={() => onOpen(d)}
                  className={cn("w-full rounded-fw-md px-1 py-1 text-fw-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fw-focus", t.cell, t.text)}
                >
                  {v.status === "NOT_APPLICABLE" ? "–" : STATUS_LABEL[v.status]}
                </button>
              </td>
            );
          })}
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.id} className="border-b border-fw-border last:border-b-0">
            <td className="px-3 py-2 align-top">
              <div className="font-medium text-fw-text">{item.sub_item_code}</div>
              <div className="text-fw-xs text-fw-text-muted">{item.staff_grade_description}</div>
            </td>
            {days.map((d) => {
              const cell = views.get(d)?.items.find((x) => x.job_item_id === item.id);
              const due = (cell?.due_windows?.length ?? 0) > 0;
              if (!cell || (Number(cell.required_hours) <= 0 && Number(cell.planned_hours) <= 0 && !due)) {
                return (
                  <td key={d} className="px-1 py-2 text-center text-fw-xs text-fw-text-subtle">
                    –
                  </td>
                );
              }
              const t = TONE[cell.status as DayStatus] ?? TONE.NOT_APPLICABLE;
              return (
                <td key={d} className="p-1">
                  <button
                    type="button"
                    onClick={() => onOpen(d)}
                    className={cn("relative w-full rounded-fw-md px-1 py-1.5 text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fw-focus", t.cell)}
                  >
                    <div className={cn("text-fw-xs font-semibold", t.text)}>
                      {fmtH(Number(cell.planned_hours))} / {fmtH(Number(cell.required_hours))}
                    </div>
                    {Number(cell.attended_hours) > 0 && <div className="text-[10px] text-fw-text-muted">{fmtH(Number(cell.attended_hours))} done</div>}
                    {due && <div className="text-[10px] font-medium text-fw-warning-text">due this week</div>}
                  </button>
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

const DayPanel: React.FC<{
  day: DayView | null;
  unassigned: number;
  itemById: Map<string, CalendarItem>;
  canPlan: boolean;
  onClose: () => void;
}> = ({ day, unassigned, itemById, canPlan, onClose }) => {
  const shown = (day?.items ?? []).filter(
    (i) => Number(i.required_hours) > 0 || Number(i.planned_hours) > 0 || Number(i.attended_hours) > 0 || (i.due_windows?.length ?? 0) > 0,
  );
  return (
    <SidePanel
      open={day !== null}
      onClose={onClose}
      title={day ? dayTitle(day.date) : ""}
      description={
        day && (
          <span className="flex flex-wrap items-center gap-2">
            <Badge tone={TONE[day.status].badge}>{STATUS_LABEL[day.status]}</Badge>
            <span>
              {fmtH(day.planned)} planned of {fmtH(day.required)} required · {fmtH(day.attended)} attended
            </span>
          </span>
        )
      }
      footer={
        canPlan && day ? (
          <Link
            to="/operational-planner"
            search={{ date: day.date }}
            className="inline-flex items-center gap-1.5 rounded-fw-md bg-fw-primary px-3 py-1.5 text-fw-sm font-semibold text-white hover:bg-fw-primary-hover"
          >
            <CalendarCheck2 className="h-4 w-4" />
            Open Operational Planner
          </Link>
        ) : undefined
      }
    >
      {shown.length === 0 ? (
        <EmptyState compact icon={<CalendarDays className="h-5 w-5" />} title="Nothing due" description="No job item needs staff on this day." />
      ) : (
        <ul className="space-y-3">
          {shown.map((i) => {
            const status = i.status as DayStatus;
            return (
              <li key={i.job_item_id} className="rounded-fw-lg border border-fw-border p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 font-medium text-fw-text">{itemLabel(itemById.get(i.job_item_id))}</div>
                  <Badge tone={TONE[status]?.badge ?? "neutral"}>{STATUS_LABEL[status] ?? status}</Badge>
                </div>
                <dl className="mt-2 grid grid-cols-3 gap-2 text-fw-xs">
                  <div>
                    <dt className="text-fw-text-muted">Staff</dt>
                    <dd className="font-semibold text-fw-text">
                      {i.planned_staff} / {i.required_staff}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-fw-text-muted">Hours</dt>
                    <dd className="font-semibold text-fw-text">
                      {fmtH(Number(i.planned_hours))} / {fmtH(Number(i.required_hours))}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-fw-text-muted">Attended</dt>
                    <dd className="font-semibold text-fw-text">{fmtH(Number(i.attended_hours))}</dd>
                  </div>
                </dl>
                {(i.due_windows ?? []).map((w) => (
                  <p key={w.window_start} className="mt-2 flex items-center gap-1.5 text-fw-xs text-fw-warning-text">
                    <DueDot />
                    Due this week: window {shortDay(w.window_start)} – {shortDay(w.window_end)}, not scheduled yet
                  </p>
                ))}
                {(i.people ?? []).length > 0 && (
                  <ul className="mt-2 divide-y divide-fw-border border-t border-fw-border">
                    {i.people!.map((p) => (
                      <li key={p.employee_id} className="flex items-center justify-between gap-2 py-1.5 text-fw-xs">
                        <span className="min-w-0">
                          <span className="font-medium text-fw-text">{p.name}</span>{" "}
                          <span className="text-fw-text-muted">({p.tally_id})</span>
                          {p.is_cover && (
                            <Badge tone="info" className="ml-1.5">
                              {p.covers_for_tally_id ? `Covers ${p.covers_for_tally_id}` : "Cover"}
                            </Badge>
                          )}
                        </span>
                        <span className="shrink-0 text-fw-text-muted">
                          {fmtH(Number(p.hours))}
                          {Number(p.attended_hours) > 0 && ` · ${fmtH(Number(p.attended_hours))} attended`}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {unassigned > 0 && (
        <p className="mt-3 flex items-center gap-1.5 text-fw-xs text-fw-text-muted">
          {fmtH(unassigned)} attended by people with no plan for this site that day.
        </p>
      )}
    </SidePanel>
  );
};
