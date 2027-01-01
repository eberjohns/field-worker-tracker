import React, { useState, useEffect } from "react";
import { DefaultPasswordCard } from "../features/admin/DefaultPasswordCard";
import { useAuth } from "../context/AuthContext";
import { PublicHolidays } from "../components/settings/PublicHolidays";
import {
  Clock,
  Building2,
  Calendar,
  Users,
  ShieldCheck,
  KeyRound,
  History,
  Plus,
  AlertCircle,
  ArrowRight,
  Sparkles,
  Info,
  Database,
  Trash2,
  Archive,
  Eye,
  EyeOff,
  ListChecks,
  Server,
  CalendarCheck,
  Globe,
} from "lucide-react";
import { ArchiveSettings } from "../features/admin/ArchiveSettings";
import { MapUsagePanel } from "../features/admin/MapUsagePanel";
import { ScheduledJobsPanel } from "../features/admin/ScheduledJobsPanel";
import { ManagedListsPanel } from "../features/lookups/ManagedListsPanel";
import { LeaveTypesPanel } from "../features/leave/LeaveTypesPanel";
import { TimeRulesPanel } from "../features/timeRules/TimeRulesPanel";
import { levelLabel } from "../features/timeRules/timeRules";
import { addLookupValue, lookupLoaded, useLookup } from "../features/lookups/useLookup";
import { isBudgetOnly, splitBudgetOnly, valueKey } from "../features/lookups/lookupUtils";
import { ApiError, DatePicker, EmptyState, Modal, problemFromBody, SkeletonText, useDialogs, useToast, dates } from "../ui";
import { countryCodes } from "../features/countries";
import { CountriesPanel } from "../features/countries/CountriesPanel";

interface SettingItem {
  id: string;
  setting_key: string;
  country: string | null;
  value: any;
  unit: string | null;
  effective_from: string;
  effective_to: string | null;
}

interface ConsentPolicyItem {
  id: string;
  version: number;
  language: string;
  title: string;
  body: string;
  published_at: string;
}

interface EmployeeItem {
  id: string;
  tally_id: string;
  name: string;
  role: string;
  country: string;
  is_driver: boolean;
}

interface ResolvedSchedule {
  employee_id: string;
  date: string;
  site_ids: string[];
  break_source: string;
  accommodation_start: string | null;
  first_site_start: string | null;
  break_minutes: number;
  last_site_end: string | null;
  accommodation_end: string | null;
  planned_total_minutes: number;
  planned_worked_minutes: number;
  standard_hours_change_minutes: number;
  has_accommodation: boolean;
  winning_rule_id: string | null;
  winning_rule_name: string | null;
  winning_sources: Record<
    string,
    {
      rule_id: string;
      rule_name: string;
      scope_type: string;
      field_name: string;
      value: any;
      level?: string;
      worksite_id?: string | null;
    }
  >;
  matched_rules: Array<{
    rule_id: string;
    rule_name: string;
    scope_type: string;
    level: string;
    is_match: boolean;
    status: string;
    reasons: string[];
  }>;
}

// Settings the server never returns in clear (audit 2026-12-01 C1). The only one, the company
// default password, was retired on 2 Dec 2026 and is no longer listed; kept so an old row could
// never show in clear.
const SECRET_KEYS = new Set(["default_password"]);

type SettingsTab =
  | "company" | "countries" | "timerules" | "checktool" | "holidays" | "budget" | "lists" | "leave"
  | "password" | "consent" | "database" | "archive" | "system";

const SETTINGS_TABS: readonly SettingsTab[] = [
  "company", "countries", "timerules", "checktool", "holidays", "budget", "lists", "leave",
  "password", "consent", "database", "archive", "system",
];

interface MenuItem {
  id: SettingsTab;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

/** The Settings side menu, grouped; items a role can't use are left out. */
export function settingsMenu(role: string | undefined, resetAllowed: boolean): { title: string; items: MenuItem[] }[] {
  const admin = role === "ADMIN";
  const groups: { title: string; items: MenuItem[] }[] = [
    {
      title: "Company & rules",
      items: [
        { id: "company", label: "Company Settings", icon: Building2 },
        // Add, edit, deactivate a country (DEC-96): Admin only, like the other country rules.
        ...(admin ? [{ id: "countries" as const, label: "Countries", icon: Globe }] : []),
        { id: "timerules", label: "Time Rules", icon: Clock },
        { id: "checktool", label: "Resolver Check Tool", icon: Sparkles },
        { id: "holidays", label: "Public Holidays", icon: Calendar },
      ],
    },
    {
      title: "Lists & pay",
      items: [
        { id: "budget", label: "Budget-Only Roles", icon: Users },
        { id: "lists", label: "Managed Lists", icon: ListChecks },
        // Which leave types payroll pays (DEC-78): a pay rule, Admin only.
        ...(admin ? [{ id: "leave" as const, label: "Leave Types", icon: CalendarCheck }] : []),
      ],
    },
    {
      title: "Access & privacy",
      items: [
        { id: "password", label: "Passwords", icon: KeyRound },
        { id: "consent", label: "Consent Notice", icon: ShieldCheck },
      ],
    },
  ];
  if (admin) {
    groups.push({
      title: "System",
      items: [
        { id: "system", label: "System", icon: Server },
        { id: "archive", label: "Archive & Retention", icon: Archive },
        ...(resetAllowed ? [{ id: "database" as const, label: "Clear Database", icon: Database }] : []),
      ],
    });
  }
  return groups;
}

export const Settings: React.FC = () => {
  const dialogs = useDialogs();
  const toast = useToast();
  const { token, user } = useAuth();
  const [activeTab, setActiveTab] = useState<SettingsTab>(() => {
    // ?tab=password etc. opens a section directly (the import page links to Passwords).
    const t = new URLSearchParams(window.location.search).get("tab");
    return (SETTINGS_TABS as readonly string[]).includes(t ?? "") ? (t as SettingsTab) : "company";
  });
  // Opening a section keeps ?tab= in the address, so a section can be linked and reloaded.
  const openTab = (tab: SettingsTab) => {
    setActiveTab(tab);
    const url = new URL(window.location.href);
    url.searchParams.set("tab", tab);
    window.history.replaceState(window.history.state, "", url);
  };

  // Reset database state. Clear Database is never offered in production (owner, 9 Dec 2026, O8):
  // the server refuses it there (403 RESET_DISABLED), and the tab stays hidden until the server
  // says it is allowed here.
  const [resetAllowed, setResetAllowed] = useState(false);
  useEffect(() => {
    if (user?.role !== "ADMIN" || !token) return;
    let alive = true;
    fetch("/api/v1/settings/reset-database", { headers: { Authorization: `Bearer ${token}` } })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { allowed?: boolean } | null) => {
        if (alive) setResetAllowed(Boolean(data?.allowed));
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [token, user?.role]);
  const [resetModalOpen, setResetModalOpen] = useState(false);
  const [resetConfirmText, setResetConfirmText] = useState("");
  const [resetAdminPassword, setResetAdminPassword] = useState("");
  const [showResetPassword, setShowResetPassword] = useState(false);
  const [resetModalError, setResetModalError] = useState<string | null>(null);
  const [resetting, setResetting] = useState(false);

  const [countryFilter, setCountryFilter] = useState<string>("ALL");
  const [asOfDate, setAsOfDate] = useState<string>(dates.todayIso());

  // Data states
  const [settings, setSettings] = useState<SettingItem[]>([]);
  const [consentPolicies, setConsentPolicies] = useState<ConsentPolicyItem[]>([]);
  const [employees, setEmployees] = useState<EmployeeItem[]>([]);
  const [loading, setLoading] = useState(false);

  // Status/Alerts
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Modal states
  const [editSettingModal, setEditSettingModal] = useState<SettingItem | null>(null);
  const [settingNewValue, setSettingNewValue] = useState<string>("");
  const [settingEffectiveFrom, setSettingEffectiveFrom] = useState<string>(
    dates.todayIso()
  );
  const [historyKey, setHistoryKey] = useState<string | null>(null);
  const [historyItems, setHistoryItems] = useState<SettingItem[]>([]);

  // Check Tool State
  const [checkEmployeeId, setCheckEmployeeId] = useState<string>("");
  const [checkDate, setCheckDate] = useState<string>(dates.todayIso());
  const [resolvedResult, setResolvedResult] = useState<ResolvedSchedule | null>(null);


  // Budget-only roles: options are the active staff type list (DEC-60), shared app-wide.
  const staffTypes = useLookup("staff_grade_description", token);
  const loadingStaffTypes = !lookupLoaded("staff_grade_description");
  const [addingToList, setAddingToList] = useState<string | null>(null);

  // Consent Policy Modal
  const [showConsentModal, setShowConsentModal] = useState(false);
  const [newConsentPolicy, setNewConsentPolicy] = useState({
    version: 1,
    language: "en",
    title: "",
    body: "",
  });

  // Loaders
  const fetchSettings = async () => {
    setLoading(true);
    try {
      const countryParam = countryFilter !== "ALL" ? `&country=${countryFilter}` : "";
      const res = await fetch(`/api/v1/settings?as_of=${asOfDate}${countryParam}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) setSettings(await res.json());
    } catch {
      setErrorMessage("Failed to load company settings.");
    } finally {
      setLoading(false);
    }
  };

  const fetchConsentPolicies = async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/v1/consent-policies", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) setConsentPolicies(await res.json());
    } catch {
      setErrorMessage("Failed to load consent policies.");
    } finally {
      setLoading(false);
    }
  };

  const fetchEmployees = async () => {
    try {
      const res = await fetch("/api/v1/employees?limit=200", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setEmployees(data);
        if (data.length > 0 && !checkEmployeeId) {
          setCheckEmployeeId(data[0].id);
        }
      }
    } catch {
      // silent
    }
  };

  useEffect(() => {
    fetchEmployees();
  }, []);

  useEffect(() => {
    setErrorMessage(null);
    if (activeTab === "company" || activeTab === "budget" || activeTab === "leave" || activeTab === "password") {
      fetchSettings();
    } else if (activeTab === "timerules") {
    } else if (activeTab === "consent") {
      fetchConsentPolicies();
    }
  }, [activeTab, countryFilter, asOfDate]);

  // Handlers
  const handleOpenEditSetting = (item: SettingItem) => {
    setEditSettingModal(item);
    // The default password is never sent by the server (shown masked); start empty.
    setSettingNewValue(
      SECRET_KEYS.has(item.setting_key)
        ? ""
        : typeof item.value === "object"
          ? JSON.stringify(item.value)
          : String(item.value)
    );
    setSettingEffectiveFrom(dates.todayIso());
  };

  const handleSaveSetting = async () => {
    if (!editSettingModal) return;
    setErrorMessage(null);

    let parsedValue: any = settingNewValue;
    if (SECRET_KEYS.has(editSettingModal.setting_key)) {
      if (settingNewValue.trim().length < 8) {
        setErrorMessage("The default password needs at least 8 characters.");
        return;
      }
    } else try {
      parsedValue = JSON.parse(settingNewValue);
    } catch {
      // fallback to number or string
      if (!isNaN(Number(settingNewValue)) && settingNewValue.trim() !== "") {
        parsedValue = Number(settingNewValue);
      }
    }

    try {
      const res = await fetch(`/api/v1/settings/${editSettingModal.setting_key}`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          value: parsedValue,
          country: editSettingModal.country,
          effective_from: settingEffectiveFrom,
          unit: editSettingModal.unit,
        }),
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.message || "Failed to update setting.");
      }

      toast.success(
        `Setting '${editSettingModal.setting_key}' updated effective from ${settingEffectiveFrom}. Earlier dates remain unchanged.`
      );
      setEditSettingModal(null);
      fetchSettings();
    } catch (err: any) {
      setErrorMessage(err.message);
    }
  };

  const handleOpenHistory = async (key: string, country: string | null) => {
    setHistoryKey(key);
    try {
      const countryParam = country ? `?country=${country}` : "";
      const res = await fetch(`/api/v1/settings/${key}/history${countryParam}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) setHistoryItems(await res.json());
    } catch {
      setErrorMessage("Failed to load setting history.");
    }
  };

  const handleResolveSchedule = async () => {
    if (!checkEmployeeId) return;
    setLoading(true);
    setErrorMessage(null);

    try {
      const res = await fetch(
        `/api/v1/time-rules/resolve?employee_id=${checkEmployeeId}&date=${checkDate}`,
        {
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.message || "Failed to resolve schedule.");
      }
      const data = await res.json();
      setResolvedResult(data);
    } catch (err: any) {
      setErrorMessage(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleCreateConsentPolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    try {
      const res = await fetch("/api/v1/consent-policies", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(newConsentPolicy),
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.message || "Failed to publish consent policy.");
      }

      toast.success(`Consent notice version ${newConsentPolicy.version} published.`);
      setShowConsentModal(false);
      fetchConsentPolicies();
    } catch (err: any) {
      setErrorMessage(err.message);
    }
  };

  const parseRoleList = (val: any): string[] => {
    if (!val) return [];
    if (Array.isArray(val)) return val.map((x) => String(x).trim()).filter(Boolean);
    if (typeof val === "string") {
      const trimmed = val.trim();
      if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
        try {
          const parsed = JSON.parse(trimmed);
          if (Array.isArray(parsed)) {
            return parsed.map((x) => String(x).trim()).filter(Boolean);
          }
        } catch {
          // fallback
        }
      }
      return trimmed.split(",").map((x) => x.trim()).filter(Boolean);
    }
    return [];
  };

  const handleAddBudgetValueToList = async (value: string, confirmNearMatch = false) => {
    setErrorMessage(null);
    setAddingToList(value);
    try {
      const outcome = await addLookupValue("staff_grade_description", token, value, confirmNearMatch);
      if (outcome.kind === "added") {
        toast.success(`"${outcome.value}" added to the staff type list.`);
      } else if (outcome.kind === "near") {
        const hint = outcome.suggestions.length ? ` Similar: ${outcome.suggestions.join(", ")}.` : "";
        if ((await dialogs.confirm({ title: "Add this staff type?", message: `${outcome.message}${hint}\n\nAdd "${value}" to the staff type list anyway?`, confirmLabel: "Add anyway" }))) {
          await handleAddBudgetValueToList(value, true);
        }
      } else if (outcome.kind === "exists") {
        setErrorMessage(
          outcome.isActive
            ? `"${value}" is already in the staff type list as "${outcome.value}".`
            : `"${outcome.value}" is in the staff type list but inactive. Reactivate it under Managed Lists.`,
        );
      } else {
        setErrorMessage(outcome.message);
      }
    } finally {
      setAddingToList(null);
    }
  };

  const handleToggleBudgetRole = async (roleName: string) => {
    const budgetSetting = settings.find((s) => s.setting_key === "budget_only_staff_types");
    const currentList = parseRoleList(budgetSetting?.value);
    const isSelected = isBudgetOnly(currentList, roleName);
    const nextList = isSelected
      ? currentList.filter((r) => valueKey(r) !== valueKey(roleName))
      : [...currentList, roleName];

    try {
      const res = await fetch("/api/v1/settings/budget_only_staff_types", {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          value: nextList,
          country: countryFilter !== "ALL" ? countryFilter : null,
          effective_from: asOfDate || dates.todayIso(),
          unit: "list",
        }),
      });
      if (res.ok) {
        toast.success("Budget-only staff types updated.");
        await fetchSettings();
      } else {
        const err = await res.json().catch(() => ({}));
        setErrorMessage(problemFromBody(null, err, "Failed to update budget-only roles.").message);
      }
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to update budget-only roles.");
    }
  };

  const formatMinutes = (m: number) => {
    const hrs = Math.floor(m / 60);
    const mins = m % 60;
    return `${hrs.toString().padStart(2, "0")}:${mins.toString().padStart(2, "0")}`;
  };

  const closeResetModal = () => {
    setResetModalOpen(false);
    setResetConfirmText("");
    setResetAdminPassword("");
    setShowResetPassword(false);
    setResetModalError(null);
  };

  const handleResetDatabase = async () => {
    if (resetConfirmText !== "RESET" || !resetAdminPassword.trim()) return;
    setResetting(true);
    setResetModalError(null);
    setErrorMessage(null);
    try {
      const res = await fetch("/api/v1/settings/reset-database", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          confirmation_text: resetConfirmText,
          admin_password: resetAdminPassword,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new ApiError(problemFromBody(null, err, "Failed to reset database."));
      }
      const data = await res.json();
      toast.success(data.message || "Database reset to clean bootstrap state successfully.");
      setResetModalOpen(false);
      setResetConfirmText("");
      setResetAdminPassword("");
      setShowResetPassword(false);
      setResetModalError(null);
      fetchSettings();
      fetchConsentPolicies();
      fetchEmployees();
    } catch (err: any) {
      setResetModalError(err.message || "Failed to reset database.");
    } finally {
      setResetting(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            System Configuration & Time Rules
          </h1>
          <p className="text-sm text-slate-500">
            Effective-dated company settings, seasonal rules, planned schedule resolution, and
            calendars.
          </p>
        </div>

        {/* Global Controls (the Public Holidays tab has its own country and year) */}
        <div className={`flex flex-wrap items-center gap-3 ${activeTab === "holidays" ? "hidden" : ""}`}>
          <div className="flex items-center gap-1.5 bg-white border border-slate-200 rounded-lg p-1 text-xs">
            <span className="px-2 font-medium text-slate-500">Country:</span>
            {["ALL", ...countryCodes()].map((c) => (
              <button
                key={c}
                onClick={() => setCountryFilter(c)}
                className={`px-2.5 py-1 rounded font-semibold transition ${
                  countryFilter === c
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {c}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1.5 bg-white border border-slate-200 rounded-lg p-1 text-xs">
            <span className="px-2 font-medium text-slate-500 whitespace-nowrap">As Of:</span>
            <DatePicker
              fieldClassName="w-36"
              aria-label="As of date"
              value={asOfDate}
              onChange={(iso) => setAsOfDate(iso)}
              size="sm"
            />
          </div>
        </div>
      </div>

      {/* Side menu (client feedback, 22 Dec 2026: the tab strip scrolled sideways and Passwords
          was hard to find). Every section is listed, grouped, with the content beside it. */}
      <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
        <nav
          aria-label="Settings sections"
          className="shrink-0 rounded-xl border border-slate-200 bg-white p-2 lg:sticky lg:top-4 lg:w-60"
        >
          {settingsMenu(user?.role, resetAllowed).map((group) => (
            <div key={group.title} className="py-1">
              <div className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                {group.title}
              </div>
              <ul className="grid grid-cols-1 gap-0.5 sm:grid-cols-2 lg:grid-cols-1">
                {group.items.map((tab) => {
                  const Icon = tab.icon;
                  const isActive = activeTab === tab.id;
                  return (
                    <li key={tab.id}>
                      <button
                        type="button"
                        onClick={() => openTab(tab.id)}
                        aria-current={isActive ? "page" : undefined}
                        className={`flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium transition ${
                          isActive
                            ? "bg-indigo-50 text-indigo-700"
                            : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                        }`}
                      >
                        <Icon className="h-4 w-4 shrink-0" />
                        <span>{tab.label}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>

        <div className="min-w-0 flex-1 space-y-6">

      {/* Status & Error Alerts */}
      {errorMessage && (
        <div className="flex items-center gap-2.5 p-3.5 bg-rose-50 border border-rose-200 text-rose-800 rounded-xl text-sm shadow-sm animate-in fade-in">
          <AlertCircle className="w-5 h-5 flex-shrink-0 text-rose-600" />
          <span>{errorMessage}</span>
        </div>
      )}

      {/* TAB 1: Company Settings */}
      {activeTab === "company" && (
        <div className="space-y-4">
          <div className="bg-amber-50 border border-amber-200 rounded-xl p-3.5 text-xs text-amber-800 flex items-start gap-2.5">
            <Info className="w-4 h-4 flex-shrink-0 text-amber-600 mt-0.5" />
            <div>
              <span className="font-semibold">Effective-Dated Governance (BR-ST-04):</span> All
              settings are resolved as of the selected date. Changing a setting inserts a new dated
              version; earlier dates and finalized records remain intact and defensible.
            </div>
          </div>

          <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-sm">
            <table className="w-full text-left text-sm text-slate-600">
              <thead className="bg-slate-50 text-slate-700 font-semibold text-xs uppercase border-b border-slate-200">
                <tr>
                  <th className="py-3 px-4">Setting Key</th>
                  <th className="py-3 px-4">Country</th>
                  <th className="py-3 px-4">Effective Value</th>
                  <th className="py-3 px-4">Unit</th>
                  <th className="py-3 px-4">In Force From</th>
                  <th className="py-3 px-4">In Force To</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {settings.length === 0 ? (
                  <tr>
                    <td colSpan={7}>
                      <EmptyState compact title="No settings resolved for this country and date." />
                    </td>
                  </tr>
                ) : (
                  settings.map((item) => (
                    <tr key={item.id} className="hover:bg-slate-50 transition">
                      <td className="py-3 px-4 font-mono text-xs font-semibold text-slate-900">
                        {item.setting_key}
                      </td>
                      <td className="py-3 px-4">
                        {item.country ? (
                          <span className="px-2 py-0.5 rounded text-xs font-medium bg-slate-100 text-slate-700">
                            {item.country}
                          </span>
                        ) : (
                          <span className="text-slate-400 text-xs italic">Global</span>
                        )}
                      </td>
                      <td className="py-3 px-4 font-medium text-slate-900">
                        {typeof item.value === "object"
                          ? JSON.stringify(item.value)
                          : String(item.value)}
                      </td>
                      <td className="py-3 px-4 text-xs text-slate-500">{item.unit || "-"}</td>
                      <td className="py-3 px-4 text-xs text-slate-700 font-medium">
                        {item.effective_from}
                      </td>
                      <td className="py-3 px-4 text-xs text-slate-500">
                        {item.effective_to ? item.effective_to : "Current (open)"}
                      </td>
                      <td className="py-3 px-4 text-right space-x-2">
                        {user?.role === "ADMIN" && (
                          <button
                            onClick={() => handleOpenEditSetting(item)}
                            className="px-2.5 py-1 text-xs font-medium bg-slate-100 hover:bg-slate-200 text-slate-800 rounded transition"
                          >
                            {SECRET_KEYS.has(item.setting_key) ? "Change" : "Update"}
                          </button>
                        )}
                        <button
                          onClick={() => handleOpenHistory(item.setting_key, item.country)}
                          className="px-2 py-1 text-xs text-indigo-600 hover:bg-indigo-50 rounded transition inline-flex items-center gap-1"
                        >
                          <History className="w-3.5 h-3.5" />
                          History
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 2: Time Rules (DEC-71: levels) */}
      {activeTab === "timerules" && <TimeRulesPanel country={countryFilter} />}

      {/* TAB 3: Resolver Check Tool */}
      {activeTab === "checktool" && (
        <div className="space-y-6">
          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
            <h2 className="text-base font-semibold text-slate-900 flex items-center gap-2">
              <Sparkles className="w-5 h-5 text-indigo-600" />
              Schedule Explainer & Verification Tool
            </h2>
            <p className="text-xs text-slate-500">
              Simulate effective planned hours and break times for any worker on any date. Shows
              which rule won and how missing fields were inherited.
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-4 gap-4 pt-2">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Worker (Tally / Name)
                </label>
                <select
                  value={checkEmployeeId}
                  onChange={(e) => setCheckEmployeeId(e.target.value)}
                  className="w-full text-xs border border-slate-200 rounded-lg p-2 focus:ring-1 focus:ring-indigo-500"
                >
                  {employees.map((emp) => (
                    <option key={emp.id} value={emp.id}>
                      {emp.tally_id} - {emp.name} ({emp.role}
                      {emp.is_driver ? ", Driver" : ""})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <DatePicker
                  label="Work Date"
                  value={checkDate}
                  onChange={(iso) => setCheckDate(iso)}
                  size="lg"
                />
              </div>

              <div className="text-xs text-slate-500 self-end pb-2">
                Uses the worker&apos;s scheduled sites that day, in order (first site for the start times, last
                site for the end times).
              </div>

              <div className="flex items-end">
                <button
                  onClick={handleResolveSchedule}
                  disabled={loading}
                  className="w-full py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-xs font-medium shadow-sm transition flex items-center justify-center gap-1.5"
                >
                  {loading ? "Resolving..." : "Resolve Schedule"}
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>

          {resolvedResult && (
            <div className="space-y-4 animate-in fade-in">
              {/* Client example card layout - Clean Light Theme */}
              <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-2xs space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between border-b border-slate-200 pb-3 gap-2">
                  <div>
                    <span className="text-2xs font-mono font-bold tracking-wider uppercase text-indigo-600 bg-indigo-50 border border-indigo-100 px-2 py-0.5 rounded">
                      RESOLVED SCHEDULE AS OF {resolvedResult.date}
                    </span>
                    <h3 className="text-lg font-bold text-slate-900 mt-1">
                      Winning Primary Rule: {resolvedResult.winning_rule_name || "None"}
                    </h3>
                  </div>
                  <div className="text-left sm:text-right">
                    <span className="text-xs text-slate-400">Company Accommodation:</span>
                    <div className="text-xs font-semibold text-slate-800">
                      {resolvedResult.has_accommodation ? "Company Provided" : "None (n/a times)"}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-center">
                  <div className="bg-slate-50 p-3 rounded-lg border border-slate-200">
                    <div className="text-[11px] font-semibold text-slate-500 uppercase">Acc. Departure</div>
                    <div className="text-base font-bold font-mono text-slate-900 mt-0.5">
                      {resolvedResult.accommodation_start || "n/a"}
                    </div>
                  </div>
                  <div className="bg-slate-50 p-3 rounded-lg border border-slate-200">
                    <div className="text-[11px] font-semibold text-slate-500 uppercase">1st Site Entry</div>
                    <div className="text-base font-bold font-mono text-slate-900 mt-0.5">
                      {resolvedResult.first_site_start || "-"}
                    </div>
                  </div>
                  <div className="bg-slate-50 p-3 rounded-lg border border-slate-200">
                    <div className="text-[11px] font-semibold text-slate-500 uppercase">Planned Break</div>
                    <div className="text-base font-bold font-mono text-slate-900 mt-0.5">
                      {resolvedResult.break_minutes} min
                    </div>
                  </div>
                  <div className="bg-slate-50 p-3 rounded-lg border border-slate-200">
                    <div className="text-[11px] font-semibold text-slate-500 uppercase">Last Site Exit</div>
                    <div className="text-base font-bold font-mono text-slate-900 mt-0.5">
                      {resolvedResult.last_site_end || "-"}
                    </div>
                  </div>
                  <div className="bg-slate-50 p-3 rounded-lg border border-slate-200">
                    <div className="text-[11px] font-semibold text-slate-500 uppercase">Acc. Return</div>
                    <div className="text-base font-bold font-mono text-slate-900 mt-0.5">
                      {resolvedResult.accommodation_end || "n/a"}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-2 border-t border-slate-200">
                  <div className="bg-indigo-50/60 border border-indigo-100 p-3.5 rounded-lg text-center">
                    <div className="text-xs font-medium text-indigo-700">Planned Total Span</div>
                    <div className="text-xl font-bold font-mono text-indigo-950 mt-0.5">
                      {formatMinutes(resolvedResult.planned_total_minutes)}
                      <span className="text-xs font-normal text-indigo-600 ml-1">
                        ({resolvedResult.planned_total_minutes}m)
                      </span>
                    </div>
                  </div>
                  <div className="bg-emerald-50/60 border border-emerald-100 p-3.5 rounded-lg text-center">
                    <div className="text-xs font-medium text-emerald-700">Planned Worked Time</div>
                    <div className="text-xl font-bold font-mono text-emerald-950 mt-0.5">
                      {formatMinutes(resolvedResult.planned_worked_minutes)}
                      <span className="text-xs font-normal text-emerald-600 ml-1">
                        ({resolvedResult.planned_worked_minutes}m)
                      </span>
                    </div>
                  </div>
                  <div className="bg-amber-50/60 border border-amber-100 p-3.5 rounded-lg text-center">
                    <div className="text-xs font-medium text-amber-700">Standard Hours Shift</div>
                    <div className="text-xl font-bold font-mono text-amber-950 mt-0.5">
                      {resolvedResult.standard_hours_change_minutes} min
                    </div>
                  </div>
                </div>
              </div>

              {/* Explainer breakdown */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
                  <h4 className="text-xs font-semibold text-slate-900 uppercase tracking-wider">
                    Field-Level Sources (Inheritance Breakdown)
                  </h4>
                  <div className="divide-y divide-slate-100 text-xs">
                    {Object.entries(resolvedResult.winning_sources).map(([field, src]) => (
                      <div key={field} className="py-2 flex justify-between items-center">
                        <span className="font-mono text-slate-600">{field}:</span>
                        <div className="text-right">
                          <span className="font-semibold text-slate-800">{src.rule_name}</span>
                          <span className="ml-1 text-[10px] bg-slate-100 text-slate-600 px-1 py-0.5 rounded">
                            {field === "break_minutes" && resolvedResult.break_source === "SALARY_STRUCTURE"
                              ? "Crew break"
                              : levelLabel(src.level) || src.scope_type}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
                  <h4 className="text-xs font-semibold text-slate-900 uppercase tracking-wider">
                    Candidate Evaluation Trace
                  </h4>
                  <div className="space-y-2 text-xs">
                    {resolvedResult.matched_rules.map((rule) => (
                      <div
                        key={rule.rule_id}
                        className={`p-2 rounded border ${
                          rule.status === "WON"
                            ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                            : rule.status === "PARTIAL_INHERITED"
                            ? "bg-purple-50 border-purple-200 text-purple-900"
                            : "bg-slate-50 border-slate-200 text-slate-500"
                        }`}
                      >
                        <div className="flex justify-between items-center font-medium">
                          <span>{rule.rule_name}</span>
                          <span className="text-[10px] font-bold uppercase">{rule.status}</span>
                        </div>
                        {rule.reasons.length > 0 && (
                          <div className="text-[10px] text-slate-400 mt-1">
                            {rule.reasons.join(", ")}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 4: Public Holidays */}
      {activeTab === "holidays" && <PublicHolidays token={token} role={user?.role} />}

      {/* Managed lists: staff types and grade codes (DEC-60) */}
      {activeTab === "lists" && <ManagedListsPanel />}

      {activeTab === "countries" && user?.role === "ADMIN" && <CountriesPanel token={token} />}

      {/* TAB 5: Budget-Only Roles */}
      {activeTab === "budget" && (
        <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
          <div>
            <h3 className="text-base font-semibold text-slate-900">Budget-Only Staff Types</h3>
            <p className="text-xs text-slate-500">
              Per DEC-09 and BR-JB-07: staff types selected below (from the managed staff type
              list, see Managed Lists) are included strictly for contract budgeting; they are
              never scheduled and never tracked on phones.
            </p>
          </div>

          {(() => {
            const budgetSetting = settings.find((s) => s.setting_key === "budget_only_staff_types");
            const currentList = parseRoleList(budgetSetting?.value);
            const { notInList } = splitBudgetOnly(currentList, staffTypes);
            const canEditBudget = user?.role === "ADMIN"; // company settings are Admin only (DEC-67)
            const canAddToList = user?.role === "ADMIN"; // POST /lookups is Admin only (DEC-60)

            return (
              <>
                {loadingStaffTypes ? (
                  <SkeletonText lines={4} className="p-3" />
                ) : staffTypes.length === 0 ? (
                  <EmptyState compact title="The staff type list is empty. Add values under Managed Lists." />
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3 pt-2">
                    {staffTypes.map((role) => {
                      const isChecked = isBudgetOnly(currentList, role);

                      return (
                        <label
                          key={role}
                          className={`flex items-center gap-3 p-3 rounded-lg border cursor-pointer transition ${
                            isChecked
                              ? "bg-indigo-50 border-indigo-200 text-indigo-900"
                              : "bg-slate-50 border-slate-200 text-slate-700 hover:bg-slate-100"
                          }`}
                        >
                          <input
                            type="checkbox"
                            checked={isChecked}
                            disabled={!canEditBudget}
                            onChange={() => handleToggleBudgetRole(role)}
                            className="w-4 h-4 text-indigo-600 rounded focus:ring-indigo-500"
                          />
                          <span className="text-xs font-medium">{role}</span>
                        </label>
                      );
                    })}
                  </div>
                )}

                {notInList.length > 0 && (
                  <div className="mt-4 p-4 rounded-lg bg-amber-50/70 border border-amber-200 space-y-2">
                    <div>
                      <h4 className="text-xs font-semibold text-amber-900">Not in the staff type list</h4>
                      <p className="text-[11px] text-amber-700">
                        These saved budget-only values match no active staff type, so no job item or
                        employee can use them (for example values from a settings import).{" "}
                        {canAddToList
                          ? "Add each one to the staff type list, or remove it from the budget-only roles."
                          : "An Admin can add them to the staff type list; you can remove them here."}
                      </p>
                    </div>
                    <ul className="space-y-1.5">
                      {notInList.map((role) => (
                        <li
                          key={role}
                          className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 rounded-md bg-white border border-amber-300 text-xs text-amber-900"
                        >
                          <span className="font-medium">{role}</span>
                          <span className="flex items-center gap-2">
                            {canAddToList && (
                              <button
                                type="button"
                                disabled={addingToList === role}
                                onClick={() => handleAddBudgetValueToList(role)}
                                className="px-2 py-0.5 rounded border border-indigo-200 bg-indigo-50 text-indigo-700 font-semibold hover:bg-indigo-100 disabled:opacity-50"
                              >
                                {addingToList === role ? "Adding…" : "Add to list"}
                              </button>
                            )}
                            {canEditBudget && (
                              <button
                                type="button"
                                onClick={() => handleToggleBudgetRole(role)}
                                title={`Remove ${role} from budget-only roles`}
                                className="px-2 py-0.5 rounded border border-rose-200 text-rose-700 font-semibold hover:bg-rose-50"
                              >
                                Remove
                              </button>
                            )}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            );
          })()}
        </div>
      )}

      {/* Leave Types (DEC-78, Admin only): which leave types payroll pays */}
      {activeTab === "leave" && user?.role === "ADMIN" && (
        <LeaveTypesPanel
          setting={settings.find((s) => s.setting_key === "paid_leave_types")}
          countryFilter={countryFilter}
          asOfDate={asOfDate}
          token={token}
          onSaved={fetchSettings}
          onHistory={handleOpenHistory}
        />
      )}

      {/* TAB 6: Passwords (owner, 7 Dec 2026: one company default password) */}
      {activeTab === "password" && (
        <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4 max-w-2xl">
          <DefaultPasswordCard token={token} isAdmin={user?.role === "ADMIN"} />

          <div className="bg-slate-50 rounded-lg p-4 border border-slate-200 space-y-3 text-xs">
            <div className="flex justify-between items-center py-1">
              <span className="text-slate-600 font-medium">Scope:</span>
              <span className="font-semibold text-indigo-700">
                Unified (Web Dashboard + Mobile Worker App)
              </span>
            </div>
            <div className="flex justify-between items-center py-1">
              <span className="text-slate-600 font-medium">Default password valid for:</span>
              <span className="font-semibold text-slate-900">
                {settings.find((s) => s.setting_key === "default_password_max_days")?.value || 7} days
              </span>
            </div>
            <div className="flex justify-between items-center py-1">
              <span className="text-slate-600 font-medium">Reset Authority:</span>
              <span className="font-semibold text-emerald-700">Admin Only (manual action)</span>
            </div>
            <div className="flex justify-between items-center py-1">
              <span className="text-slate-600 font-medium">Device Binding (Mobile):</span>
              <span className="font-semibold text-slate-900">Locked to first registered phone</span>
            </div>
          </div>
        </div>
      )}

      {/* TAB 7: Consent Notice */}
      {activeTab === "consent" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-xs text-slate-500">
              Per DEC-56 and ADR-008: Published location consent notice versions. The mobile app
              prompts workers when a newer policy version is published.
            </p>
            {user?.role === "ADMIN" && (
              <button
                onClick={() => setShowConsentModal(true)}
                className="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium rounded-lg flex items-center gap-1.5 shadow-sm transition"
              >
                <Plus className="w-4 h-4" />
                Publish Policy
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4">
            {consentPolicies.map((p) => (
              <div
                key={p.id}
                className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-3"
              >
                <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 rounded text-xs font-bold bg-indigo-100 text-indigo-700">
                      v{p.version}
                    </span>
                    <span className="text-xs font-mono uppercase bg-slate-100 text-slate-600 px-1.5 py-0.5 rounded">
                      {p.language}
                    </span>
                    <h3 className="text-sm font-semibold text-slate-900">{p.title}</h3>
                  </div>
                  <span className="text-xs text-slate-400">
                    Published: {new Date(p.published_at).toLocaleDateString()}
                  </span>
                </div>
                <p className="text-xs text-slate-600 whitespace-pre-line leading-relaxed">
                  {p.body}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB: Archive & Retention (Admin Only) */}
      {activeTab === "system" && user?.role === "ADMIN" && (
        <div className="space-y-6">
          <ScheduledJobsPanel />
          <MapUsagePanel />
        </div>
      )}

      {activeTab === "archive" && user?.role === "ADMIN" && (
        <ArchiveSettings />
      )}

      {/* TAB 8: Clear Database (Admin Only) */}
      {activeTab === "database" && user?.role === "ADMIN" && resetAllowed && (
        <div className="space-y-6 max-w-4xl">
          <div className="bg-red-50 border border-red-200 rounded-xl p-6 space-y-4">
            <div className="flex items-start gap-3">
              <AlertCircle className="w-6 h-6 text-red-600 flex-shrink-0 mt-0.5" />
              <div>
                <h3 className="text-base font-bold text-red-900">
                  Danger Zone: Reset Database to Clean State
                </h3>
                <p className="text-sm text-red-700 mt-1 leading-relaxed">
                  This administrative operation completely clears all operational tables, including worksites,
                  job schedules, occurrence slots, employee profiles, salaries, reporting structures, documents,
                  and mobile device sessions.
                </p>
                <div className="mt-3 bg-white/80 border border-red-200 rounded-lg p-3 text-xs text-red-800 space-y-1 font-mono">
                  <div>• Retains bootstrap administrator: <strong>ADMIN001</strong>, with your current password</div>
                  <div>• Retains standard company default settings (password rules, etc.)</div>
                  <div>• All transactional data and master records will be permanently wiped</div>
                </div>
              </div>
            </div>

            <div className="pt-2 flex justify-end">
              <button
                type="button"
                onClick={() => setResetModalOpen(true)}
                className="px-4 py-2 bg-red-600 hover:bg-red-700 text-white text-sm font-semibold rounded-lg shadow-sm flex items-center gap-2 transition"
              >
                <Trash2 className="w-4 h-4" />
                Clear Database
              </button>
            </div>
          </div>
        </div>
      )}

        </div>
      </div>

      {/* MODAL: Edit Setting */}
      {editSettingModal && (
        <Modal
          open
          onClose={() => setEditSettingModal(null)}
          size="md"
          title={<>Update Setting: {editSettingModal.setting_key}</>}
          description={<>Country: {editSettingModal.country || "Global"}</>}
        >
          <div className="space-y-4">
            <div className="space-y-3 text-xs">
              <div>
                <label className="block font-medium text-slate-700 mb-1">
                  {SECRET_KEYS.has(editSettingModal.setting_key) ? "New default password" : "New Value"}
                </label>
                <input
                  type={SECRET_KEYS.has(editSettingModal.setting_key) ? "password" : "text"}
                  autoComplete="new-password"
                  value={settingNewValue}
                  onChange={(e) => setSettingNewValue(e.target.value)}
                  className="w-full border border-slate-200 rounded-lg p-2 font-mono text-xs focus:ring-1 focus:ring-indigo-500"
                />
              </div>

              <div>
                <DatePicker
                  label="Effective From Date"
                  value={settingEffectiveFrom}
                  onChange={(iso) => setSettingEffectiveFrom(iso)}
                  size="lg"
                />
              </div>

              {/* Requirement: Prominent banner on every change */}
              <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg text-amber-800 text-[11px] leading-relaxed">
                <strong>Governance Rule:</strong> Affects dates from{" "}
                <span className="underline font-bold">{settingEffectiveFrom}</span>; earlier days
                and approved payroll remain unchanged.
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                onClick={() => setEditSettingModal(null)}
                className="px-3 py-1.5 border border-slate-200 text-slate-600 rounded-lg text-xs hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                onClick={handleSaveSetting}
                className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-xs font-medium shadow-sm"
              >
                Save Effective Row
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* MODAL: Setting History */}
      {historyKey && (
        <Modal
          open
          onClose={() => setHistoryKey(null)}
          size="lg"
          title={<span className="inline-flex items-center gap-2">Audit History: {historyKey}</span>}
          description="Chronological effective-dated record versions"
        >
          <div className="space-y-2 pr-1">
            {historyItems.map((h, i) => (
              <div
                key={h.id}
                className={`p-3 rounded-lg border text-xs space-y-1 ${
                  i === 0
                    ? "bg-indigo-50 border-indigo-200 text-indigo-900"
                    : "bg-slate-50 border-slate-200 text-slate-600"
                }`}
              >
                <div className="flex justify-between font-medium">
                  <span>
                    Range: <strong>{h.effective_from}</strong> to{" "}
                    <strong>{h.effective_to || "Current"}</strong>
                  </span>
                  <span className="font-mono">
                    {h.country ? `[${h.country}]` : "[Global]"}
                  </span>
                </div>
                <div className="font-mono font-bold text-slate-900">
                  Value: {typeof h.value === "object" ? JSON.stringify(h.value) : String(h.value)}{" "}
                  {h.unit || ""}
                </div>
              </div>
            ))}
          </div>
        </Modal>
      )}



      {/* MODAL: Consent Policy */}
      {showConsentModal && (
        <Modal
          open
          onClose={() => setShowConsentModal(false)}
          size="md"
          title="Publish Consent Notice Version"
        >
          <div className="space-y-4">
            <form onSubmit={handleCreateConsentPolicy} className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Version Number</label>
                  <input
                    type="number"
                    required
                    min={1}
                    value={newConsentPolicy.version}
                    onChange={(e) =>
                      setNewConsentPolicy({ ...newConsentPolicy, version: Number(e.target.value) })
                    }
                    className="w-full border border-slate-200 rounded-lg p-2 font-mono"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Language</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. en, ar"
                    value={newConsentPolicy.language}
                    onChange={(e) =>
                      setNewConsentPolicy({ ...newConsentPolicy, language: e.target.value })
                    }
                    className="w-full border border-slate-200 rounded-lg p-2 font-mono"
                  />
                </div>
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Notice Title</label>
                <input
                  type="text"
                  required
                  value={newConsentPolicy.title}
                  onChange={(e) =>
                    setNewConsentPolicy({ ...newConsentPolicy, title: e.target.value })
                  }
                  className="w-full border border-slate-200 rounded-lg p-2"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Policy Body Text</label>
                <textarea
                  rows={4}
                  required
                  value={newConsentPolicy.body}
                  onChange={(e) =>
                    setNewConsentPolicy({ ...newConsentPolicy, body: e.target.value })
                  }
                  className="w-full border border-slate-200 rounded-lg p-2"
                />
              </div>
              <p
                role="note"
                className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-amber-800"
              >
                Phones stop tracking until each worker accepts the new notice, so attendance is
                missed until they do. Publish outside working hours.
              </p>
              <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setShowConsentModal(false)}
                  className="px-3 py-1.5 border border-slate-200 rounded-lg"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-1.5 bg-indigo-600 text-white rounded-lg font-medium"
                >
                  Publish Notice
                </button>
              </div>
            </form>
          </div>
        </Modal>
      )}

      {/* MODAL: Confirm Database Reset */}
      {resetModalOpen && (
        <Modal
          open
          onClose={closeResetModal}
          dismissible={!resetting}
          size="md"
          title="Confirm Complete Database Reset"
        >
          <div className="space-y-4">
            <p className="text-xs text-slate-600 leading-relaxed">
              This action cannot be undone. All imported worksites, employees, attendance occurrences, and salaries will be permanently deleted.
            </p>
            <div className="p-3 bg-red-50 border border-red-200 rounded-lg text-xs text-red-900">
              Please type <strong className="font-mono font-bold">RESET</strong> and enter your current Admin password to confirm:
            </div>
            {resetModalError && (
              <div className="p-2.5 bg-red-100 border border-red-300 rounded-lg text-xs text-red-800 font-medium">
                {resetModalError}
              </div>
            )}
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Confirmation Text *
                </label>
                <input
                  type="text"
                  placeholder="Type RESET"
                  value={resetConfirmText}
                  onChange={(e) => setResetConfirmText(e.target.value)}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm font-mono focus:outline-none focus:ring-2 focus:ring-red-500"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Admin Password *
                </label>
                <div className="relative">
                  <input
                    type={showResetPassword ? "text" : "password"}
                    placeholder="Enter your current Admin password"
                    value={resetAdminPassword}
                    onChange={(e) => setResetAdminPassword(e.target.value)}
                    className="w-full px-3 pr-10 py-2 border border-slate-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-red-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowResetPassword((v) => !v)}
                    aria-label={showResetPassword ? "Hide admin password" : "Show admin password"}
                    className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600"
                  >
                    {showResetPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>
            </div>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={closeResetModal}
                disabled={resetting}
                className="px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 rounded-lg transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleResetDatabase}
                disabled={resetConfirmText !== "RESET" || !resetAdminPassword.trim() || resetting}
                className="px-4 py-2 bg-red-600 hover:bg-red-700 disabled:opacity-40 disabled:cursor-not-allowed text-white text-xs font-semibold rounded-lg shadow-sm flex items-center gap-2 transition"
              >
                <Trash2 className="w-3.5 h-3.5" />
                {resetting ? "Resetting Database..." : "Permanently Reset Database"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
};
