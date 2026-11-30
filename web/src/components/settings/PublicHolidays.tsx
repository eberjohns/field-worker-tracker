/**
 * Settings → Public holidays (Batch 10 C, docs/design/mockups/10c-public-holidays.png).
 *
 * Country and year selects, a Year | Month toggle, 12 mini month calendars (or one large month
 * with the names), and the list of holidays with consecutive days grouped ("20–22 Mar") and a
 * moon for "subject to moon sighting". Admin adds, edits and removes (DEC-67); everyone else
 * reads. A change on a date with attendance in an approved payroll is refused by the server
 * (HOLIDAY_PAYROLL_LOCKED) and shown in the error dialog.
 */
import React, { useMemo, useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight, Moon, Plus } from "lucide-react";
import { useApi } from "../../api/apiCache";
import { COUNTRY_CURRENCY } from "../../features/format/money";
import { formatRange, groupHolidays, groupOn, totalDays, type HolidayGroup, type HolidayRow } from "../../features/holidays/group";
import { monthGrid } from "../../features/schedule/calendar";
import {
  AlertBanner,
  Button,
  DatePicker,
  EmptyState,
  Modal,
  Select,
  Skeleton,
  TextField,
  cn,
  describeError,
  ensureOk,
  useDialogs,
  useToast,
} from "../../ui";

/** The countries the app is configured for (site time zones and currencies: AE, SA). */
const COUNTRIES = Object.keys(COUNTRY_CURRENCY);
const COUNTRY_NAME: Record<string, string> = { AE: "UAE", SA: "Saudi Arabia" };
const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
const pad = (n: number) => String(n).padStart(2, "0");
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
/** "Mar" / "March" (fixed names: some locales say "Sept"). */
const monthName = (month: string, style: "long" | "short" = "short") => {
  const name = MONTHS[Number(month.slice(5, 7)) - 1];
  return style === "long" ? name : name.slice(0, 3);
};

interface Editing {
  ids: string[];
  from: string;
  to: string;
  name: string;
  isTentative: boolean;
}

export const PublicHolidays: React.FC<{ token: string | null; role?: string | null }> = ({ token, role }) => {
  const isAdmin = role === "ADMIN";
  const dialogs = useDialogs();
  const toast = useToast();
  const thisYear = new Date().getFullYear();
  const [country, setCountry] = useState(COUNTRIES[0] ?? "AE");
  const [year, setYear] = useState(thisYear);
  const [view, setView] = useState<"year" | "month">("year");
  const [month, setMonth] = useState(new Date().getMonth() + 1);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [saving, setSaving] = useState(false);

  const { data, error, isLoading, refetch } = useApi<HolidayRow[]>(`/api/v1/public-holidays?country=${country}&year=${year}`);
  const groups = useMemo(() => groupHolidays(data ?? []), [data]);
  const total = totalDays(groups);

  const openAdd = (date?: string) => {
    if (!isAdmin) return;
    const d = date ?? `${year}-${pad(view === "month" ? month : 1)}-01`;
    setEditing({ ids: [], from: d, to: d, name: "", isTentative: false });
  };
  const openEdit = (g: HolidayGroup) => {
    if (!isAdmin) return;
    setEditing({ ids: g.ids, from: g.from, to: g.to, name: g.name, isTentative: g.isTentative });
  };
  const onDay = (iso: string) => {
    const g = groupOn(groups, iso);
    if (g) openEdit(g);
    else openAdd(iso);
  };

  const send = async (method: string, url: string, body?: unknown) =>
    ensureOk(
      await fetch(url, {
        method,
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: body === undefined ? undefined : JSON.stringify(body),
      }),
    );

  const save = async () => {
    if (!editing) return;
    setSaving(true);
    try {
      if (editing.ids.length === 0) {
        await send("POST", "/api/v1/public-holidays", {
          holiday_date: editing.from,
          to_date: editing.to,
          name: editing.name,
          country,
          is_tentative: editing.isTentative,
        });
        toast.success("Holiday added", `${editing.name}, ${formatRange(editing.from, editing.to)}`);
      } else {
        await send("PUT", "/api/v1/public-holidays/group", {
          ids: editing.ids,
          from_date: editing.from,
          to_date: editing.to,
          name: editing.name,
          is_tentative: editing.isTentative,
        });
        toast.success("Holiday saved", `${editing.name}, ${formatRange(editing.from, editing.to)}`);
      }
      setEditing(null);
      void refetch();
    } catch (err) {
      await dialogs.error(err, { title: "Could not save the holiday", primaryLabel: "Back to the form" });
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!editing || editing.ids.length === 0) return;
    const ok = await dialogs.confirm({
      title: `Remove ${editing.name}?`,
      message: `${formatRange(editing.from, editing.to)} will no longer be a public holiday in ${COUNTRY_NAME[country] ?? country}.`,
      confirmLabel: "Remove",
      variant: "destructive",
    });
    if (!ok) return;
    setSaving(true);
    try {
      const qs = editing.ids.map((id) => `ids=${encodeURIComponent(id)}`).join("&");
      await send("DELETE", `/api/v1/public-holidays?${qs}`);
      toast.success("Holiday removed", editing.name);
      setEditing(null);
      void refetch();
    } catch (err) {
      await dialogs.error(err, { title: "Could not remove the holiday" });
    } finally {
      setSaving(false);
    }
  };

  const formError =
    editing && (!editing.name.trim() ? "Enter a name." : editing.to < editing.from ? "The last day is before the first." : null);

  return (
    <div className="space-y-4">
      {/* Toolbar: country, year, Year | Month, total */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="w-44">
            <Select
              aria-label="Country"
              value={country}
              onChange={setCountry}
              options={COUNTRIES.map((c) => ({ value: c, label: `${COUNTRY_NAME[c] ?? c} (${c})` }))}
            />
          </div>
          <div className="w-28">
            <Select
              aria-label="Year"
              value={String(year)}
              onChange={(v) => setYear(Number(v))}
              options={Array.from({ length: 7 }, (_, i) => thisYear - 2 + i).map((y) => ({ value: String(y), label: String(y) }))}
            />
          </div>
          <div role="group" aria-label="View" className="flex rounded-fw-lg border border-fw-border bg-fw-surface p-0.5">
            {(["year", "month"] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={view === v}
                onClick={() => setView(v)}
                className={cn(
                  "rounded-fw-md px-4 py-1.5 text-fw-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fw-focus",
                  view === v ? "bg-fw-success text-white" : "text-fw-text-muted hover:bg-fw-muted",
                )}
              >
                {v === "year" ? "Year" : "Month"}
              </button>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="rounded-fw-lg bg-fw-success-soft px-3 py-1.5 text-fw-sm text-fw-success-text">
            <span className="font-semibold">{isLoading ? "…" : total}</span> {total === 1 ? "holiday day" : "holiday days"} in {year}
          </span>
          {isAdmin && (
            <Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => openAdd()}>
              Add holiday
            </Button>
          )}
        </div>
      </div>

      {error && <AlertBanner tone="error" title="Could not load public holidays">{describeError(error).message}</AlertBanner>}
      {!isAdmin && (
        <AlertBanner tone="info">Public holidays are read-only for your role. Only an Admin can change them.</AlertBanner>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        {/* Calendars */}
        <div className="min-w-0">
          {isLoading ? (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4" aria-busy="true" aria-label="Loading holidays">
              {Array.from({ length: 12 }, (_, i) => (
                <Skeleton key={i} height={150} className="rounded-fw-xl" />
              ))}
            </div>
          ) : view === "year" ? (
            <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2 sm:grid-cols-3 lg:grid-cols-4">
              {Array.from({ length: 12 }, (_, i) => `${year}-${pad(i + 1)}`).map((m) => (
                <MiniMonth
                  key={m}
                  month={m}
                  groups={groups}
                  onDay={isAdmin ? onDay : undefined}
                  onTitle={() => {
                    setMonth(Number(m.slice(5)));
                    setView("month");
                  }}
                />
              ))}
            </div>
          ) : (
            <BigMonth
              month={`${year}-${pad(month)}`}
              groups={groups}
              onDay={isAdmin ? onDay : undefined}
              onStep={(n) => {
                const next = month + n;
                if (next < 1) {
                  setYear(year - 1);
                  setMonth(12);
                } else if (next > 12) {
                  setYear(year + 1);
                  setMonth(1);
                } else setMonth(next);
              }}
            />
          )}
        </div>

        {/* List */}
        <div className="rounded-fw-xl border border-fw-border bg-fw-surface p-4 shadow-fw-sm xl:self-start">
          <h3 className="mb-3 text-fw-lg font-semibold text-fw-text">
            {COUNTRY_NAME[country] ?? country} public holidays – {year}
          </h3>
          {isLoading ? (
            <div className="space-y-3">
              {[0, 1, 2, 3, 4].map((i) => (
                <Skeleton key={i} height={18} />
              ))}
            </div>
          ) : groups.length === 0 ? (
            <EmptyState
              compact
              icon={<CalendarDays className="h-6 w-6" />}
              title={`No public holidays in ${year}`}
              description={isAdmin ? "Add the year's holidays, or import them on the Public_Holidays sheet." : "None have been set up yet."}
              action={
                isAdmin ? (
                  <Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => openAdd()}>
                    Add holiday
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <ul className="divide-y divide-fw-border">
              {groups.map((g) => (
                <li key={g.ids[0]}>
                  <button
                    type="button"
                    disabled={!isAdmin}
                    onClick={() => openEdit(g)}
                    className="flex w-full items-center gap-3 py-2.5 text-left text-fw-sm enabled:hover:bg-fw-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fw-focus disabled:cursor-default"
                  >
                    <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-fw-success" aria-hidden="true" />
                    <span className="w-28 shrink-0 font-medium text-fw-text">{formatRange(g.from, g.to)}</span>
                    <span className="min-w-0 flex-1 text-fw-text">{g.name}</span>
                    {g.isTentative && (
                      <Moon className="h-4 w-4 shrink-0 text-fw-primary" aria-label="Subject to moon sighting" />
                    )}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-fw-border pt-3 text-fw-xs text-fw-text-muted">
            <span className="flex items-center gap-4">
              <span className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full bg-fw-success" aria-hidden="true" /> Holiday
              </span>
              <span className="flex items-center gap-1.5">
                <Moon className="h-3.5 w-3.5 text-fw-primary" aria-hidden="true" /> Subject to moon sighting
              </span>
            </span>
            <span className="text-fw-sm font-semibold text-fw-text">Total: {total}</span>
          </div>
        </div>
      </div>

      <Modal
        open={editing !== null}
        onClose={() => !saving && setEditing(null)}
        title={editing && editing.ids.length > 0 ? "Edit holiday" : "Add holiday"}
        description={`${COUNTRY_NAME[country] ?? country}. Work on a public holiday is paid as OT2.`}
        size="sm"
        footer={
          <>
            {editing && editing.ids.length > 0 && (
              <Button variant="destructive" className="mr-auto" disabled={saving} onClick={() => void remove()}>
                Remove
              </Button>
            )}
            <Button disabled={saving} onClick={() => setEditing(null)}>
              Cancel
            </Button>
            <Button variant="primary" loading={saving} disabled={!!formError} onClick={() => void save()}>
              Save
            </Button>
          </>
        }
      >
        {editing && (
          <div className="space-y-3">
            <TextField
              label="Name"
              required
              value={editing.name}
              onChange={(e) => setEditing({ ...editing, name: e.target.value })}
              placeholder="Eid Al Fitr"
              autoFocus
            />
            <div className="grid grid-cols-2 gap-3">
              <DatePicker
                label="First day"
                required
                value={editing.from}
                onChange={(iso) => setEditing({ ...editing, from: iso, to: editing.to < iso ? iso : editing.to })}
              />
              <DatePicker label="Last day" required value={editing.to} min={editing.from} onChange={(iso) => setEditing({ ...editing, to: iso })} />
            </div>
            <label className="flex items-center gap-2 text-fw-sm text-fw-text">
              <input
                type="checkbox"
                className="h-4 w-4 rounded border-fw-border-strong text-fw-success focus:ring-fw-focus"
                checked={editing.isTentative}
                onChange={(e) => setEditing({ ...editing, isTentative: e.target.checked })}
              />
              <Moon className="h-4 w-4 text-fw-primary" aria-hidden="true" />
              Subject to moon sighting (the dates may still move)
            </label>
            {formError && editing.name !== "" && <p className="text-fw-xs text-fw-danger-text">{formError}</p>}
          </div>
        )}
      </Modal>
    </div>
  );
};

const MiniMonth: React.FC<{
  month: string;
  groups: HolidayGroup[];
  onDay?: (iso: string) => void;
  onTitle: () => void;
}> = ({ month, groups, onDay, onTitle }) => (
  <div className="rounded-fw-xl border border-fw-border bg-fw-surface p-2.5 shadow-fw-sm">
    <button type="button" onClick={onTitle} className="mb-1 text-fw-sm font-semibold text-fw-text hover:text-fw-primary-text">
      {monthName(month)}
    </button>
    <div className="grid grid-cols-7 text-center text-[10px] text-fw-text-subtle">
      {WEEKDAYS.map((d) => (
        <div key={d}>{d}</div>
      ))}
    </div>
    {monthGrid(month).map((week) => (
      <div key={week[0].date} className="grid grid-cols-7 text-center text-[11px]">
        {week.map(({ date, inMonth }) => {
          if (!inMonth) return <div key={date} />;
          const g = groupOn(groups, date);
          const cls = cn(
            "mx-auto my-px flex h-5 w-5 items-center justify-center rounded-full",
            g ? "bg-fw-success font-semibold text-white" : "text-fw-text-muted",
            g?.isTentative && "bg-fw-success/70",
          );
          const label = `${Number(date.slice(8))} ${monthName(month, "long")}${g ? `: ${g.name}` : ""}`;
          return onDay ? (
            <button key={date} type="button" onClick={() => onDay(date)} title={g?.name} aria-label={label} className={cn(cls, !g && "hover:bg-fw-muted")}>
              {Number(date.slice(8))}
            </button>
          ) : (
            <div key={date} title={g?.name} aria-label={label} className={cls}>
              {Number(date.slice(8))}
            </div>
          );
        })}
      </div>
    ))}
  </div>
);

const BigMonth: React.FC<{
  month: string;
  groups: HolidayGroup[];
  onDay?: (iso: string) => void;
  onStep: (n: number) => void;
}> = ({ month, groups, onDay, onStep }) => (
  <div className="overflow-hidden rounded-fw-xl border border-fw-border bg-fw-surface shadow-fw-sm">
    <div className="flex items-center justify-between border-b border-fw-border px-3 py-2">
      <button type="button" aria-label="Previous month" onClick={() => onStep(-1)} className="rounded-fw-md p-1 text-fw-text-muted hover:bg-fw-muted">
        <ChevronLeft className="h-4 w-4" />
      </button>
      <h3 className="text-fw-base font-semibold text-fw-text">
        {monthName(month, "long")} {month.slice(0, 4)}
      </h3>
      <button type="button" aria-label="Next month" onClick={() => onStep(1)} className="rounded-fw-md p-1 text-fw-text-muted hover:bg-fw-muted">
        <ChevronRight className="h-4 w-4" />
      </button>
    </div>
    <div className="grid grid-cols-7 border-b border-fw-border bg-fw-bg/60 text-center text-fw-xs font-semibold text-fw-text-muted">
      {WEEKDAYS.map((d) => (
        <div key={d} className="py-1.5">
          {d}
        </div>
      ))}
    </div>
    {monthGrid(month).map((week) => (
      <div key={week[0].date} className="grid grid-cols-7">
        {week.map(({ date, inMonth }) => {
          const g = inMonth ? groupOn(groups, date) : undefined;
          const body = (
            <>
              <span className={cn("text-fw-sm", g ? "font-semibold text-fw-success-text" : inMonth ? "text-fw-text" : "text-fw-text-subtle")}>
                {Number(date.slice(8))}
              </span>
              {g && (
                <span className="mt-0.5 line-clamp-2 flex items-start gap-1 text-left text-[11px] font-medium leading-tight text-fw-success-text">
                  {g.name}
                  {g.isTentative && <Moon className="h-3 w-3 shrink-0 text-fw-primary" aria-label="Subject to moon sighting" />}
                </span>
              )}
            </>
          );
          const cls = cn(
            "flex h-20 flex-col items-start border-b border-r border-fw-border p-1.5 last:border-r-0 sm:h-24",
            !inMonth && "bg-fw-muted/60",
            g && "bg-fw-success-soft",
          );
          return inMonth && onDay ? (
            <button key={date} type="button" onClick={() => onDay(date)} className={cn(cls, "hover:brightness-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-fw-focus")}>
              {body}
            </button>
          ) : (
            <div key={date} className={cls}>
              {body}
            </div>
          );
        })}
      </div>
    ))}
  </div>
);
