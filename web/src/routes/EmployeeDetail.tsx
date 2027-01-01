import React, { useState, useEffect } from "react";
import { currencyForCountry, formatMoney } from "../features/format/money";
import { useParams, Link } from "@tanstack/react-router";
import { useAuth } from "../context/AuthContext";
import { RESET_TITLE, resetMessage, resetOutcome } from "../features/admin/defaultPassword";
import {
  User as UserIcon,
  GitFork,
  FileText,
  Smartphone,
  History,
  ArrowLeft,
  KeyRound,
  Trash2,
  Plus,
  AlertCircle,
  CheckCircle,
  DollarSign,
  TrendingUp,
  TrendingDown,
  Download,
  ShieldAlert,
  Pencil,
  PowerOff,
  RotateCcw,
  Eye,
  EyeOff,
  AlertTriangle,
  Loader2,
  Truck,
} from "lucide-react";
import { LookupSelect } from "../components/lookups/LookupSelect";
import { canBeDriver } from "../features/lookups/lookupUtils";
import { ApiError, Button, DatePicker, EmptyState, ensureOk, Modal, problemFromBody, Skeleton, SkeletonTable, SkeletonText, Tooltip, useDialogs, useToast, dates } from "../ui";
import { TimeRulesSection } from "../features/timeRules/TimeRulesSection";
import { countryLabel } from "../features/countries";
import { CountryCorrectionDialog } from "../features/employees/CountryCorrectionDialog";
import { CountryMoveDialog } from "../features/employees/CountryMoveDialog";
import { correctionUnavailableReason, type CountryCorrectionCheck } from "../features/employees/countryCorrection";

interface AttributeHistoryItem {
  id: string;
  employee_id: string;
  attribute_name: string;
  old_value: string | null;
  new_value: string;
  effective_from: string;
  reason: string;
  actor_user_id?: string | null;
  actor_role: string;
  created_at: string;
}

interface PendingProfileChangeItem {
  id: string;
  attribute_name: "GRADE_CODE" | "STAFF_GRADE_DESCRIPTION" | "IS_DRIVER" | "COUNTRY";
  new_value: string;
  effective_from: string;
  status: string;
  reason: string;
}

const PENDING_ATTRIBUTE_LABEL: Record<PendingProfileChangeItem["attribute_name"], string> = {
  GRADE_CODE: "Grade code",
  STAFF_GRADE_DESCRIPTION: "Staff grade description",
  IS_DRIVER: "Driver",
  COUNTRY: "Country",
};

function pendingValueLabel(item: PendingProfileChangeItem): string {
  if (item.attribute_name === "IS_DRIVER") return item.new_value === "true" ? "Yes" : "No";
  if (item.attribute_name === "COUNTRY") return countryLabel(item.new_value);
  return item.new_value;
}

export const EmployeeDetail: React.FC = () => {
  const toast = useToast();
  const dialogs = useDialogs();
  const { employeeId } = useParams({ strict: false }) as { employeeId: string };
  const { token, user } = useAuth();

  const [employee, setEmployee] = useState<any>(null);
  const [accommodations, setAccommodations] = useState<any[]>([]);
  const [reportingLines, setReportingLines] = useState<any[]>([]);
  const [documents, setDocuments] = useState<any[]>([]);
  const [devices, setDevices] = useState<any[]>([]);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [salaryHistory, setSalaryHistory] = useState<any>(null);
  const [activeTab, setActiveTab] = useState<"profile" | "salary" | "hierarchy" | "documents" | "device" | "history">("profile");
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Profile edit state
  const [editWeeklyOff, setEditWeeklyOff] = useState("");
  const [editBreakOverride, setEditBreakOverride] = useState<number | "">("");
  // Admin only; required and never guessed (owner, 22 Dec 2026).
  const [editJoinDate, setEditJoinDate] = useState("");
  const [editPhone, setEditPhone] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editAccommodationId, setEditAccommodationId] = useState("");

  // Add document state
  const [newDocType, setNewDocType] = useState("VISA");
  const [newDocExpiry, setNewDocExpiry] = useState("");

  // Hierarchy editing state (Admin only)
  const [allManagers, setAllManagers] = useState<any[]>([]);
  const [newRelType, setNewRelType] = useState<"SUPERVISOR" | "SUPERINTENDENT" | "ENGINEER">("SUPERVISOR");
  const [newManagerId, setNewManagerId] = useState("");
  const [savingHierarchy, setSavingHierarchy] = useState(false);

  // Batch 4: Hierarchy Violations Modal (Admin only)
  const [violationsModalOpen, setViolationsModalOpen] = useState(false);
  const [hierarchyViolations, setHierarchyViolations] = useState<any[]>([]);
  const [loadingViolations, setLoadingViolations] = useState(false);
  const [actionInProgress, setActionInProgress] = useState<string | null>(null);

  // Profile details edit (designation, grade, driver)
  const [editDetailsModalOpen, setEditDetailsModalOpen] = useState(false);
  const [detailDesig, setDetailDesig] = useState("");
  const [detailGrade, setDetailGrade] = useState("");
  const [detailDriver, setDetailDriver] = useState(false);
  const [detailReason, setDetailReason] = useState("");
  const [detailEffective, setDetailEffective] = useState("");
  const [savingDetails, setSavingDetails] = useState(false);
  const [pendingChanges, setPendingChanges] = useState<PendingProfileChangeItem[]>([]);
  // Move to another country (DEC-86) or correct one entered by mistake (DEC-87), Admin only.
  const [countryMoveOpen, setCountryMoveOpen] = useState(false);
  const [countryCorrectionOpen, setCountryCorrectionOpen] = useState(false);
  const [correctionCheck, setCorrectionCheck] = useState<CountryCorrectionCheck | null>(null);

  // Attribute history
  const [attributeHistoryModalOpen, setAttributeHistoryModalOpen] = useState(false);
  const [attributeHistory, setAttributeHistory] = useState<AttributeHistoryItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);

  // Phase 13 DSAR and Consent actions
  const [exportingDsar, setExportingDsar] = useState(false);
  const [withdrawingConsent, setWithdrawingConsent] = useState(false);

  // Batch 3: Change Tally ID (Admin only)
  const [tallyModalOpen, setTallyModalOpen] = useState(false);
  const [newTallyId, setNewTallyId] = useState("");
  const [tallyReason, setTallyReason] = useState("");
  const [tallyCheck, setTallyCheck] = useState<any | null>(null);
  const [checkingTally, setCheckingTally] = useState(false);
  const [confirmReuse, setConfirmReuse] = useState(false);
  const [submittingTally, setSubmittingTally] = useState(false);
  const [tallyModalError, setTallyModalError] = useState<string | null>(null);

  // Batch 3: Deactivate / Reactivate Employee (Admin only)
  const [deactivateModalOpen, setDeactivateModalOpen] = useState(false);
  // The last day worked and paid for (DEC-90); schedules after it are cancelled.
  const [deactivateLastWorkingDay, setDeactivateLastWorkingDay] = useState(() =>
    dates.todayIso()
  );
  // A deactivated employee's last working day (DEC-90): payroll pays up to it; without it they
  // are left out of payroll drafts and listed in the draft's issues.
  const [lastWorkingDayEdit, setLastWorkingDayEdit] = useState("");
  const [savingLastWorkingDay, setSavingLastWorkingDay] = useState(false);
  const [deactivateReason, setDeactivateReason] = useState("");
  const [deactivateConfirmText, setDeactivateConfirmText] = useState("");
  const [deactivatePassword, setDeactivatePassword] = useState("");
  const [showDeactivatePassword, setShowDeactivatePassword] = useState(false);
  const [deactivateImpact, setDeactivateImpact] = useState<any | null>(null);
  const [loadingImpact, setLoadingImpact] = useState(false);
  const [submittingDeactivate, setSubmittingDeactivate] = useState(false);
  const [deactivateError, setDeactivateError] = useState<string | null>(null);

  const [reactivateModalOpen, setReactivateModalOpen] = useState(false);
  const [reactivateReason, setReactivateReason] = useState("");
  const [reactivateConfirmText, setReactivateConfirmText] = useState("");
  const [reactivatePassword, setReactivatePassword] = useState("");
  const [showReactivatePassword, setShowReactivatePassword] = useState(false);
  const [submittingReactivate, setSubmittingReactivate] = useState(false);
  const [reactivateError, setReactivateError] = useState<string | null>(null);

  // Live check new tally_id when modal is open
  useEffect(() => {
    if (!tallyModalOpen || !newTallyId.trim() || !token) {
      setTallyCheck(null);
      return;
    }
    const timer = setTimeout(async () => {
      setCheckingTally(true);
      try {
        const res = await fetch(
          `/api/v1/employees/check-tally-id?tally_id=${encodeURIComponent(
            newTallyId.trim()
          )}&exclude_employee_id=${encodeURIComponent(employeeId)}`,
          { headers: { Authorization: `Bearer ${token}` } }
        );
        if (res.ok) {
          setTallyCheck(await res.json());
        }
      } catch {
        setTallyCheck(null);
      } finally {
        setCheckingTally(false);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [tallyModalOpen, newTallyId, token, employeeId]);

  // Live fetch deactivation impact whenever modal opens or effective date changes
  useEffect(() => {
    if (!deactivateModalOpen || !token || !employeeId) return;
    let active = true;
    const loadImpact = async () => {
      setLoadingImpact(true);
      try {
        const qs = deactivateLastWorkingDay
          ? `?last_working_day=${encodeURIComponent(deactivateLastWorkingDay)}`
          : "";
        const res = await fetch(`/api/v1/employees/${employeeId}/deactivation-impact${qs}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok && active) {
          setDeactivateImpact(await res.json());
        }
      } catch {
        if (active) setDeactivateImpact(null);
      } finally {
        if (active) setLoadingImpact(false);
      }
    };
    loadImpact();
    return () => {
      active = false;
    };
  }, [deactivateModalOpen, deactivateLastWorkingDay, token, employeeId]);

  const handleChangeTallyId = async (e: React.FormEvent) => {
    e.preventDefault();
    // Batch 10 C: a Tally ID change can't be undone, so the user types CHANGE first.
    if (
      !(await dialogs.confirm({
        title: `Change Tally ID to ${newTallyId.trim()}?`,
        message: "Payroll, imports and the mobile app use the new ID from now on. This cannot be undone.",
        confirmLabel: "Change Tally ID",
        variant: "destructive",
        requireText: "CHANGE",
      }))
    )
      return;
    setTallyModalError(null);
    setSubmittingTally(true);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/change-tally-id`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          new_tally_id: newTallyId.trim(),
          reason: tallyReason.trim() || "Temp to permanent Tally ID update",
          confirm_reuse: confirmReuse,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new ApiError(problemFromBody(null, data, "Failed to change Tally ID"));
      }
      setTallyModalOpen(false);
      setNewTallyId("");
      setTallyReason("");
      setConfirmReuse(false);
      toast.success(
        `Tally ID updated to ${data.tally_id}. Employee login username has been updated automatically; please inform the worker to sign in with the new Tally ID on their next login.`
      );
      await fetchData();
    } catch (err: any) {
      setTallyModalError(err.message || "Failed to update Tally ID");
    } finally {
      setSubmittingTally(false);
    }
  };

  const handleDeactivateEmployee = async (e: React.FormEvent) => {
    e.preventDefault();
    setDeactivateError(null);
    setSubmittingDeactivate(true);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/deactivate`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          reason: deactivateReason.trim(),
          last_working_day: deactivateLastWorkingDay || null,
          confirmation_text: deactivateConfirmText.trim(),
          admin_password: deactivatePassword,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new ApiError(problemFromBody(null, data, "Failed to deactivate employee"));
      }
      setDeactivateModalOpen(false);
      setDeactivateReason("");
      setDeactivateConfirmText("");
      setDeactivatePassword("");
      toast.success(data.message || "Employee deactivated cleanly.");
      await fetchData();
    } catch (err: any) {
      setDeactivateError(err.message || "Deactivation failed");
    } finally {
      setSubmittingDeactivate(false);
    }
  };

  const handleReactivateEmployee = async (e: React.FormEvent) => {
    e.preventDefault();
    setReactivateError(null);
    setSubmittingReactivate(true);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/reactivate`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          reason: reactivateReason.trim(),
          confirmation_text: reactivateConfirmText.trim(),
          admin_password: reactivatePassword,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new ApiError(problemFromBody(null, data, "Failed to reactivate employee"));
      }
      setReactivateModalOpen(false);
      setReactivateReason("");
      setReactivateConfirmText("");
      setReactivatePassword("");
      toast.success(data.message || "Employee reactivated cleanly (Option A — no past shifts restored).");
      await fetchData();
    } catch (err: any) {
      setReactivateError(err.message || "Reactivation failed");
    } finally {
      setSubmittingReactivate(false);
    }
  };

  const handleExportDsar = async () => {
    setExportingDsar(true);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/export-dsar`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error("Failed to export employee DSAR");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `dsar_${employee?.tally_id || employeeId}_${dates.todayIso()}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success("DSAR package exported successfully.");
    } catch (err: any) {
      setErrorMessage(err.message || "DSAR export failed");
    } finally {
      setExportingDsar(false);
    }
  };

  const handleWithdrawConsent = async () => {
    const reason = (await dialogs.prompt({ title: "Withdraw consent", input: { label: "Reason (e.g. employee request, contract review)", required: true, multiline: true }, confirmLabel: "Withdraw consent", variant: "destructive" }));
    if (!reason) return;
    setWithdrawingConsent(true);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/withdraw-consent`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ reason }),
      });
      await ensureOk(res, "Failed to withdraw consent");
      toast.success("Consent withdrawn successfully. Mobile tracking events will now be rejected with HTTP 403.");
      fetchData();
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to record consent withdrawal");
    } finally {
      setWithdrawingConsent(false);
    }
  };

  const fetchData = async () => {
    if (!employeeId) return;
    setLoading(true);
    try {
      const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

      // 1. Employee
      const empRes = await fetch(`/api/v1/employees/${employeeId}`, { headers });
      if (empRes.ok) {
        const empData = await empRes.json();
        setEmployee(empData);
        setEditWeeklyOff(empData.weekly_off_day || "");
        setEditBreakOverride(empData.break_override_minutes ?? "");
        setEditJoinDate(empData.join_date || "");
        setEditPhone(empData.phone || "");
        setEditEmail(empData.email || "");
        setEditAccommodationId(empData.accommodation_id || "");
        if (empData.role === "SUPERVISOR") {
          setNewRelType("SUPERINTENDENT");
        } else {
          setNewRelType("SUPERVISOR");
        }
      }

      // Accommodations list
      const accRes = await fetch(`/api/v1/accommodations`, { headers });
      if (accRes.ok) {
        setAccommodations(await accRes.json());
      }

      // 2. Reporting lines
      const repRes = await fetch(`/api/v1/employees/${employeeId}/reporting-lines`, { headers });
      if (repRes.ok) setReportingLines(await repRes.json());

      // 3. Documents
      const docRes = await fetch(`/api/v1/employees/${employeeId}/documents`, { headers });
      if (docRes.ok) setDocuments(await docRes.json());

      // 4. Salary history
      const salRes = await fetch(`/api/v1/employees/${employeeId}/salary`, { headers });
      if (salRes.ok) setSalaryHistory(await salRes.json());

      // 5. Devices, Audit Logs & Candidate Managers (Admin only)
      if (user?.role === "ADMIN") {
        const devRes = await fetch(`/api/v1/employees/${employeeId}/devices`, { headers });
        if (devRes.ok) setDevices(await devRes.json());

        const auditRes = await fetch(`/api/v1/audit-logs?entity_type=employee&entity_id=${employeeId}`, { headers });
        if (auditRes.ok) setAuditLogs(await auditRes.json());

        // The Country row: a pending move, and whether a correction is possible (DEC-86/87).
        await loadPendingChanges();
        const corrRes = await fetch(`/api/v1/employees/${employeeId}/country-correction`, { headers });
        setCorrectionCheck(corrRes.ok ? ((await corrRes.json()) as CountryCorrectionCheck) : null);

        const mgrsRes = await fetch(`/api/v1/employees?is_active=true&limit=1000`, { headers });
        if (mgrsRes.ok) {
          const allEmps = await mgrsRes.json();
          setAllManagers(
            allEmps.filter(
              (m: any) => m.id !== employeeId && m.role !== "ADMIN" && m.tally_id !== "ADMIN001"
            )
          );
        }
      }
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, [employeeId, user]);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    try {
      const payload: any = {
        version: employee.version,
        weekly_off_day: editWeeklyOff || null,
        break_override_minutes: editBreakOverride !== "" ? Number(editBreakOverride) : null,
        accommodation_id: editAccommodationId || null,
        phone: editPhone || null,
        email: editEmail || null,
      };
      if (user?.role === "ADMIN" && editJoinDate && editJoinDate !== (employee.join_date || "")) {
        payload.join_date = editJoinDate;
      }

      const res = await fetch(`/api/v1/employees/${employeeId}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new ApiError(problemFromBody(null, err, "Save failed"));
      }

      const updated = await res.json();
      setEmployee(updated);
      toast.success("Profile updated successfully!");
    } catch (err: any) {
      setErrorMessage(err.message);
    }
  };

  const handleSaveLastWorkingDay = async () => {
    if (!lastWorkingDayEdit) return;
    setErrorMessage(null);
    setSavingLastWorkingDay(true);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ version: employee.version, employment_end_date: lastWorkingDayEdit }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new ApiError(problemFromBody(null, err, "Save failed"));
      }
      setEmployee(await res.json());
      setLastWorkingDayEdit("");
      toast.success("Last working day saved. Re-run the payroll draft of that month.");
    } catch (err: any) {
      setErrorMessage(err.message);
    } finally {
      setSavingLastWorkingDay(false);
    }
  };

  const handleResetPassword = async () => {
    if (
      !(await dialogs.confirm({
        title: RESET_TITLE,
        message: resetMessage(employee.tally_id),
        confirmLabel: "Reset password",
        variant: "destructive",
      }))
    )
      return;
    setErrorMessage(null);

    try {
      const res = await fetch(`/api/v1/employees/${employee.id}/reset-password`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json();
      if (!res.ok) throw new ApiError(problemFromBody(null, data, "Failed to reset password"));
      const outcome = resetOutcome(data);
      toast[outcome.tone](outcome.title, outcome.detail);
    } catch (err: any) {
      setErrorMessage(err.message);
    }
  };

  const handleRevokeDevice = async (deviceId: string) => {
    if (!(await dialogs.confirm({ title: "Revoke device binding?", message: "Revoke this device binding?", confirmLabel: "Revoke", variant: "destructive" }))) return;
    try {
      const res = await fetch(`/api/v1/devices/${deviceId}/revoke`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        fetchData();
        toast.success("Device binding revoked.");
      }
    } catch (err: any) {
      setErrorMessage(err.message);
    }
  };

  const handleAddReportingLine = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newManagerId) return;

    const mgr = allManagers.find((m) => m.id === newManagerId);
    const mgrLabel = mgr ? `${mgr.name} (${mgr.role})` : "selected leader";
    if (!(await dialogs.confirm({ title: "Assign reporting line?", message: `Are you sure you want to assign direct reporting line to ${mgrLabel} as ${newRelType}?`, confirmLabel: "Assign" }))) {
      return;
    }

    setSavingHierarchy(true);
    setErrorMessage(null);
    try {
      const headers = {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      };

      // If assigning a SUPERVISOR and a direct supervisor already exists, replace it atomically
      if (newRelType === "SUPERVISOR") {
        const existingSup = reportingLines.find(
          (l) => l.is_direct && l.relationship === "SUPERVISOR"
        );
        if (existingSup) {
          if (existingSup.manager_id === newManagerId) {
            setErrorMessage("This supervisor is already assigned.");
            return;
          }
          const delRes = await fetch(
            `/api/v1/employees/${employeeId}/reporting-lines/${existingSup.id}`,
            { method: "DELETE", headers: { Authorization: `Bearer ${token}` } }
          );
          if (!delRes.ok) {
            const err = await delRes.json().catch(() => ({}));
            throw new ApiError(problemFromBody(null, err, "Failed to replace existing supervisor."));
          }
        }
      }

      const res = await fetch(`/api/v1/employees/${employeeId}/reporting-lines`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          manager_id: newManagerId,
          relationship: newRelType,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new ApiError(problemFromBody(null, err, "Failed to assign reporting line."));
      }

      setNewManagerId("");
      toast.success("Reporting line updated successfully.");
      await fetchData();
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to update hierarchy.");
    } finally {
      setSavingHierarchy(false);
    }
  };

  const loadPendingChanges = async () => {
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/pending-profile-changes`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setPendingChanges(res.ok ? ((await res.json()) as PendingProfileChangeItem[]) : []);
    } catch {
      setPendingChanges([]);
    }
  };

  const handleCancelPendingChange = async (item: PendingProfileChangeItem) => {
    const label = `${PENDING_ATTRIBUTE_LABEL[item.attribute_name]} → ${pendingValueLabel(item)} from ${item.effective_from}`;
    const message = item.attribute_name === "COUNTRY" ? `${label}. The salary entered for that date is removed too.` : label;
    if (!(await dialogs.confirm({ title: "Cancel scheduled change?", message, confirmLabel: "Cancel change", variant: "destructive" }))) return;
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/pending-profile-changes/${item.id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      await ensureOk(res, "Failed to cancel the scheduled change.");
      toast.success("Scheduled change cancelled.");
    } catch (err: any) {
      toast.error(err.message || "Failed to cancel the scheduled change.");
    }
    await loadPendingChanges();
    // A cancelled country move also removed its salary row (DEC-86).
    if (item.attribute_name === "COUNTRY") await fetchData();
  };

  const handleSaveProfileDetails = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detailReason.trim()) {
      toast.warning("A reason for this change is required for audit compliance.");
      return;
    }
    setSavingDetails(true);
    setErrorMessage(null);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/profile-details`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          staff_grade_description: detailDesig.trim() || null,
          grade_code: detailGrade.trim() || null,
          is_driver: detailDriver,
          effective_from: detailEffective || null,
          reason: detailReason.trim(),
        }),
      });
      await ensureOk(res, "Failed to update profile details.");
      const todayIso = new Date().toLocaleDateString("en-CA");
      setEditDetailsModalOpen(false);
      toast.success(
        detailEffective && detailEffective > todayIso
          ? `Changes scheduled from ${detailEffective}; the daily job applies them on that day.`
          : "Employee designation, grade, and driver status updated.",
      );
      await fetchData();
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to update profile details.");
    } finally {
      setSavingDetails(false);
    }
  };

  const openAttributeHistory = async () => {
    setAttributeHistoryModalOpen(true);
    setHistoryLoading(true);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/attribute-history`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setAttributeHistory(data || []);
      }
    } catch (err) {
      console.error("Failed to load attribute history", err);
      setAttributeHistory([]);
    } finally {
      setHistoryLoading(false);
    }
  };

  const handleRemoveReportingLine = async (lineId: string, managerLabel: string) => {
    if (!(await dialogs.confirm({ title: "Remove reporting line?", message: `Remove direct reporting line to ${managerLabel}?`, confirmLabel: "Remove", variant: "destructive" }))) return;
    setSavingHierarchy(true);
    setErrorMessage(null);
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/reporting-lines/${lineId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new ApiError(problemFromBody(null, err, "Failed to remove reporting line."));
      }
      toast.success("Reporting line removed.");
      await fetchData();
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to remove reporting line.");
    } finally {
      setSavingHierarchy(false);
    }
  };

  const fetchHierarchyViolations = async () => {
    setLoadingViolations(true);
    try {
      const res = await fetch("/api/v1/employees/hierarchy-violations", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        setHierarchyViolations(await res.json());
      }
    } catch (e) {
      console.error(e);
    } finally {
      setLoadingViolations(false);
    }
  };

  const handleDeactivateViolation = async (lineId: string) => {
    if (!(await dialogs.confirm({ title: "Deactivate reporting line?", message: "Are you sure you want to deactivate this reporting line?", confirmLabel: "Deactivate", variant: "destructive", requireText: "DEACTIVATE" }))) return;
    setActionInProgress(lineId);
    try {
      const res = await fetch(`/api/v1/employees/hierarchy-violations/${lineId}/deactivate`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new ApiError(problemFromBody(null, err, "Failed to deactivate line"));
      }
      toast.success("Reporting line deactivated.");
      await fetchHierarchyViolations();
      await fetchData();
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to deactivate line.");
    } finally {
      setActionInProgress(null);
    }
  };

  const handleMoveViolationToSupervisor = async (lineId: string) => {
    if (!(await dialogs.confirm({ title: "Move leadership link?", message: "Move this leadership link to the worker's supervisor and deactivate the worker's direct link?", confirmLabel: "Move link" }))) return;
    setActionInProgress(lineId);
    try {
      const res = await fetch(`/api/v1/employees/hierarchy-violations/${lineId}/move-to-supervisor`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new ApiError(problemFromBody(null, err, "Failed to move line"));
      }
      toast.success("Reporting line moved to supervisor.");
      await fetchHierarchyViolations();
      await fetchData();
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to move line.");
    } finally {
      setActionInProgress(null);
    }
  };

  const handleExportViolationsExcel = async () => {
    try {
      const res = await fetch("/api/v1/employees/hierarchy-violations/export", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error("Export failed");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "hierarchy_violations.xlsx";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to export Excel");
    }
  };

  const handleAddDocument = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newDocExpiry) return;
    try {
      const res = await fetch(`/api/v1/employees/${employeeId}/documents`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          document_type: newDocType,
          expiry_date: newDocExpiry,
        }),
      });
      if (res.ok) {
        setNewDocExpiry("");
        fetchData();
        toast.success("Document added/updated.");
      }
    } catch (err: any) {
      setErrorMessage(err.message);
    }
  };

  if (loading || !employee) {
    return (
      <div className="space-y-4 p-6" aria-busy="true">
        <Skeleton width={260} height={28} />
        <Skeleton width={180} height={14} />
        <div className="grid gap-4 md:grid-cols-3">
          <SkeletonText lines={6} className="rounded-fw-xl border border-fw-border bg-fw-surface p-4" />
          <SkeletonText lines={6} className="rounded-fw-xl border border-fw-border bg-fw-surface p-4" />
          <SkeletonText lines={6} className="rounded-fw-xl border border-fw-border bg-fw-surface p-4" />
        </div>
      </div>
    );
  }

  const renderDiff = (diff: Record<string, any>, labels: Record<string, string> = {}) => {
    const entries = Object.entries(diff || {});
    if (entries.length === 0) return <span className="text-slate-400 text-xs">—</span>;

    return (
      <div className="space-y-1 text-xs">
        {entries.map(([key, val]) => {
          const friendlyLabel = labels[key];
          const displayKey = key
            .replace(/_/g, " ")
            .replace(/\bid\b/i, "ID")
            .replace(/\b\w/g, (c) => c.toUpperCase());

          return (
            <div key={key} className="flex flex-col sm:flex-row sm:items-baseline gap-1 text-[11px] leading-tight">
              <span className="font-semibold text-slate-600 shrink-0">{displayKey}:</span>
              {friendlyLabel ? (
                <span
                  className="font-medium text-indigo-800 bg-indigo-50/90 px-1.5 py-0.5 rounded border border-indigo-200/80 break-words"
                  title={String(val)}
                >
                  {friendlyLabel}
                </span>
              ) : (
                <span className="font-mono text-slate-800 break-words">
                  {typeof val === "object" ? JSON.stringify(val) : String(val)}
                </span>
              )}
            </div>
          );
        })}
      </div>
    );
  };

  return (
    <div className="space-y-6">
      {/* Back button and header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link
            to="/employees"
            className="p-2 border border-slate-200 rounded-lg hover:bg-white text-slate-600 transition"
          >
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-2xl font-bold tracking-tight text-slate-900">{employee.name}</h2>
              <span className="font-mono text-xs px-2 py-0.5 rounded bg-slate-100 font-semibold text-slate-700">
                {employee.tally_id}
              </span>
              {employee.read_only && (
                <span
                  className="text-xs px-2 py-0.5 rounded bg-amber-50 border border-amber-200 font-semibold text-amber-800"
                  title="Works on one of your worksites but is not in your crew: view only (DEC-57)"
                >
                  Read-only: worksite view
                </span>
              )}
              {user?.role === "ADMIN" && (
                <button
                  type="button"
                  onClick={() => {
                    setNewTallyId("");
                    setTallyReason("");
                    setTallyCheck(null);
                    setConfirmReuse(false);
                    setTallyModalError(null);
                    setTallyModalOpen(true);
                  }}
                  className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] font-semibold rounded border border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 transition cursor-pointer"
                  title="Update temporary or permanent Tally ID"
                >
                  <Pencil className="h-3 w-3" /> Change Tally ID
                </button>
              )}
              <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-indigo-50 text-indigo-700">
                {employee.role}
              </span>
              {employee.is_active === false && (
                <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-rose-100 text-rose-800 border border-rose-300">
                  DEACTIVATED
                </span>
              )}
              <span
                className={`px-2 py-0.5 rounded-full text-xs font-semibold ${
                  employee.consent_status === "WITHDRAWN"
                    ? "bg-rose-100 text-rose-800 border border-rose-200"
                    : "bg-emerald-50 text-emerald-700 border border-emerald-200"
                }`}
              >
                Consent: {employee.consent_status || "ACCEPTED"}
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-1 flex flex-wrap items-center gap-2">
              <span className="font-medium text-slate-700">{employee.staff_grade_description || "Field Worker"}</span>
              {employee.grade_code && (
                <span className="font-mono text-indigo-700 bg-indigo-50 border border-indigo-200 px-1.5 py-0.5 rounded text-[11px] font-semibold">
                  Grade {employee.grade_code}
                </span>
              )}
              {employee.is_driver && (
                <span className="bg-emerald-50 text-emerald-700 border border-emerald-200 px-1.5 py-0.5 rounded text-[11px] font-semibold flex items-center gap-1">
                  <Truck className="h-3 w-3" /> Driver
                </span>
              )}
              <span>• {employee.country} Operations</span>
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(user?.role === "ADMIN" || user?.role === "ENGINEER") && !employee.read_only && (
            <>
              {user?.role === "ADMIN" && (
              <button
                type="button"
                onClick={() => {
                  setDetailDesig(employee.staff_grade_description || "");
                  setDetailGrade(employee.grade_code || "");
                  setDetailDriver(!!employee.is_driver);
                  setDetailReason("");
                  setDetailEffective("");
                  setPendingChanges([]);
                  setEditDetailsModalOpen(true);
                  void loadPendingChanges();
                }}
                className="flex items-center gap-1.5 px-3 py-1.5 border border-indigo-200 bg-indigo-50 text-indigo-700 rounded-lg text-xs font-semibold hover:bg-indigo-100 transition shadow-xs cursor-pointer"
                title="Edit designation, grade code, and driver status"
              >
                <Pencil className="h-3.5 w-3.5 text-indigo-600" />
                Edit Role / Grade / Driver
              </button>
              )}

              <button
                type="button"
                onClick={openAttributeHistory}
                className="flex items-center gap-1.5 px-3 py-1.5 border border-slate-200 bg-white text-slate-700 rounded-lg text-xs font-semibold hover:bg-slate-50 transition shadow-xs cursor-pointer"
                title="View history of designation, grade, and driver changes"
              >
                <History className="h-3.5 w-3.5 text-slate-500" />
                Attribute History
              </button>
            </>
          )}

          <button
            onClick={handleExportDsar}
            disabled={exportingDsar}
            className="flex items-center gap-1.5 px-3 py-1.5 border border-slate-200 bg-white text-slate-700 rounded-lg text-xs font-medium hover:bg-slate-50 transition shadow-xs disabled:opacity-50"
            title="Export full Data Subject Access Request (DSAR) Excel package"
          >
            <Download className="h-3.5 w-3.5 text-slate-500" />
            {exportingDsar ? "Exporting DSAR..." : "Export DSAR (.xlsx)"}
          </button>

          {user?.role === "ADMIN" && employee.consent_status !== "WITHDRAWN" && (
            <button
              onClick={handleWithdrawConsent}
              disabled={withdrawingConsent}
              className="flex items-center gap-1.5 px-3 py-1.5 border border-rose-200 bg-rose-50 text-rose-700 rounded-lg text-xs font-medium hover:bg-rose-100 transition shadow-xs disabled:opacity-50"
              title="Record consent withdrawal for tracking events"
            >
              <ShieldAlert className="h-3.5 w-3.5 text-rose-600" />
              {withdrawingConsent ? "Withdrawing..." : "Withdraw Consent"}
            </button>
          )}

          {user?.role === "ADMIN" && employee.is_active !== false && employee.role !== "ADMIN" && (
            <button
              type="button"
              onClick={() => {
                setDeactivateLastWorkingDay(dates.todayIso());
                setDeactivateReason("");
                setDeactivateConfirmText("");
                setDeactivatePassword("");
                setDeactivateError(null);
                setDeactivateModalOpen(true);
              }}
              className="flex items-center gap-1.5 px-3 py-1.5 border border-rose-300 bg-rose-600 text-white rounded-lg text-xs font-semibold hover:bg-rose-700 transition shadow-xs cursor-pointer"
              title="Deactivate employee, disable login, and cancel future shifts"
            >
              <PowerOff className="h-3.5 w-3.5" />
              Deactivate
            </button>
          )}

          {user?.role === "ADMIN" && employee.is_active === false && (
            <button
              type="button"
              onClick={() => {
                setReactivateReason("");
                setReactivateConfirmText("");
                setReactivatePassword("");
                setReactivateError(null);
                setReactivateModalOpen(true);
              }}
              className="flex items-center gap-1.5 px-3 py-1.5 border border-emerald-300 bg-emerald-600 text-white rounded-lg text-xs font-semibold hover:bg-emerald-700 transition shadow-xs cursor-pointer"
              title="Reactivate employee cleanly without restoring cancelled shifts"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reactivate
            </button>
          )}
        </div>
      </div>

      {user?.role === "ADMIN" && employee.is_active === false && (
        <div className="p-3 rounded-lg border border-rose-200 bg-rose-50 text-xs flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[14rem] text-rose-900">
            <span className="font-semibold">Last working day:</span>{" "}
            {employee.employment_end_date ? (
              <span className="font-mono">{employee.employment_end_date}</span>
            ) : (
              <span className="font-bold">not set</span>
            )}
            <span className="block text-rose-800 mt-0.5">
              Payroll pays the leaving month up to and including this day, prorated by calendar days (DEC-90).
              {!employee.employment_end_date &&
                " Until it is set, this worker is left out of payroll drafts and listed in their issues."}
            </span>
          </div>
          <DatePicker
            label={employee.employment_end_date ? "Change last working day" : "Set last working day"}
            value={lastWorkingDayEdit}
            onChange={(iso) => setLastWorkingDayEdit(iso)}
            min={employee.join_date || null}
          />
          <Button
            variant="primary"
            size="sm"
            loading={savingLastWorkingDay}
            disabled={!lastWorkingDayEdit}
            onClick={handleSaveLastWorkingDay}
          >
            Save
          </Button>
        </div>
      )}

      {errorMessage && (
        <div className="p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4" />
          {errorMessage}
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-slate-200 flex gap-6">
        <button
          onClick={() => setActiveTab("profile")}
          className={`pb-3 text-sm font-medium flex items-center gap-2 border-b-2 transition ${
            activeTab === "profile"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-700"
          }`}
        >
          <UserIcon className="h-4 w-4" /> Profile
        </button>

        <button
          onClick={() => setActiveTab("salary")}
          className={`pb-3 text-sm font-medium flex items-center gap-2 border-b-2 transition ${
            activeTab === "salary"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-700"
          }`}
        >
          <DollarSign className="h-4 w-4" /> Salary Structure
        </button>

        <button
          onClick={() => setActiveTab("hierarchy")}
          className={`pb-3 text-sm font-medium flex items-center gap-2 border-b-2 transition ${
            activeTab === "hierarchy"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-700"
          }`}
        >
          <GitFork className="h-4 w-4" /> Hierarchy
        </button>

        <button
          onClick={() => setActiveTab("documents")}
          className={`pb-3 text-sm font-medium flex items-center gap-2 border-b-2 transition ${
            activeTab === "documents"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-700"
          }`}
        >
          <FileText className="h-4 w-4" /> Documents ({documents.length})
        </button>

        {user?.role === "ADMIN" && (
          <>
            <button
              onClick={() => setActiveTab("device")}
              className={`pb-3 text-sm font-medium flex items-center gap-2 border-b-2 transition ${
                activeTab === "device"
                  ? "border-indigo-600 text-indigo-600"
                  : "border-transparent text-slate-500 hover:text-slate-700"
              }`}
            >
              <Smartphone className="h-4 w-4" /> Devices & Security
            </button>

            <button
              onClick={() => setActiveTab("history")}
              className={`pb-3 text-sm font-medium flex items-center gap-2 border-b-2 transition ${
                activeTab === "history"
                  ? "border-indigo-600 text-indigo-600"
                  : "border-transparent text-slate-500 hover:text-slate-700"
              }`}
            >
              <History className="h-4 w-4" /> Audit History
            </button>
          </>
        )}
      </div>

      {/* Tab Panels */}
      {activeTab === "profile" && (
        <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-sm max-w-2xl">
          <form onSubmit={handleSaveProfile} className="space-y-4">
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Tally ID</label>
                <input
                  type="text"
                  disabled
                  value={employee.tally_id}
                  className="w-full bg-slate-50 border border-slate-200 rounded-lg p-2 text-sm text-slate-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Full Name</label>
                <input
                  type="text"
                  disabled
                  value={employee.name}
                  className="w-full bg-slate-50 border border-slate-200 rounded-lg p-2 text-sm text-slate-500"
                />
              </div>

              {/* Country (DEC-86): changed only by a dated move, Admin only. */}
              <div className="col-span-2">
                <label className="block text-xs font-medium text-slate-700 mb-1">Country</label>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    disabled
                    value={countryLabel(employee.country)}
                    className="min-w-0 flex-1 bg-slate-50 border border-slate-200 rounded-lg p-2 text-sm text-slate-500"
                  />
                  {user?.role === "ADMIN" && !employee.read_only && (
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => setCountryMoveOpen(true)}
                      disabled={pendingChanges.some((p) => p.attribute_name === "COUNTRY")}
                    >
                      Move to another country…
                    </Button>
                  )}
                  {user?.role === "ADMIN" && !employee.read_only && (
                    <Tooltip content={correctionUnavailableReason(correctionCheck) ?? "For a country entered by mistake."}>
                      <Button type="button" size="sm" variant="ghost" onClick={() => setCountryCorrectionOpen(true)} disabled={!correctionCheck?.allowed}>
                        Correct the country…
                      </Button>
                    </Tooltip>
                  )}
                </div>
                {pendingChanges
                  .filter((p) => p.attribute_name === "COUNTRY")
                  .map((p) => (
                    <p key={p.id} className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-amber-700">
                      Moves to {countryLabel(p.new_value)} on {p.effective_from}, with the salary entered for that date.
                      <Button type="button" variant="ghost" size="sm" onClick={() => void handleCancelPendingChange(p)}>
                        Cancel the move
                      </Button>
                    </p>
                  ))}
                <p className="mt-1 text-[11px] text-slate-500">
                  Decides the time zone, public holidays, time rules, currency and payroll run. A move starts on the 1st of a month; days
                  before it keep the old country. A country entered by mistake can be corrected only before any attendance or payroll.
                </p>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Weekly Off Day</label>
                <select
                  value={editWeeklyOff}
                  onChange={(e) => setEditWeeklyOff(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg p-2 text-sm"
                >
                  <option value="SUNDAY">Sunday</option>
                  <option value="MONDAY">Monday</option>
                  <option value="TUESDAY">Tuesday</option>
                  <option value="WEDNESDAY">Wednesday</option>
                  <option value="THURSDAY">Thursday</option>
                  <option value="FRIDAY">Friday</option>
                  <option value="SATURDAY">Saturday</option>
                </select>
              </div>

              {user?.role === "ADMIN" && (
                <div data-testid="profile-join-date">
                  <DatePicker
                    label="Join date"
                    required
                    value={editJoinDate}
                    onChange={(iso) => setEditJoinDate(iso)}
                    error={!employee.join_date && !editJoinDate ? "Not set: payroll drafts list this worker until it is." : undefined}
                  />
                </div>
              )}

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Break Override (Minutes)</label>
                <input
                  type="number"
                  value={editBreakOverride}
                  onChange={(e) => setEditBreakOverride(e.target.value ? Number(e.target.value) : "")}
                  placeholder="e.g. 60"
                  className="w-full border border-slate-300 rounded-lg p-2 text-sm"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Living Camp / Accommodation</label>
                <select
                  value={editAccommodationId}
                  onChange={(e) => setEditAccommodationId(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg p-2 text-sm text-slate-800"
                >
                  <option value="">-- No Camp Assigned --</option>
                  {accommodations.map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.name} ({acc.accommodation_code})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Phone Number</label>
                <input
                  type="text"
                  value={editPhone}
                  onChange={(e) => setEditPhone(e.target.value)}
                  placeholder="e.g. +971501234567"
                  disabled={!["ADMIN", "ENGINEER"].includes(user?.role || "")}
                  className="w-full border border-slate-300 rounded-lg p-2 text-sm disabled:bg-slate-50 disabled:text-slate-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Email Address</label>
                <input
                  type="email"
                  value={editEmail}
                  onChange={(e) => setEditEmail(e.target.value)}
                  placeholder="e.g. worker@example.com"
                  disabled={!["ADMIN", "ENGINEER"].includes(user?.role || "")}
                  className="w-full border border-slate-300 rounded-lg p-2 text-sm disabled:bg-slate-50 disabled:text-slate-500"
                />
              </div>
            </div>

            <div className="pt-4 border-t border-slate-100 flex items-center justify-between">
              <span className="text-xs text-slate-400">Record Version: {employee.version}</span>
              <button
                type="submit"
                className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-sm font-semibold hover:bg-indigo-700 transition"
              >
                Save Changes
              </button>
            </div>
          </form>
        </div>
      )}

      {activeTab === "profile" && (
        <div className="max-w-2xl">
          <TimeRulesSection
            employeeId={employee.id}
            targetLabel={`${employee.tally_id} · ${employee.name}`}
            country={employee.country}
          />
        </div>
      )}

      {activeTab === "salary" && (
        <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-sm max-w-3xl space-y-6">
          <div className="flex items-center justify-between border-b pb-4">
            <div>
              <h3 className="text-base font-bold text-slate-900">Worker Salary Structure</h3>
              <p className="text-xs text-slate-500">
                Effective-dated salary portions and historical revisions.
              </p>
            </div>
            {salaryHistory?.current_salary?.change_source === "CREW_BREAK" ? (
              <div className="flex items-center gap-2">
                <span className="text-xs text-slate-400">Last change:</span>
                <span className="inline-flex items-center gap-1 text-xs font-bold px-2.5 py-1 rounded-full bg-blue-100 text-blue-800">
                  Break change
                </span>
              </div>
            ) : salaryHistory?.last_change_difference !== null && salaryHistory?.last_change_difference !== undefined && (
              <div className="flex items-center gap-2">
                <span className="text-xs text-slate-400">Last change:</span>
                <span
                  className={`inline-flex items-center gap-1 text-xs font-bold px-2.5 py-1 rounded-full ${
                    salaryHistory.last_change_difference > 0
                      ? "bg-emerald-100 text-emerald-800"
                      : salaryHistory.last_change_difference < 0
                      ? "bg-red-100 text-red-800"
                      : "bg-slate-100 text-slate-700"
                  }`}
                >
                  {salaryHistory.last_change_difference > 0 && <TrendingUp className="h-3.5 w-3.5" />}
                  {salaryHistory.last_change_difference < 0 && <TrendingDown className="h-3.5 w-3.5" />}
                  {salaryHistory.last_change_difference > 0
                    ? `+${salaryHistory.last_change_difference}`
                    : salaryHistory.last_change_difference}
                </span>
              </div>
            )}
          </div>

          {/* Current Active Structure Card */}
          {salaryHistory?.current_salary ? (
            <div className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-5 space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-indigo-900 uppercase tracking-wider">
                  Active Structure (as of {salaryHistory.current_salary.effective_from})
                </span>
                <span className="text-xs font-mono text-slate-500">
                  Standard Hours: {salaryHistory.current_salary.standard_hours} hrs/day
                </span>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 pt-1">
                <div className="bg-white p-3 rounded-lg border border-indigo-100">
                  <span className="text-xs text-slate-400 block mb-1">Basic Salary</span>
                  <span className="text-base font-bold text-slate-900">
                    {formatMoney(salaryHistory.current_salary.basic_salary, currencyForCountry(employee?.country))}
                  </span>
                </div>
                <div className="bg-white p-3 rounded-lg border border-indigo-100">
                  <span className="text-xs text-slate-400 block mb-1">Special Allowance</span>
                  <span className="text-base font-bold text-slate-900">
                    {formatMoney(salaryHistory.current_salary.special_allowance, currencyForCountry(employee?.country))}
                  </span>
                </div>
                <div className="bg-white p-3 rounded-lg border border-indigo-100">
                  <span className="text-xs text-slate-400 block mb-1">Other Allowances</span>
                  <span className="text-base font-bold text-slate-900">
                    {formatMoney(
                      Number(salaryHistory.current_salary.fixed_ot_amount) +
                        Number(salaryHistory.current_salary.bonus) +
                        Number(salaryHistory.current_salary.telephone_allowance) +
                        Number(salaryHistory.current_salary.housing_transport_allowance),
                      currencyForCountry(employee?.country),
                    )}
                  </span>
                </div>
                <div className="bg-white p-3 rounded-lg border border-indigo-200">
                  <span className="text-xs text-indigo-700 block mb-1 font-semibold">Total Fixed Portion</span>
                  <span className="text-base font-extrabold text-indigo-600">
                    {formatMoney(salaryHistory.current_salary.salary_portion, currencyForCountry(employee?.country))}
                  </span>
                </div>
              </div>
            </div>
          ) : (
            <div className="p-8 text-center text-slate-400 rounded-lg border border-dashed border-slate-200">
              No active salary structure found for this worker. Upload the template or record a salary revision.
            </div>
          )}

          {/* Revisions History */}
          <div className="space-y-3 pt-2">
            <h4 className="text-xs font-bold text-slate-700 uppercase tracking-wider">
              Revision History ({salaryHistory?.history?.length ?? 0})
            </h4>

            {salaryHistory?.history && salaryHistory.history.length > 0 ? (
              <div className="divide-y divide-slate-100 border border-slate-200 rounded-lg overflow-hidden text-xs">
                {salaryHistory.history.map((rev: any) => (
                  <div key={rev.id} className="p-3 flex items-center justify-between hover:bg-slate-50">
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-slate-900">
                          Effective {rev.effective_from}
                        </span>
                        {rev.change_source === "CREW_BREAK" && (
                          <span className="px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 text-[10px] font-bold">
                            Break change
                          </span>
                        )}
                      </div>
                      <div className="text-slate-400 text-[11px]">
                        Basic: {rev.basic_salary} • Standard: {rev.standard_hours} hrs
                        {rev.break_minutes ? ` • Break: ${rev.break_minutes}m` : ""}
                      </div>
                    </div>

                    <div className="flex items-center gap-4">
                      <span className="font-bold text-slate-800 text-sm">
                        {rev.salary_portion}
                      </span>
                      {rev.change_source === "CREW_BREAK" ? (
                        <span className="text-slate-400 text-xs">-</span>
                      ) : rev.difference !== 0 ? (
                        <span
                          className={`px-2 py-0.5 rounded font-semibold ${
                            rev.difference > 0 ? "text-emerald-700 bg-emerald-50" : "text-red-700 bg-red-50"
                          }`}
                        >
                          {rev.difference > 0 ? `+${rev.difference}` : rev.difference}
                        </span>
                      ) : (
                        <span className="text-slate-400">-</span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        </div>
      )}

      {activeTab === "hierarchy" && (() => {
        const canEditHierarchy =
          user?.role === "ADMIN" && employee?.role !== "ADMIN" && employee?.tally_id !== "ADMIN001";
        const isWorker = employee?.role === "WORKER";
        const isSupervisor = employee?.role === "SUPERVISOR";
        const isLeadership = employee?.role === "SUPERINTENDENT" || employee?.role === "ENGINEER";

        const existingDirectSup = reportingLines.find(
          (l) => l.is_direct && l.relationship === "SUPERVISOR"
        );
        const existingDirectIdsForType = new Set(
          reportingLines
            .filter((l) => l.is_direct && l.relationship === newRelType)
            .map((l) => l.manager_id)
        );

        // Strict role matching candidates per fixed crew structure (DEC-10)
        const matchingRoleCandidates = allManagers.filter(
          (m) => m.role === newRelType && !existingDirectIdsForType.has(m.id)
        );

        return (
          <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-sm max-w-2xl space-y-6">
            <div>
              <div className="flex items-center justify-between mb-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">Management Reporting Chain</h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    {isWorker && "Workers have exactly 1 direct Supervisor. Leadership (Superintendents & Engineers) is inherited transitively."}
                    {isSupervisor && "Supervisors lead crews and attach to Superintendents and Engineers."}
                    {isLeadership && "Superintendents and Engineers manage Supervisors directly."}
                  </p>
                </div>
                {user?.role === "ADMIN" && (
                  <button
                    type="button"
                    onClick={() => {
                      setViolationsModalOpen(true);
                      fetchHierarchyViolations();
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-amber-50 border border-amber-200 text-amber-900 rounded-lg text-xs font-semibold hover:bg-amber-100 transition shadow-xs"
                  >
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                    Hierarchy Audit & Violations
                  </button>
                )}
              </div>

              {employee?.role === "ADMIN" || employee?.tally_id === "ADMIN001" ? (
                <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-600">
                  Admin accounts are system superusers and do not belong to the employee reporting hierarchy.
                </div>
              ) : reportingLines.length === 0 ? (
                <EmptyState compact title="No managers assigned." />
              ) : (
                <div className="space-y-2.5">
                  {reportingLines.map((line) => {
                    const relBadgeClass =
                      line.relationship === "SUPERVISOR"
                        ? "bg-indigo-100 text-indigo-700 border-indigo-200"
                        : line.relationship === "SUPERINTENDENT"
                        ? "bg-purple-100 text-purple-700 border-purple-200"
                        : "bg-sky-100 text-sky-700 border-sky-200";

                    // In fixed crew structure: direct supt/eng on a worker is non-conforming or inherited
                    const isInherited = !line.is_direct || (isWorker && line.relationship !== "SUPERVISOR");

                    return (
                      <div
                        key={`${line.id}-${line.manager_id}`}
                        className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/70 text-sm hover:bg-slate-50 transition"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 flex-wrap">
                            <Link
                              to="/employees/$employeeId"
                              params={{ employeeId: line.manager_id }}
                              className="font-semibold text-slate-900 hover:text-indigo-600 hover:underline"
                            >
                              {line.manager_name || `Manager ID: ${line.manager_id}`}
                            </Link>
                            {line.manager_tally_id && (
                              <span className="text-xs text-slate-500 font-mono bg-slate-200/60 px-1.5 py-0.5 rounded">
                                Tally: {line.manager_tally_id}
                              </span>
                            )}
                            <span className={`px-2 py-0.5 rounded text-xs font-mono font-medium border ${relBadgeClass}`}>
                              {line.relationship}
                            </span>
                          </div>
                          <div className="flex items-center gap-2">
                            {isInherited ? (
                              <span className="px-2 py-0.5 rounded-full text-2xs font-semibold bg-slate-200 text-slate-700 border border-slate-300">
                                {line.via_name ? `Inherited via ${line.via_name}` : "Inherited Leadership"}
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded-full text-2xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200">
                                Direct {line.relationship}
                              </span>
                            )}
                            {canEditHierarchy && line.is_direct && (!isWorker || line.relationship === "SUPERVISOR") && (
                              <button
                                type="button"
                                disabled={savingHierarchy}
                                onClick={() =>
                                  handleRemoveReportingLine(
                                    line.id,
                                    line.manager_name || line.manager_id
                                  )
                                }
                                title="Remove / Deactivate direct reporting line"
                                className="p-1.5 text-slate-400 hover:text-red-600 hover:bg-red-50 rounded-md transition disabled:opacity-40"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            )}
                          </div>
                        </div>
                        {!line.is_direct && line.via_name && (
                          <div className="mt-1.5 text-xs text-slate-500 flex items-center gap-1.5">
                            <span className="text-slate-400">↳ Reports via:</span>
                            <span className="font-medium text-slate-700">{line.via_name}</span>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Admin-Only Edit Hierarchy Form */}
            {canEditHierarchy && !isLeadership && (
              <form
                onSubmit={handleAddReportingLine}
                className="pt-5 border-t border-slate-200 space-y-3"
              >
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-700">
                  {isWorker ? "Assign Supervisor (Admin Only)" : "Assign Leadership Manager (Admin Only)"}
                </h4>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-700 mb-1">
                      Relationship
                    </label>
                    <select
                      value={newRelType}
                      onChange={(e) => {
                        setNewRelType(e.target.value as "SUPERVISOR" | "SUPERINTENDENT" | "ENGINEER");
                        setNewManagerId("");
                      }}
                      className="w-full border border-slate-300 rounded-lg p-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    >
                      {isWorker ? (
                        <option value="SUPERVISOR">Supervisor (Max 1)</option>
                      ) : (
                        <>
                          <option value="SUPERINTENDENT">Superintendent (Multiple allowed)</option>
                          <option value="ENGINEER">Engineer (Multiple allowed)</option>
                        </>
                      )}
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-700 mb-1">
                      Select Manager
                    </label>
                    <select
                      required
                      value={newManagerId}
                      onChange={(e) => setNewManagerId(e.target.value)}
                      className="w-full border border-slate-300 rounded-lg p-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">-- Choose {newRelType.toLowerCase()} --</option>
                      {matchingRoleCandidates.length > 0 ? (
                        matchingRoleCandidates.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.name} ({m.tally_id})
                          </option>
                        ))
                      ) : (
                        <option disabled value="">No available {newRelType.toLowerCase()}s</option>
                      )}
                    </select>
                  </div>
                </div>

                {newRelType === "SUPERVISOR" && existingDirectSup && (
                  <p className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                    This employee already reports to Supervisor{" "}
                    <strong>{existingDirectSup.manager_name}</strong>. Saving will replace the current direct supervisor.
                  </p>
                )}

                <div className="flex justify-end">
                  <button
                    type="submit"
                    disabled={!newManagerId || savingHierarchy}
                    className="inline-flex items-center gap-1.5 px-4 py-2 bg-indigo-600 text-white rounded-lg text-xs font-semibold hover:bg-indigo-700 disabled:opacity-40 transition"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    {savingHierarchy
                      ? "Saving..."
                      : newRelType === "SUPERVISOR" && existingDirectSup
                      ? "Replace Supervisor"
                      : `Add ${newRelType.charAt(0) + newRelType.slice(1).toLowerCase()}`}
                  </button>
                </div>
              </form>
            )}

            {isLeadership && (
              <div className="pt-3 border-t border-slate-200 text-xs text-slate-500 bg-slate-50 p-3 rounded-lg">
                Superintendents and Engineers attach directly to Supervisors. Field workers inherit their leadership chain transitively.
              </div>
            )}
          </div>
        );
      })()}

      {activeTab === "documents" && (
        <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-sm max-w-3xl space-y-6">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">Official Document Validity</h3>
          </div>

          <table className="w-full text-left text-sm text-slate-600">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs font-semibold uppercase text-slate-500">
              <tr>
                <th className="p-3">Document Type</th>
                <th className="p-3">Expiry Date</th>
                <th className="p-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {documents.map((doc) => {
                const daysLeft = Math.ceil(
                  (new Date(doc.expiry_date).getTime() - new Date().getTime()) / (1000 * 86400)
                );
                const isExpiring = daysLeft <= 30 && daysLeft > 0;
                const isExpired = daysLeft <= 0;

                return (
                  <tr key={doc.id}>
                    <td className="p-3 font-semibold text-slate-800">{doc.document_type}</td>
                    <td className="p-3 font-mono text-xs">{doc.expiry_date}</td>
                    <td className="p-3">
                      <span
                        className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${
                          isExpired
                            ? "bg-red-50 text-red-700"
                            : isExpiring
                            ? "bg-amber-50 text-amber-700"
                            : "bg-emerald-50 text-emerald-700"
                        }`}
                      >
                        {isExpired
                          ? "Expired"
                          : isExpiring
                          ? `Expiring soon (${daysLeft}d)`
                          : `Valid (${daysLeft}d left)`}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          {user?.role === "ADMIN" && (
            <form onSubmit={handleAddDocument} className="pt-4 border-t border-slate-100 flex gap-4 items-end">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Document Type</label>
                <select
                  value={newDocType}
                  onChange={(e) => setNewDocType(e.target.value)}
                  className="border border-slate-300 rounded-lg p-2 text-sm"
                >
                  <option value="VISA">Visa</option>
                  <option value="PASSPORT">Passport</option>
                  <option value="EMIRATES_ID">Emirates ID</option>
                  <option value="LABOUR_CARD">Labour Card</option>
                  <option value="DRIVING_LICENCE">Driving Licence</option>
                </select>
              </div>

              <div>
                <DatePicker
                  label="Expiry Date"
                  required
                  value={newDocExpiry}
                  onChange={(iso) => setNewDocExpiry(iso)}
                  size="lg"
                />
              </div>

              <button
                type="submit"
                className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-sm font-semibold hover:bg-indigo-700 flex items-center gap-2"
              >
                <Plus className="h-4 w-4" /> Save Document
              </button>
            </form>
          )}
        </div>
      )}

      {activeTab === "device" && user?.role === "ADMIN" && (
        <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-sm max-w-2xl space-y-6">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">Security & Credentials</h3>
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={handleResetPassword}
                className="px-3.5 py-2 bg-amber-600 text-white rounded-lg text-sm font-medium hover:bg-amber-700 flex items-center gap-2 transition"
              >
                <KeyRound className="h-4 w-4" /> Reset password
              </button>
            </div>
          </div>

          <div className="pt-4 border-t border-slate-100">
            <h4 className="text-xs font-semibold text-slate-700 uppercase tracking-wider mb-3">
              Bound Registered Devices (1 device limit)
            </h4>

            {devices.length === 0 ? (
              <EmptyState compact title="No active device bound to this worker." />
            ) : (
              <div className="space-y-3">
                {devices.map((dev) => (
                  <div
                    key={dev.id}
                    className="p-4 border border-slate-200 rounded-lg flex items-center justify-between"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-slate-800 text-sm">
                          {dev.device_model || dev.platform}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                            dev.is_active ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {dev.is_active ? "ACTIVE BINDING" : "REVOKED"}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 mt-1">
                        OS: {dev.os_version || "—"} • App Version: {dev.app_version || "—"}
                      </p>
                    </div>

                    {dev.is_active && (
                      <button
                        onClick={() => handleRevokeDevice(dev.id)}
                        className="px-3 py-1.5 text-xs text-red-600 hover:bg-red-50 border border-red-200 rounded-lg flex items-center gap-1.5 transition"
                      >
                        <Trash2 className="h-3.5 w-3.5" /> Revoke Binding
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === "history" && user?.role === "ADMIN" && (
        <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-sm max-w-3xl space-y-4">
          <h3 className="text-sm font-semibold text-slate-900">Audit Trail for Employee</h3>
          {auditLogs.length === 0 ? (
            <EmptyState compact title="No audit records found." />
          ) : (
            <div className="space-y-3">
              {auditLogs.map((log) => (
                <div key={log.id} className="p-3 border border-slate-200 rounded-lg bg-slate-50/50 text-xs space-y-2">
                  <div className="flex items-center justify-between text-slate-500 pb-1 border-b border-slate-100">
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-slate-800 bg-white px-2 py-0.5 rounded border border-slate-200">{log.action}</span>
                      {log.actor_name && (
                        <span className="text-slate-600">by <strong className="text-slate-800">{log.actor_name}</strong></span>
                      )}
                    </div>
                    <span>{new Date(log.created_at).toLocaleString()}</span>
                  </div>
                  {log.entity_label && (
                    <div className="text-[11px] text-indigo-700 font-medium">
                      Target: {log.entity_label}
                    </div>
                  )}
                  <div className="p-2 bg-white rounded border border-slate-200">
                    {renderDiff(log.diff, log.diff_labels || {})}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Change Tally ID Modal (Admin Only) */}
      {tallyModalOpen && (
        <Modal
          open
          onClose={() => setTallyModalOpen(false)}
          size="md"
          title={<span className="inline-flex items-center gap-2"><Pencil className="h-4 w-4 text-indigo-600" /> Change Tally ID</span>}
          description={<>Current Tally ID: <span className="font-mono font-bold text-slate-800">{employee.tally_id}</span></>}
        >
          <form onSubmit={handleChangeTallyId} className="p-6 space-y-4">
            <div className="p-3 rounded-lg bg-indigo-50/70 border border-indigo-200 text-xs text-indigo-900 space-y-1">
              <div className="font-semibold">How Tally ID changes work:</div>
              <ul className="list-disc pl-4 space-y-0.5 text-[11px]">
                <li>All historical shifts, attendance, payroll, and GPS records remain linked automatically via internal UUID.</li>
                <li>The linked login username updates to the new Tally ID immediately; the employee will use it on their next login.</li>
                <li>The previous Tally ID is preserved in the Audit Trail only.</li>
              </ul>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                New Tally ID <span className="text-rose-500">*</span>
              </label>
              <input
                type="text"
                required
                value={newTallyId}
                onChange={(e) => {
                  setNewTallyId(e.target.value);
                  setConfirmReuse(false);
                }}
                placeholder="e.g. PERM-1042"
                className="w-full px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              {checkingTally && (
                <p className="text-[11px] text-slate-400 mt-1 flex items-center gap-1">
                  <Loader2 className="h-3 w-3 animate-spin" /> Checking Tally ID history...
                </p>
              )}
            </div>

            {tallyCheck && !tallyCheck.available && (
              <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-start gap-2">
                <AlertCircle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
                <div>
                  <strong>Already in use</strong> by {tallyCheck.in_use_by_name || "another employee"}. Choose a different Tally ID.
                </div>
              </div>
            )}

            {tallyCheck && tallyCheck.available && tallyCheck.previously_used && (
              <div className="p-3 rounded-lg bg-amber-50 border border-amber-300 text-xs text-amber-900 space-y-2">
                <div className="flex items-start gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                  <div>
                    <strong>Previously Used Tally ID Guardrail:</strong> This Tally ID was previously assigned to:
                    <ul className="list-disc pl-4 mt-1 space-y-0.5 text-[11px]">
                      {(tallyCheck.previous_uses || []).map((h: any, idx: number) => (
                        <li key={idx}>
                          <strong>{h.employee_name || h.employee_id}</strong> (changed to{" "}
                          <span className="font-mono">{h.new_tally_id || "another ID"}</span>
                          {h.changed_at ? ` on ${new Date(h.changed_at).toLocaleDateString()}` : ""})
                        </li>
                      ))}
                    </ul>
                    <p className="text-[11px] mt-1">
                      System data stays separated by UUID, but reusing a retired Tally ID may confuse external Tally/Excel exports.
                    </p>
                  </div>
                </div>
                <label className="flex items-center gap-2 pt-1 font-semibold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={confirmReuse}
                    onChange={(e) => setConfirmReuse(e.target.checked)}
                    className="rounded border-amber-400 text-amber-600 focus:ring-amber-500"
                  />
                  <span>I understand this Tally ID was previously used and confirm reuse</span>
                </label>
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Reason for Change <span className="text-rose-500">*</span>
              </label>
              <input
                type="text"
                required
                value={tallyReason}
                onChange={(e) => setTallyReason(e.target.value)}
                placeholder="e.g. Probation completed — assigned permanent Tally ID"
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>

            {tallyModalError && (
              <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
                {tallyModalError}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setTallyModalOpen(false)}
                className="px-4 py-2 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-100 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={
                  submittingTally ||
                  !newTallyId.trim() ||
                  !tallyReason.trim() ||
                  (tallyCheck !== null && !tallyCheck.available) ||
                  (Boolean(tallyCheck?.previously_used) && !confirmReuse)
                }
                className="px-4 py-2 rounded-lg text-xs font-bold bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white flex items-center gap-1.5 cursor-pointer"
              >
                {submittingTally && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Update Tally ID
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Deactivate Employee Modal (Admin Only) */}
      {deactivateModalOpen && (
        <Modal
          open
          onClose={() => setDeactivateModalOpen(false)}
          size="md"
          title={<span className="inline-flex items-center gap-2"><PowerOff className="h-5 w-5 text-rose-600" /> Deactivate Employee</span>}
          description={<>{employee.name} ({employee.tally_id}) · {employee.role}</>}
        >
          <form onSubmit={handleDeactivateEmployee} className="space-y-4">
            <div>
              <DatePicker
                label="Last Working Day (Optional — defaults to Today)"
                value={deactivateLastWorkingDay}
                onChange={(iso) => setDeactivateLastWorkingDay(iso)}
                size="lg"
              />
              <p className="text-[11px] text-slate-500 mt-1">
                The last day this employee works and is paid for: saved as their employment end date. Payroll pays
                their leaving month up to and including it, prorated by calendar days. Schedules after it are cancelled
                and marked as <strong>Needs Cover</strong>. Approved payroll stays untouched.
              </p>
            </div>

            {/* Impact Preview */}
            <div className="p-3.5 rounded-lg bg-amber-50 border border-amber-200 text-xs space-y-2">
              <div className="font-bold text-amber-950 flex items-center justify-between">
                <span>Deactivation Impact Preview</span>
                {loadingImpact && <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-700" />}
              </div>
              {deactivateImpact ? (
                <ul className="space-y-1 text-[11px] text-amber-900">
                  <li>
                    • <strong>Login Access:</strong> Web &amp; mobile account (if linked) will be disabled immediately and all active sessions revoked.
                  </li>
                  <li>
                    • <strong>Base Roster Slots:</strong> {deactivateImpact.base_roster_slots ?? 0} recurring slot(s) removed (future days flagged Needs Cover).
                  </li>
                  <li>
                    • <strong>Scheduled Shifts (from {deactivateImpact.effective_date}):</strong> {deactivateImpact.future_active_shifts ?? 0} shift(s) cancelled &amp; flagged Needs Cover.
                  </li>
                  <li>
                    • <strong>Standing Assignments:</strong> {deactivateImpact.active_standing_assignments ?? 0} active assignment(s) ended.
                  </li>
                  <li>
                    • <strong>Pending Requests:</strong> {deactivateImpact.pending_leave_requests ?? 0} leave(s) and {deactivateImpact.pending_reassignment_requests ?? 0} reassignment(s) cancelled.
                  </li>
                  {(deactivateImpact.active_direct_reports ?? 0) > 0 && (
                    <li className="text-rose-800 font-semibold">
                      • Direct Reports: {deactivateImpact.active_direct_reports} employee(s) report to this manager — remember to reassign their supervisor.
                    </li>
                  )}
                </ul>
              ) : (
                <p className="text-[11px] text-amber-700">Calculating impact...</p>
              )}
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Reason for Deactivation <span className="text-rose-500">*</span>
              </label>
              <input
                type="text"
                required
                value={deactivateReason}
                onChange={(e) => setDeactivateReason(e.target.value)}
                placeholder="e.g. Resigned / Contract ended / Transferred"
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-rose-500"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Type <span className="font-mono font-bold text-rose-700">DEACTIVATE</span> to confirm <span className="text-rose-500">*</span>
                </label>
                <input
                  type="text"
                  required
                  value={deactivateConfirmText}
                  onChange={(e) => setDeactivateConfirmText(e.target.value)}
                  placeholder="DEACTIVATE"
                  className="w-full px-3 py-2 text-xs font-mono border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-rose-500"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Admin Password <span className="text-rose-500">*</span>
                </label>
                <div className="relative">
                  <input
                    type={showDeactivatePassword ? "text" : "password"}
                    required
                    value={deactivatePassword}
                    onChange={(e) => setDeactivatePassword(e.target.value)}
                    placeholder="Enter your password"
                    className="w-full px-3 py-2 pr-9 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-rose-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowDeactivatePassword((p) => !p)}
                    className="absolute right-2.5 top-2 text-slate-400 hover:text-slate-600 cursor-pointer"
                  >
                    {showDeactivatePassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>
            </div>

            {deactivateError && (
              <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
                {deactivateError}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setDeactivateModalOpen(false)}
                className="px-4 py-2 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-100 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={
                  submittingDeactivate ||
                  deactivateConfirmText.trim() !== "DEACTIVATE" ||
                  !deactivateReason.trim() ||
                  !deactivatePassword
                }
                className="px-4 py-2 rounded-lg text-xs font-bold bg-rose-600 hover:bg-rose-700 disabled:opacity-50 text-white flex items-center gap-1.5 cursor-pointer"
              >
                {submittingDeactivate && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Confirm Deactivation
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Reactivate Employee Modal (Option A — Clean, Admin Only) */}
      {reactivateModalOpen && (
        <Modal
          open
          onClose={() => setReactivateModalOpen(false)}
          size="md"
          title={<span className="inline-flex items-center gap-2"><RotateCcw className="h-5 w-5 text-emerald-600" /> Reactivate Employee (Clean)</span>}
          description={<>{employee.name} ({employee.tally_id})</>}
        >
          <form onSubmit={handleReactivateEmployee} className="p-6 space-y-4">
            <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 space-y-1">
              <div className="font-bold">Clean Reactivation (Option A):</div>
              <p className="text-[11px]">
                This restores the employee&apos;s active status, visibility across pages, and login access. <strong>No previously cancelled schedules or base roster slots are restored</strong>, preventing any double-booking with cover workers. Assign new shifts manually in the Base or Operational Planner.
              </p>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Reason for Reactivation <span className="text-rose-500">*</span>
              </label>
              <input
                type="text"
                required
                value={reactivateReason}
                onChange={(e) => setReactivateReason(e.target.value)}
                placeholder="e.g. Rehired / Returned from extended absence"
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Type <span className="font-mono font-bold text-emerald-700">REACTIVATE</span> <span className="text-rose-500">*</span>
                </label>
                <input
                  type="text"
                  required
                  value={reactivateConfirmText}
                  onChange={(e) => setReactivateConfirmText(e.target.value)}
                  placeholder="REACTIVATE"
                  className="w-full px-3 py-2 text-xs font-mono border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Admin Password <span className="text-rose-500">*</span>
                </label>
                <div className="relative">
                  <input
                    type={showReactivatePassword ? "text" : "password"}
                    required
                    value={reactivatePassword}
                    onChange={(e) => setReactivatePassword(e.target.value)}
                    placeholder="Enter your password"
                    className="w-full px-3 py-2 pr-9 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowReactivatePassword((p) => !p)}
                    className="absolute right-2.5 top-2 text-slate-400 hover:text-slate-600 cursor-pointer"
                  >
                    {showReactivatePassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>
            </div>

            {reactivateError && (
              <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
                {reactivateError}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setReactivateModalOpen(false)}
                className="px-4 py-2 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-100 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={
                  submittingReactivate ||
                  reactivateConfirmText.trim() !== "REACTIVATE" ||
                  !reactivateReason.trim() ||
                  !reactivatePassword
                }
                className="px-4 py-2 rounded-lg text-xs font-bold bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white flex items-center gap-1.5 cursor-pointer"
              >
                {submittingReactivate && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Confirm Reactivation
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Batch 4: Hierarchy Violations Modal (Admin only) */}
      {violationsModalOpen && (
        <Modal
          open
          onClose={() => setViolationsModalOpen(false)}
          size="xl"
          title={<span className="inline-flex items-center gap-2"><AlertTriangle className="h-5 w-5 text-amber-600" /> Hierarchy Violations Audit (DEC-10)</span>}
          description="Active reporting lines that violate the fixed crew hierarchy (worker direct supt/eng links or non-supervisor managers)."
          footer={
            <div className="flex w-full flex-wrap items-center justify-end gap-2">
              <Button variant="secondary" icon={<Download className="h-3.5 w-3.5" />} onClick={handleExportViolationsExcel}>
                Export Excel (.xlsx)
              </Button>
              <button
                  type="button"
                  onClick={() => setViolationsModalOpen(false)}
                  className="px-4 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-lg text-xs font-semibold transition"
                >
                  Close
                </button>
            </div>
          }
        >
          <div>
            {loadingViolations ? (
              <div className="flex items-center justify-center py-12 text-slate-500 text-xs gap-2">
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
                Scanning active reporting lines...
              </div>
            ) : hierarchyViolations.length === 0 ? (
              <EmptyState icon={<CheckCircle className="h-6 w-6" />} title="No Hierarchy Violations Found" description="All active reporting lines cleanly adhere to the fixed crew hierarchy structure." />
            ) : (
              <div className="border border-slate-200 rounded-xl overflow-hidden">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-700 font-semibold border-b border-slate-200">
                    <tr>
                      <th className="p-3">Employee (Subordinate)</th>
                      <th className="p-3">Direct Manager</th>
                      <th className="p-3">Relationship</th>
                      <th className="p-3">Violation Details</th>
                      <th className="p-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {hierarchyViolations.map((v) => (
                      <tr key={v.reporting_line_id} className="hover:bg-slate-50/80 transition">
                        <td className="p-3">
                          <div className="font-semibold text-slate-900">{v.employee_name}</div>
                          <div className="text-2xs text-slate-500 font-mono">Tally: {v.employee_tally_id} ({v.employee_role})</div>
                        </td>
                        <td className="p-3">
                          <div className="font-semibold text-slate-900">{v.manager_name}</div>
                          <div className="text-2xs text-slate-500 font-mono">Tally: {v.manager_tally_id} ({v.manager_role})</div>
                        </td>
                        <td className="p-3">
                          <span className="px-2 py-0.5 rounded text-2xs font-mono font-medium border bg-amber-50 text-amber-700 border-amber-200">
                            {v.relationship}
                          </span>
                        </td>
                        <td className="p-3 text-slate-600 max-w-xs">
                          <div className="font-medium text-amber-900">{v.violation_code}</div>
                          <div className="text-2xs mt-0.5">{v.violation_message}</div>
                          {v.supervisor_name && (
                            <div className="text-2xs text-slate-500 mt-1">
                              Worker's Supervisor: <span className="font-medium text-slate-700">{v.supervisor_name} ({v.supervisor_tally_id})</span>
                              {v.supervisor_already_has_manager && " (Already linked)"}
                            </div>
                          )}
                        </td>
                        <td className="p-3 text-right space-x-1.5 whitespace-nowrap">
                          {v.can_move_to_supervisor && (
                            <button
                              type="button"
                              disabled={actionInProgress === v.reporting_line_id}
                              onClick={() => handleMoveViolationToSupervisor(v.reporting_line_id)}
                              className="px-2.5 py-1 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 border border-indigo-200 rounded-lg text-2xs font-semibold disabled:opacity-40 transition"
                              title="Add link to supervisor and deactivate direct link on worker"
                            >
                              {actionInProgress === v.reporting_line_id ? "Moving..." : "Move to Supervisor"}
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={actionInProgress === v.reporting_line_id}
                            onClick={() => handleDeactivateViolation(v.reporting_line_id)}
                            className="px-2.5 py-1 bg-red-50 hover:bg-red-100 text-red-700 border border-red-200 rounded-lg text-2xs font-semibold disabled:opacity-40 transition"
                            title="Deactivate non-conforming reporting line"
                          >
                            {actionInProgress === v.reporting_line_id ? "Deactivating..." : "Deactivate"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </Modal>
      )}

      {/* Edit Role / Grade / Driver Details Modal */}
      {editDetailsModalOpen && (
        <Modal
          open
          onClose={() => setEditDetailsModalOpen(false)}
          size="md"
          title={<span className="inline-flex items-center gap-2"><Pencil className="h-5 w-5 text-indigo-600" /> Edit Profile Details ({employee.tally_id})</span>}
        >
          <form onSubmit={handleSaveProfileDetails} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Staff Grade Description (Designation)
              </label>
              {employee.role === "SUPERVISOR" || employee.role === "SUPERINTENDENT" ? (
                <input
                  type="text"
                  disabled
                  value={employee.role === "SUPERVISOR" ? "Supervisor" : "Superintendent"}
                  className="w-full border border-slate-200 bg-slate-50 text-slate-500 rounded-lg p-2 text-xs font-medium cursor-not-allowed"
                />
              ) : employee.role === "ENGINEER" ? (
                // Locked for staff roles (client meeting 19 Nov; the server refuses a change).
                <input
                  type="text"
                  disabled
                  value={detailDesig || "—"}
                  className="w-full border border-slate-200 bg-slate-50 text-slate-500 rounded-lg p-2 text-xs font-medium cursor-not-allowed"
                />
              ) : (
                <LookupSelect
                  listKey="staff_grade_description"
                  role={employee.role}
                  value={detailDesig}
                  onChange={setDetailDesig}
                  placeholder="None / Unassigned"
                  inputClassName="w-full border border-slate-300 rounded-lg p-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              )}
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Grade Code
              </label>
              <LookupSelect
                listKey="grade_code"
                designation={detailDesig || null}
                value={detailGrade}
                onChange={setDetailGrade}
                placeholder="None / Unassigned"
                inputClassName="w-full border border-slate-300 rounded-lg p-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500 font-mono"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Authorized Company Driver
              </label>
              <select
                data-testid="detail-is-driver"
                value={detailDriver ? "true" : "false"}
                onChange={(e) => setDetailDriver(e.target.value === "true")}
                className="w-full border border-slate-300 rounded-lg p-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
              >
                <option value="false">No (Non-Driver)</option>
                {/* Engineers can't be drivers (owner, 2 Jan 2027); a current Yes stays visible. */}
                <option value="true" disabled={!canBeDriver(employee.role) && !employee.is_driver}>
                  Yes (Authorized Driver)
                </option>
              </select>
              {!canBeDriver(employee.role) && (
                <p className="mt-1 text-[11px] text-slate-500">An Engineer can't be a designated driver.</p>
              )}
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Reason for Change <span className="text-rose-500">*</span>
              </label>
              <input
                type="text"
                required
                placeholder="e.g. Annual promotion, DL renewal, role reassignment"
                value={detailReason}
                onChange={(e) => setDetailReason(e.target.value)}
                className="w-full border border-slate-300 rounded-lg p-2 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>

            <div>
              <DatePicker
                label="Effective from (optional, defaults to today)"
                value={detailEffective}
                onChange={(iso) => setDetailEffective(iso)}
              />
              <p className="mt-1 text-[11px] text-slate-500">
                A future date schedules the change: the profile stays as it is until the daily job applies it on that day.
              </p>
            </div>

            {pendingChanges.length > 0 && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                <p className="text-xs font-semibold text-amber-800 mb-2">Scheduled changes</p>
                <ul className="space-y-1.5">
                  {pendingChanges.map((item) => (
                    <li key={item.id} className="flex items-center justify-between gap-2 text-xs text-amber-900">
                      <span>
                        {PENDING_ATTRIBUTE_LABEL[item.attribute_name]} → <span className="font-semibold">{pendingValueLabel(item)}</span> from {item.effective_from}
                        <span className="text-amber-700"> ({item.reason})</span>
                      </span>
                      <Button type="button" variant="ghost" size="sm" onClick={() => void handleCancelPendingChange(item)}>
                        Cancel
                      </Button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2 border-t">
              <button
                type="button"
                onClick={() => setEditDetailsModalOpen(false)}
                className="px-4 py-2 border border-slate-200 rounded-lg text-xs font-medium text-slate-700 hover:bg-slate-50 transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingDetails}
                className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-xs font-semibold shadow-xs transition disabled:opacity-50"
              >
                {savingDetails ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Attribute History Modal */}
      {attributeHistoryModalOpen && (
        <Modal
          open
          onClose={() => setAttributeHistoryModalOpen(false)}
          size="lg"
          title={<span className="inline-flex items-center gap-2"><History className="h-5 w-5 text-indigo-600" /> Attribute Change History ({employee.name} - {employee.tally_id})</span>}
          description="Immutable audit trail of designation, grade, and driver status modifications."
          footer={
            <div className="flex w-full flex-wrap items-center justify-end gap-2">
              <button
                  type="button"
                  onClick={() => setAttributeHistoryModalOpen(false)}
                  className="px-4 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-lg text-xs font-semibold transition"
                >
                  Close
                </button>
            </div>
          }
        >
          <div>
            {historyLoading ? (
              <SkeletonTable rows={5} columns={4} className="p-2" />
            ) : attributeHistory.length === 0 ? (
              <EmptyState compact title="No attribute changes recorded for this employee yet." />
            ) : (
              <div className="border border-slate-200 rounded-xl overflow-hidden">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-700 font-semibold border-b border-slate-200">
                    <tr>
                      <th className="p-3">Attribute</th>
                      <th className="p-3">Previous</th>
                      <th className="p-3">New Value</th>
                      <th className="p-3">Effective Date</th>
                      <th className="p-3">Reason / Author</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {attributeHistory.map((item) => (
                      <tr key={item.id} className="hover:bg-slate-50 transition">
                        <td className="p-3 font-semibold text-slate-900 capitalize">
                          {item.attribute_name.replace(/_/g, " ")}
                        </td>
                        <td className="p-3 text-slate-500 font-mono">
                          {item.old_value || "—"}
                        </td>
                        <td className="p-3 font-mono font-bold text-indigo-700">
                          {item.new_value}
                        </td>
                        <td className="p-3 text-slate-600">
                          {item.effective_from}
                        </td>
                        <td className="p-3 text-slate-600">
                          <div className="font-medium text-slate-800">{item.reason}</div>
                          <div className="text-[10px] text-slate-400 mt-0.5">
                            by {item.actor_role} • {new Date(item.created_at).toLocaleString()}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </Modal>
      )}
      {employee && user?.role === "ADMIN" && (
        <CountryMoveDialog
          open={countryMoveOpen}
          employee={employee}
          token={token}
          onClose={() => setCountryMoveOpen(false)}
          onMoved={() => {
            setCountryMoveOpen(false);
            void fetchData();
          }}
        />
      )}
      {employee && user?.role === "ADMIN" && (
        <CountryCorrectionDialog
          open={countryCorrectionOpen}
          employee={employee}
          salaryRows={salaryHistory?.history ?? []}
          token={token}
          onClose={() => setCountryCorrectionOpen(false)}
          onCorrected={() => {
            setCountryCorrectionOpen(false);
            void fetchData();
          }}
        />
      )}
    </div>
  );
};
