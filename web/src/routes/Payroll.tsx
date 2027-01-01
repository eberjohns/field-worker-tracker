import React, { useState, useEffect, useRef } from "react";
import { describeJobProgress, isActiveJob, jobPercent, pollJob, type BackgroundJob } from "../api/backgroundJobs";
import { currencyForCountry, formatMoney } from "../features/format/money";
import { diffClass, fmtDiff, fmtHours, fmtMoney, fmtPct } from "../features/budget/budgetFormat";
import {
  DollarSign,
  Calendar,
  AlertTriangle,
  CheckCircle2,
  Lock,
  RefreshCw,
  FileText,
  Info,
  Download,
  Upload,
  ArrowRight,
  Search,
  Check,
  Layers,
  ChevronDown,
  ChevronRight,
  Building,
  AlertCircle,
  FileSpreadsheet,
  XCircle,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { DatePicker, Modal, MonthPicker, TextField, dates, useDialogs, useToast } from "../ui";
import { monthRunState } from "../features/payroll/runMonth";
import { hasNoScheduledWork, NO_PLAN_EXPLANATION, NO_PLAN_LINE } from "../features/payroll/noPlan";
import { isProrated, joinersLeaversCount } from "../features/payroll/proration";
import { activeCountries, DEFAULT_COUNTRY } from "../features/countries";

// --- Types ---

interface PayrollRunItem {
  id: string;
  country: string;
  period_start: string;
  period_end: string;
  run_no: number;
  /** CANCELLED: a draft cancelled by the Admin, kept for history (DEC-79). */
  status: "DRAFT" | "APPROVED" | "CANCELLED";
  created_at: string;
  approved_at: string | null;
  approved_by_user_id: string | null;
  notes: string | null;
  record_count: number;
  /** The run's currency (AED / SAR); never "$" (v1.16.0). */
  currency?: string | null;
  totals_snapshot?: {
    treat_leaves_as_paid?: boolean;
    gross_pay_total?: string | number;
    net_pay_total?: string | number;
    final_total_staff_cost_total?: string | number;
    /** Records left out of the cost totals because they have no salary structure. */
    missing_salary_structure_count?: number;
    [key: string]: any;
  };
}

interface PayrollRecordItem {
  id: string;
  employee_id: string;
  employee_tally_id?: string;
  tally_id?: string;
  employee_name: string;
  employee_role?: string;
  role?: string;
  /** A non-worker with no scheduled work and no attendance this month (owner, 7 Dec 2026). */
  not_tracked?: boolean;
  /** No salary structure: costs are not real yet and left out of the totals. */
  missing_salary_structure?: boolean;
  standard_hours: number;
  standard_monthly_hours?: number;
  scheduled_hours: number;
  worked_hours: number;
  actual_worked_hours?: number;
  paid_leave_hours: number;
  unpaid_leave_hours: number;
  shortfall_hours: number;
  leave_hours?: number;
  missed_hours?: number;
  missed_hours_deduction: number;
  salary_portion: number;
  basic_salary?: number;
  special_allowance?: number;
  fixed_ot_amount?: number;
  bonus?: number;
  telephone_allowance?: number;
  housing_transport_allowance?: number;
  ot1_hours: number;
  ot1_rate?: number;
  ot1_amount: number;
  ot2_hours: number;
  ot2_rate?: number;
  ot2_amount: number;
  gross_pay: number;
  total_deductions?: number;
  net_pay: number;
  gratuity_provision?: number;
  leave_salary_provision?: number;
  company_provisions_total?: number;
  hr_overhead_amount?: number;
  final_total_staff_cost: number;
  snapshot: any;
}

interface RunIssuesData {
  payroll_run_id: string;
  status: string;
  unapproved_overtime_count: number;
  pending_absence_count?: number;
  /** Short days in review: their shortfall is deducted only once approved (DEC-85). */
  pending_shortfall_count?: number;
  missing_salary_structure_count: number;
  cost_by_schedule_count?: number;
  cost_not_allocated_count?: number;
  cost_by_pool_count?: number;
  no_scheduled_work_count?: number;
  /** Information (DEC-90): joiners and leavers, paid for their days employed. */
  joined_in_month_count?: number;
  left_in_month_count?: number;
  /** Inactive with no last working day: not in the draft until it is set (DEC-90). */
  inactive_no_last_working_day_count?: number;
  /** No join date (owner, 22 Dec 2026): paid the whole month until it is set. */
  no_join_date_count?: number;
  issues: Array<{
    issue_type:
      | "UNAPPROVED_OVERTIME"
      | "PENDING_ABSENCE"
      | "PENDING_SHORTFALL"
      | "MISSING_SALARY_STRUCTURE"
      | "MISSING_STANDARD_HOURS"
      | "COST_BY_SCHEDULE"
      | "COST_NOT_ALLOCATED"
      | "COST_BY_POOL"
      | "NO_SCHEDULED_WORK"
      | "JOINED_IN_MONTH"
      | "LEFT_IN_MONTH"
      | "INACTIVE_NO_LAST_WORKING_DAY"
      | "NO_JOIN_DATE";
    employee_id: string;
    employee_name: string;
    tally_id: string;
    work_date?: string;
    details: string;
  }>;
}

interface RevisionLineItem {
  grade_code: string;
  display_grade_code?: string | null;
  grade_group_title?: string;
  basic_salary: number;
  special_allowance: number;
  fixed_ot_amount: number;
  bonus: number;
  visa_provision: number;
  air_ticket_provision: number;
  uniform_provision: number;
  medical_provision: number;
  accommodation_provision: number;
  transportation_provision?: number;
  planned_hourly_cost: number;
}

interface RevisionSummary {
  id: string;
  code: string;
  name: string;
  country: string;
  effective_from: string;
  lines_count: number;
}

interface BudgetVsActualItem {
  worksite_id: string;
  job_number: string;
  job_name: string;
  country: string;
  assigned_revision_code?: string | null;
  salary_revision_code?: string | null;
  annual_planned_man_hours: number;
  annual_labor_budget: number;
  prorated_budget?: number;
  pro_rated_budget?: number;
  actual_cost_allocated?: number;
  actual_allocated_cost?: number;
  /** Supervision in the actual cost (DEC-77), and the part with no matching budget-only line. */
  supervision_cost?: number | string | null;
  unbudgeted_supervision_cost?: number | string | null;
  variance?: number;
  variance_amount?: number;
  variance_percent?: number;
  is_over_budget?: boolean;
  is_under_budget?: boolean;
  manual_budget_override?: number | null;
  is_custom_budget_override?: boolean;
  missing_rate_hours?: number;
  warnings?: Array<{
    code: string;
    sub_item_code?: string | null;
    grade_code?: string | null;
    annual_hours?: number;
    message: string;
  }>;
  // DEC-59: planned vs actual for the period
  period_from?: string;
  period_to?: string;
  planned_hours?: number | string;
  actual_hours?: number | string;
  hours_diff?: number | string;
  hours_diff_pct?: number | string | null;
  planned_cost?: number | string | null;
  actual_cost?: number | string | null;
  cost_diff?: number | string | null;
  cost_diff_pct?: number | string | null;
  unplanned_hours?: number | string;
}

export const Payroll: React.FC = () => {
  const toast = useToast();
  const dialogs = useDialogs();
  const { token, user } = useAuth();
  const isAdmin = user?.role === "ADMIN";
  // DEC-47: payroll runs, records, revision lines and budgets are Admin only (Batch 5.3b).
  const canAccess = isAdmin;

  // Active Tab
  const [activeTab, setActiveTab] = useState<"RUNS" | "REVISIONS" | "BUDGET">("RUNS");

  // Tab 1: Runs state
  const [runs, setRuns] = useState<PayrollRunItem[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [selectedRunDetail, setSelectedRunDetail] = useState<{
    run: PayrollRunItem;
    records: PayrollRecordItem[];
  } | null>(null);
  const [runIssues, setRunIssues] = useState<RunIssuesData | null>(null);
  const [issuesOpen, setIssuesOpen] = useState(false);
  const [runsLoading, setRunsLoading] = useState(false);
  const [recordSearch, setRecordSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState<string>("ALL");
  const [selectedRecord, setSelectedRecord] = useState<PayrollRecordItem | null>(null);
  const [formulaModalOpen, setFormulaModalOpen] = useState(false);

  // Draft generation modal
  const [generateModalOpen, setGenerateModalOpen] = useState(false);
  // A run is one calendar month per country (DEC-79): the dialog asks only for the month.
  const [genMonth, setGenMonth] = useState<dates.YearMonth>(() => dates.previousMonth());
  const [genCountry, setGenCountry] = useState(DEFAULT_COUNTRY);
  const [genNotes, setGenNotes] = useState("");
  const [genTreatLeavesAsPaid, setGenTreatLeavesAsPaid] = useState(false);
  const [generating, setGenerating] = useState(false);
  // Draft runs are built by a background job (Batch 9 step 4); this is the one in progress.
  const [draftJob, setDraftJob] = useState<BackgroundJob | null>(null);
  const draftJobAbort = useRef<AbortController | null>(null);
  const draftJobActive = draftJob !== null && isActiveJob(draftJob);

  // Approve modal
  const [approveModalOpen, setApproveModalOpen] = useState(false);
  const [approveNotes, setApproveNotes] = useState("");
  // Batch 10 C: approving is irreversible, so the user types APPROVE first.
  const [approveTyped, setApproveTyped] = useState("");
  const [approving, setApproving] = useState(false);

  // Tab 2: Salary Revisions state
  const [revisions, setRevisions] = useState<RevisionSummary[]>([]);
  const [selectedRevisionCode, setSelectedRevisionCode] = useState<string>("");
  const [activeRevisionLines, setActiveRevisionLines] = useState<RevisionLineItem[]>([]);
  const [revisionsLoading, setRevisionsLoading] = useState(false);
  const [diffModalOpen, setDiffModalOpen] = useState(false);
  const [targetRevisionInput, setTargetRevisionInput] = useState("");
  const [targetRevisionName, setTargetRevisionName] = useState("");
  const [targetEffectiveDate, setTargetEffectiveDate] = useState(
    dates.todayIso()
  );
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [previewLines, setPreviewLines] = useState<any[]>([]);
  const [diffResult, setDiffResult] = useState<any | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);

  // Tab 3: Budget vs Actual state
  const [budgetItems, setBudgetItems] = useState<BudgetVsActualItem[]>([]);
  const [budgetLoading, setBudgetLoading] = useState(false);
  const [countryBudgetFilter, setCountryBudgetFilter] = useState(DEFAULT_COUNTRY);
  // Empty = each worksite's current contract year (DEC-59)
  const [budgetFrom, setBudgetFrom] = useState("");
  const [budgetTo, setBudgetTo] = useState("");
  const [updatingWorksiteRevId, setUpdatingWorksiteRevId] = useState<string | null>(null);

  // --- Fetch Runs ---
  const fetchRuns = async () => {
    if (!token) return;
    setRunsLoading(true);
    try {
      const res = await fetch("/api/v1/payroll/runs", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setRuns(data);
        if (data.length > 0 && !selectedRunId) {
          setSelectedRunId(data[0].id);
        }
      }
    } catch (err) {
      console.error("Failed to load payroll runs", err);
    } finally {
      setRunsLoading(false);
    }
  };

  // --- Fetch Run Detail & Issues ---
  const fetchRunDetail = async (runId: string) => {
    if (!token) return;
    try {
      const [detRes, issRes] = await Promise.all([
        fetch(`/api/v1/payroll/runs/${runId}`, {
          headers: { Authorization: `Bearer ${token}` },
        }),
        fetch(`/api/v1/payroll/runs/${runId}/issues`, {
          headers: { Authorization: `Bearer ${token}` },
        }),
      ]);
      if (detRes.ok) {
        const detData = await detRes.json();
        setSelectedRunDetail({
          run: detData,
          records: detData.records || [],
        });
      }
      if (issRes.ok) {
        const issData = await issRes.json();
        setRunIssues(issData);
      }
    } catch (err) {
      console.error("Failed to load run detail", err);
    }
  };

  // --- Fetch Revisions ---
  const fetchRevisions = async () => {
    if (!token) return;
    setRevisionsLoading(true);
    try {
      const res = await fetch("/api/v1/salary-revisions", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data: RevisionSummary[] = await res.json();
        setRevisions(data);
        if (data.length > 0 && !selectedRevisionCode) {
          setSelectedRevisionCode(data[0].code);
        }
      }
    } catch (err) {
      console.error("Failed to load salary revisions", err);
    } finally {
      setRevisionsLoading(false);
    }
  };

  const fetchRevisionDetail = async (code: string) => {
    if (!token || !code) return;
    try {
      const res = await fetch(`/api/v1/salary-revisions/${encodeURIComponent(code)}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setActiveRevisionLines(data.lines || []);
      }
    } catch (err) {
      console.error("Failed to load revision detail", err);
    }
  };

  // --- Fetch Budget vs Actual ---
  const fetchBudgetVsActual = async () => {
    if (!token) return;
    setBudgetLoading(true);
    try {
      const params = new URLSearchParams();
      if (countryBudgetFilter) params.set("country", countryBudgetFilter);
      if (budgetFrom && budgetTo) {
        params.set("from", budgetFrom);
        params.set("to", budgetTo);
      }
      const url = `/api/v1/payroll/budget-vs-actual?${params.toString()}`;
      const res = await fetch(url, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setBudgetItems(data);
      }
    } catch (err) {
      console.error("Failed to load budget vs actual", err);
    } finally {
      setBudgetLoading(false);
    }
  };

  // Initial loads
  useEffect(() => {
    if (canAccess) {
      fetchRuns();
      fetchRevisions();
      fetchBudgetVsActual();
    }
  }, [token, canAccess]);

  useEffect(() => {
    if (selectedRunId) {
      fetchRunDetail(selectedRunId);
    }
  }, [selectedRunId, token]);

  useEffect(() => {
    if (selectedRevisionCode) {
      fetchRevisionDetail(selectedRevisionCode);
    }
  }, [selectedRevisionCode, token]);

  useEffect(() => {
    if (activeTab === "BUDGET") {
      fetchBudgetVsActual();
    }
  }, [activeTab, countryBudgetFilter, budgetFrom, budgetTo]);

  // Follow a draft job until it ends, then show the new run (or the reason it failed).
  const followDraftJob = async (jobId: string) => {
    draftJobAbort.current?.abort();
    const ctrl = new AbortController();
    draftJobAbort.current = ctrl;
    try {
      const done = await pollJob(jobId, token, setDraftJob, { signal: ctrl.signal });
      if (!done) return;
      if (done.status === "SUCCEEDED") {
        await fetchRuns();
        const runId = done.result?.payroll_run_id;
        if (typeof runId === "string") setSelectedRunId(runId);
        toast.success("Payroll draft ready", `Run #${String(done.result?.run_no ?? "")}`);
      } else {
        toast.error(done.error_message || "Payroll draft failed.");
      }
    } catch (err) {
      console.error("Failed to follow payroll draft job", err);
      toast.error("Lost track of the payroll draft. Refresh the page to see its result.");
    } finally {
      if (draftJobAbort.current === ctrl) {
        draftJobAbort.current = null;
        setDraftJob(null);
      }
    }
  };

  // Start a draft job; true when it started (or one for the same month was already running).
  const startDraftJob = async (body: Record<string, unknown>, failMessage: string): Promise<boolean> => {
    const res = await fetch("/api/v1/payroll/runs/jobs", {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (res.status === 202) {
      setDraftJob(data as BackgroundJob);
      void followDraftJob((data as BackgroundJob).id);
      return true;
    }
    if (res.status === 409 && typeof data?.job_id === "string") {
      toast.info("This month's draft is already being generated", "Showing its progress.");
      void followDraftJob(data.job_id);
      return true;
    }
    toast.error(data, failMessage);
    return false;
  };

  // A draft started earlier (another tab, or before a reload) is still running: show it.
  useEffect(() => {
    if (!isAdmin || !token) return;
    let cancelled = false;
    fetch("/api/v1/background-jobs?kind=payroll_draft&active=true&limit=1", {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => (r.ok ? r.json() : []))
      .then((jobs: BackgroundJob[]) => {
        if (!cancelled && jobs.length > 0) {
          setDraftJob(jobs[0]);
          void followDraftJob(jobs[0].id);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
      draftJobAbort.current?.abort();
    };
  }, [isAdmin, token]);

  // Actions
  const genMonthState = monthRunState(runs, genCountry, genMonth);
  const handleGenerateDraft = async () => {
    if (genMonthState.kind === "APPROVED" || genMonthState.kind === "OVERLAP") return;
    const period = dates.monthPeriod(genMonth);
    setGenerating(true);
    try {
      const started = await startDraftJob(
        {
          period_start: period.start,
          period_end: period.end,
          country: genCountry,
          notes: genNotes.trim() || undefined,
          treat_leaves_as_paid: genTreatLeavesAsPaid,
        },
        "Failed to generate payroll draft.",
      );
      if (started) {
        setGenerateModalOpen(false);
        setGenNotes("");
        setGenTreatLeavesAsPaid(false);
      }
    } catch (err) {
      console.error("Failed to generate draft", err);
      toast.error("Error generating draft run.");
    } finally {
      setGenerating(false);
    }
  };

  const handleRerunDraft = async (alreadyConfirmed = false) => {
    if (!selectedRunDetail || !isAdmin) return;
    if (!alreadyConfirmed && !(await dialogs.confirm({ title: "Re-run payroll draft?", message: `Re-run draft for ${selectedRunDetail.run.period_start} to ${selectedRunDetail.run.period_end}? This will increment Run No and recalculate with latest approved attendance.`, confirmLabel: "Re-run draft" }))) {
      return;
    }
    try {
      await startDraftJob(
        {
          period_start: selectedRunDetail.run.period_start,
          period_end: selectedRunDetail.run.period_end,
          country: selectedRunDetail.run.country,
          notes: `Re-run from Run #${selectedRunDetail.run.run_no}`,
          treat_leaves_as_paid: Boolean(selectedRunDetail.run.totals_snapshot?.treat_leaves_as_paid),
        },
        "Failed to re-run draft.",
      );
    } catch (err) {
      console.error("Failed to re-run draft", err);
      toast.error("Error re-running draft.");
    }
  };

  const [cancelling, setCancelling] = useState(false);
  const handleCancelDraft = async () => {
    if (!selectedRunDetail || !isAdmin || selectedRunDetail.run.status !== "DRAFT") return;
    const { run } = selectedRunDetail;
    const reason = await dialogs.prompt({
      title: "Cancel payroll draft?",
      message: `Run #${run.run_no} for ${run.period_start} to ${run.period_end} (${run.country}) is kept for history, marked cancelled and left out of reports. The month can then be generated again.`,
      confirmLabel: "Cancel draft",
      variant: "destructive",
      input: { label: "Reason (optional)" },
    });
    if (reason === null) return;
    setCancelling(true);
    try {
      const res = await fetch(`/api/v1/payroll/runs/${run.id}/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ reason: reason.trim() || null }),
      });
      if (res.ok) {
        toast.success(`Run #${run.run_no} cancelled.`);
        await fetchRuns();
        await fetchRunDetail(run.id);
      } else {
        toast.error(await res.json().catch(() => ({})), "Failed to cancel the draft.");
      }
    } finally {
      setCancelling(false);
    }
  };

  const handleApproveRun = async () => {
    if (!selectedRunId || !isAdmin) return;
    setApproving(true);
    try {
      const res = await fetch(`/api/v1/payroll/runs/${selectedRunId}/approve?notes=${encodeURIComponent(approveNotes)}`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        setApproveModalOpen(false);
        setApproveNotes("");
        await fetchRuns();
        await fetchRunDetail(selectedRunId);
      } else {
        const err = await res.json();
        if (err?.code === "PAYROLL_DRAFT_STALE") {
          // PAY-3: attendance or leave changed after this draft was run; approving would
          // lock the month on old figures. Offer the re-run instead.
          setApproveModalOpen(false);
          if (
            await dialogs.confirm({
              title: "This draft is out of date",
              message: err.detail ?? "Attendance changed after this draft was run. Re-run it, check it, then approve.",
              confirmLabel: "Re-run draft",
            })
          ) {
            await handleRerunDraft(true);
          }
        } else {
          toast.error(err, "Failed to approve payroll run.");
        }
      }
    } catch (err) {
      console.error("Approve error", err);
    } finally {
      setApproving(false);
    }
  };

  const handleUpdateWorksiteRevision = async (worksiteId: string, revisionCode: string) => {
    setUpdatingWorksiteRevId(worksiteId);
    try {
      const res = await fetch(
        `/api/v1/payroll/worksites/${worksiteId}/revision?revision_code=${encodeURIComponent(revisionCode)}`,
        {
          method: "PUT",
          headers: { Authorization: `Bearer ${token}` },
        }
      );
      if (res.ok) {
        await fetchBudgetVsActual();
      } else {
        toast.error("Failed to update worksite revision.");
      }
    } catch (err) {
      console.error("Error updating worksite revision", err);
    } finally {
      setUpdatingWorksiteRevId(null);
    }
  };

  const handleExportRevisionTemplate = async () => {
    if (!token) return;
    try {
      const code = selectedRevisionCode || "ALL";
      const res = await fetch(`/api/v1/salary-revisions/${code}/export-template`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error("Failed to export template");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `salary_revision_${code}_template.xlsx`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      window.URL.revokeObjectURL(url);
    } catch (err) {
      console.error("Export template error", err);
      toast.error("Failed to export revision Excel template.");
    }
  };

  const handleFileUploadAndPreview = async (selectedFile?: File) => {
    const file = selectedFile || uploadFile;
    if (!file) {
      toast.warning("Please choose an Excel (.xlsx/.xls) or CSV file first.");
      return;
    }
    const targetCode = targetRevisionInput.trim() || `${selectedRevisionCode || "REV-2026"}-V2`;
    setTargetRevisionInput(targetCode);
    setDiffLoading(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const queryParams = new URLSearchParams({
        target_revision_code: targetCode,
        ...(selectedRevisionCode ? { base_revision_code: selectedRevisionCode } : {}),
      });

      const res = await fetch(`/api/v1/salary-revisions/preview-file?${queryParams.toString()}`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
        },
        body: formData,
      });

      if (res.ok) {
        const data = await res.json();
        setDiffResult(data);
        setPreviewLines(data.preview_lines || []);
      } else {
        const err = await res.json().catch(() => ({}));
        toast.error(err, "Failed to analyze and diff the uploaded spreadsheet.");
      }
    } catch (err) {
      console.error("File upload diff error", err);
      toast.error("An unexpected error occurred while analyzing the file.");
    } finally {
      setDiffLoading(false);
    }
  };

  const handleLineValueChange = (index: number, field: string, value: any) => {
    setPreviewLines((prev) => {
      const updated = [...prev];
      updated[index] = { ...updated[index], [field]: value };
      return updated;
    });
  };

  const handleSaveImportedRevision = async () => {
    const code = targetRevisionInput.trim();
    if (!code) {
      toast.warning("Please specify a target revision code.");
      return;
    }
    if (!previewLines || previewLines.length === 0) {
      toast.error("No revision lines to save. Please upload a spreadsheet first.");
      return;
    }
    setDiffLoading(true);
    try {
      const res = await fetch("/api/v1/salary-revisions", {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          code: code,
          name: targetRevisionName.trim() || `Salary Revision ${code}`,
          country: DEFAULT_COUNTRY,
          effective_from: targetEffectiveDate || dates.todayIso(),
          lines: previewLines,
        }),
      });
      if (res.ok) {
        setDiffModalOpen(false);
        setDiffResult(null);
        setUploadFile(null);
        setPreviewLines([]);
        setTargetRevisionInput("");
        setTargetRevisionName("");
        await fetchRevisions();
        setSelectedRevisionCode(code);
        toast.success(`Salary Revision ${code} created successfully!`);
      } else {
        const err = await res.json().catch(() => ({}));
        toast.error(err, "Failed to save salary revision.");
      }
    } catch (err) {
      console.error("Save revision error", err);
      toast.error("Error saving revision.");
    } finally {
      setDiffLoading(false);
    }
  };

  // Filter records
  // Money in the run's currency (falls back to its country's currency).
  const runCurrency =
    selectedRunDetail?.run.currency || currencyForCountry(selectedRunDetail?.run.country);
  const money = (v: number | string | null | undefined) => formatMoney(v ?? 0, runCurrency);

  const filteredRecords = (selectedRunDetail?.records || []).filter((r) => {
    const role = (r.employee_role || r.role || "WORKER").toUpperCase();
    if (roleFilter !== "ALL" && role !== roleFilter) return false;
    if (!recordSearch.trim()) return true;
    const term = recordSearch.toLowerCase();
    const nameMatch = (r.employee_name || "").toLowerCase().includes(term);
    const tallyMatch = (r.employee_tally_id || r.tally_id || "").toLowerCase().includes(term);
    const roleMatch = role.toLowerCase().includes(term);
    return nameMatch || tallyMatch || roleMatch;
  });

  if (!canAccess) {
    return (
      <div className="p-8 text-center bg-white rounded-xl border border-slate-200 space-y-4">
        <AlertCircle className="w-12 h-12 text-rose-500 mx-auto" />
        <h3 className="text-lg font-bold text-slate-800">Access Restricted</h3>
        <p className="text-slate-500 text-sm">
          Month-end payroll calculations and cost allocations are only accessible by Administrators and Engineers.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Top Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white p-6 rounded-2xl border border-slate-200 shadow-xs">
        <div>
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-indigo-50 text-indigo-600 rounded-xl">
              <DollarSign className="w-6 h-6" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900">Month-End Payroll & Job Budget</h1>
              <p className="text-xs text-slate-500">
                Monthly draft runs, unapproved overtime detection, immutable snapshots, grade revisions, and dynamic budget vs actual costs.
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isAdmin && (
            <button
              onClick={() => {
                setGenMonth(dates.previousMonth());
                setGenerateModalOpen(true);
              }}
              disabled={draftJobActive}
              className="disabled:opacity-50 inline-flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white rounded-xl text-xs font-semibold hover:bg-indigo-700 shadow-xs transition"
            >
              <Calendar className="w-4 h-4" />
              Generate Draft Run
            </button>
          )}

          <button
            onClick={() => setFormulaModalOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-2 bg-slate-100 text-slate-700 rounded-xl text-xs font-medium hover:bg-slate-200 transition"
            title="Formula & Compliance Information"
          >
            <Info className="w-4 h-4 text-indigo-600" />
            <span>Formula Guide</span>
          </button>
        </div>
      </div>

      {draftJobActive && draftJob && (
        <div role="status" aria-live="polite" className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-xs text-indigo-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold">
              Generating payroll draft {String(draftJob.params.country ?? "")} {String(draftJob.params.period_start ?? "").slice(0, 7)}
            </span>
            <span>{describeJobProgress(draftJob)}</span>
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-indigo-100">
            <div className="h-full bg-indigo-600 transition-all" style={{ width: `${jobPercent(draftJob)}%` }} />
          </div>
          <p className="mt-1.5 text-indigo-700">You can leave this page; the draft keeps going and appears in the runs list when it is ready.</p>
        </div>
      )}

      {/* Tabs Navigation */}
      <div className="flex border-b border-slate-200 gap-6 text-sm font-semibold text-slate-600">
        <button
          onClick={() => setActiveTab("RUNS")}
          className={`pb-3 flex items-center gap-2 transition border-b-2 ${
            activeTab === "RUNS"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Layers className="w-4 h-4" />
          Payroll Runs & Approvals
          {runs.length > 0 && (
            <span className="px-2 py-0.5 text-3xs rounded-full bg-slate-100 text-slate-600 font-mono">
              {runs.length}
            </span>
          )}
        </button>

        <button
          onClick={() => setActiveTab("REVISIONS")}
          className={`pb-3 flex items-center gap-2 transition border-b-2 ${
            activeTab === "REVISIONS"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <FileText className="w-4 h-4" />
          Salary Revisions
          {revisions.length > 0 && (
            <span className="px-2 py-0.5 text-3xs rounded-full bg-indigo-50 text-indigo-600 font-mono">
              {revisions.length}
            </span>
          )}
        </button>

        <button
          onClick={() => setActiveTab("BUDGET")}
          className={`pb-3 flex items-center gap-2 transition border-b-2 ${
            activeTab === "BUDGET"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Building className="w-4 h-4" />
          Job Budget vs Actual
        </button>
      </div>

      {/* ========================================================================= */}
      {/* TAB 1: PAYROLL RUNS & APPROVALS                                           */}
      {/* ========================================================================= */}
      {activeTab === "RUNS" && (
        <div className="space-y-6">
          {/* Top Runs Selector Bar */}
          <div className="bg-white p-4 rounded-xl border border-slate-200 flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3 flex-wrap">
              <span className="text-xs font-bold uppercase text-slate-500">Select Month Run:</span>
              <div className="flex gap-2 flex-wrap">
                {runs.map((r) => {
                  const isSel = r.id === selectedRunId;
                  const isDraft = r.status === "DRAFT";
                  const isCancelled = r.status === "CANCELLED";
                  return (
                    <button
                      key={r.id}
                      onClick={() => setSelectedRunId(r.id)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-medium border flex items-center gap-2 transition ${
                        isSel
                          ? "bg-indigo-50 border-indigo-400 text-indigo-900 shadow-2xs font-bold"
                          : "bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100"
                      }`}
                    >
                      <span>{r.period_start.substring(0, 7)}</span>
                      <span className="font-mono text-3xs px-1.5 py-0.2 bg-white rounded border border-slate-200">
                        Run #{r.run_no}
                      </span>
                      {isCancelled ? (
                        <span className="text-slate-500 bg-slate-100 px-1.5 py-0.2 rounded text-3xs font-bold line-through">
                          CANCELLED
                        </span>
                      ) : isDraft ? (
                        <span className="text-amber-700 bg-amber-100 px-1.5 py-0.2 rounded text-3xs font-bold">
                          DRAFT
                        </span>
                      ) : (
                        <span className="text-emerald-700 bg-emerald-100 px-1.5 py-0.2 rounded text-3xs font-bold flex items-center gap-0.5">
                          <Check className="w-3 h-3" /> APPROVED
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex items-center gap-2">
              <button
                onClick={fetchRuns}
                className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-500 transition"
                title="Refresh Runs"
              >
                <RefreshCw className={`w-4 h-4 ${runsLoading ? "animate-spin text-indigo-600" : ""}`} />
              </button>
            </div>
          </div>

          {selectedRunDetail ? (
            <div className="space-y-6">
              {/* Run Overview Card */}
              <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-6">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-100 pb-4">
                  <div>
                    <div className="flex items-center gap-3">
                      <h2 className="text-lg font-bold text-slate-900">
                        Payroll Run #{selectedRunDetail.run.run_no} ({selectedRunDetail.run.country})
                      </h2>
                      {selectedRunDetail.run.status === "CANCELLED" ? (
                        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-slate-100 text-slate-600 border border-slate-200">
                          CANCELLED (kept for history)
                        </span>
                      ) : selectedRunDetail.run.status === "DRAFT" ? (
                        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-amber-50 text-amber-700 border border-amber-200">
                          DRAFT (Unapproved)
                        </span>
                      ) : (
                        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center gap-1">
                          <Lock className="w-3.5 h-3.5" /> APPROVED SNAPSHOT
                        </span>
                      )}
                      {selectedRunDetail.run.totals_snapshot?.treat_leaves_as_paid && (
                        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-teal-50 text-teal-700 border border-teal-200">
                          All Leaves Paid
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-500 mt-1 font-mono">
                      Period: {selectedRunDetail.run.period_start} → {selectedRunDetail.run.period_end} • Created:{" "}
                      {new Date(selectedRunDetail.run.created_at).toLocaleString()}
                    </p>
                  </div>

                  {/* Actions for Run */}
                  <div className="flex items-center gap-2 flex-wrap">
                    {selectedRunDetail.run.status === "DRAFT" && isAdmin && (
                      <>
                        <button
                          onClick={() => handleRerunDraft()}
                          disabled={draftJobActive}
                          className="disabled:opacity-50 px-3 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl text-xs font-semibold flex items-center gap-1.5 transition"
                          title="Re-run draft to recalculate attendance and pick up newly approved overtime"
                        >
                          <RefreshCw className="w-3.5 h-3.5" />
                          Re-Run Draft
                        </button>

                        <button
                          onClick={handleCancelDraft}
                          disabled={draftJobActive || cancelling}
                          className="disabled:opacity-50 px-3 py-2 bg-white hover:bg-rose-50 text-rose-700 border border-rose-200 rounded-xl text-xs font-semibold flex items-center gap-1.5 transition"
                          title="Cancel this draft: it is kept for history and the month can be generated again"
                        >
                          <XCircle className="w-3.5 h-3.5" />
                          Cancel Draft
                        </button>

                        <button
                          onClick={() => setApproveModalOpen(true)}
                          className="px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow-xs transition"
                        >
                          <CheckCircle2 className="w-4 h-4" />
                          Approve Payroll
                        </button>
                      </>
                    )}

                    {selectedRunDetail.run.status === "CANCELLED" && (
                      <div className="text-xs text-slate-500 bg-slate-50 px-3 py-1.5 rounded-lg border border-slate-200 font-medium">
                        Cancelled: generate the month again to make a new draft.
                      </div>
                    )}

                    {selectedRunDetail.run.status === "APPROVED" && (
                      <div className="text-xs text-slate-500 bg-slate-50 px-3 py-1.5 rounded-lg border border-slate-200 flex items-center gap-1.5 font-medium">
                        <Lock className="w-3.5 h-3.5 text-emerald-600" />
                        <span>Locked on {new Date(selectedRunDetail.run.approved_at || "").toLocaleDateString()}</span>
                      </div>
                    )}
                  </div>
                </div>

                {/* KPI Metrics */}
                <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                    <span className="text-3xs uppercase font-bold text-slate-400 block">Workers</span>
                    <span className="text-lg font-bold text-slate-900 font-mono">
                      {selectedRunDetail.run.record_count}
                    </span>
                  </div>

                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                    <span className="text-3xs uppercase font-bold text-slate-400 block">Gross Payroll</span>
                    <span className="text-lg font-bold text-slate-900 font-mono">
                      {money(selectedRunDetail.run.totals_snapshot?.gross_pay_total)}
                    </span>
                  </div>

                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                    <span className="text-3xs uppercase font-bold text-slate-400 block">Net Employee Pay</span>
                    <span className="text-lg font-bold text-indigo-700 font-mono">
                      {money(selectedRunDetail.run.totals_snapshot?.net_pay_total)}
                    </span>
                  </div>

                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                    <span className="text-3xs uppercase font-bold text-slate-400 block">Overtime Paid</span>
                    <span className="text-lg font-bold text-amber-700 font-mono">
                      {money(
                        (selectedRunDetail.records || []).reduce((acc, r) => acc + Number(r.ot1_amount || 0) + Number(r.ot2_amount || 0), 0)
                      )}
                    </span>
                  </div>

                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                    <span className="text-3xs uppercase font-bold text-slate-400 block">Missed Deductions</span>
                    <span className="text-lg font-bold text-rose-700 font-mono">
                      {money(
                        (selectedRunDetail.records || []).reduce((acc, r) => acc + Number(r.missed_hours_deduction || 0), 0)
                      )}
                    </span>
                  </div>

                  <div className="bg-indigo-50/60 p-3.5 rounded-xl border border-indigo-100">
                    <span className="text-3xs uppercase font-bold text-indigo-600 block">Employer Cost (+5% OH)</span>
                    <span className="text-lg font-bold text-indigo-900 font-mono">
                      {money(selectedRunDetail.run.totals_snapshot?.final_total_staff_cost_total)}
                    </span>
                    {Number(selectedRunDetail.run.totals_snapshot?.missing_salary_structure_count ?? 0) > 0 && (
                      <span className="block text-3xs text-amber-700 mt-0.5">
                        Excludes {selectedRunDetail.run.totals_snapshot?.missing_salary_structure_count} without a salary structure
                      </span>
                    )}
                  </div>
                </div>

                {/* Issues Notification Panel */}
                {runIssues && (runIssues.unapproved_overtime_count > 0 || (runIssues.pending_absence_count ?? 0) > 0 || (runIssues.pending_shortfall_count ?? 0) > 0 || runIssues.missing_salary_structure_count > 0 || (runIssues.cost_by_schedule_count ?? 0) > 0 || (runIssues.cost_not_allocated_count ?? 0) > 0 || (runIssues.cost_by_pool_count ?? 0) > 0 || (runIssues.no_scheduled_work_count ?? 0) > 0 || joinersLeaversCount(runIssues) > 0 || (runIssues.inactive_no_last_working_day_count ?? 0) > 0 || (runIssues.no_join_date_count ?? 0) > 0) && (
                  <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 text-xs space-y-2">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 text-amber-900 font-bold">
                        <AlertTriangle className="w-4 h-4 text-amber-600" />
                        <span>
                          Payroll Draft Issues ({runIssues.unapproved_overtime_count} unapproved overtime,{" "}
                          {runIssues.pending_absence_count ?? 0} absences pending review,{" "}
                          {(runIssues.pending_shortfall_count ?? 0) > 0 && `${runIssues.pending_shortfall_count} short days pending review, `}
                          {runIssues.missing_salary_structure_count} missing salary structure
                          {(runIssues.inactive_no_last_working_day_count ?? 0) > 0 && `, ${runIssues.inactive_no_last_working_day_count} inactive with no last working day`}
                          {(runIssues.no_join_date_count ?? 0) > 0 && `, ${runIssues.no_join_date_count} with no join date`}
                          {(runIssues.cost_by_schedule_count ?? 0) > 0 && `, ${runIssues.cost_by_schedule_count} costed by schedule`}
                          {(runIssues.cost_not_allocated_count ?? 0) > 0 && `, ${runIssues.cost_not_allocated_count} cost not allocated`}
                          {(runIssues.cost_by_pool_count ?? 0) > 0 && `, ${runIssues.cost_by_pool_count} costed by the overhead pool`}
                          {(runIssues.no_scheduled_work_count ?? 0) > 0 && `, ${runIssues.no_scheduled_work_count} without scheduled work`}
                          {joinersLeaversCount(runIssues) > 0 && `, ${joinersLeaversCount(runIssues)} joining or leaving`})
                        </span>
                      </div>
                      <button
                        onClick={() => setIssuesOpen(!issuesOpen)}
                        className="text-amber-800 font-semibold hover:underline flex items-center gap-1 text-3xs uppercase tracking-wider"
                      >
                        {issuesOpen ? "Hide Issues" : "Inspect Issues"}
                        {issuesOpen ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                      </button>
                    </div>

                    <p className="text-amber-800 leading-relaxed text-3xs">
                      Unapproved overtime is held back and not included in pay until approved in the Attendance Approvals inbox.
                      Approving the draft with pending overtime will exclude those overtime hours from this month's slip.
                      Absent days and short days (shortfall beyond the grace) are deducted only once approved in the
                      same inbox (DEC-85).
                      Job costs are allocated by approved attended hours; a worker with none approved yet is
                      allocated by scheduled hours until the draft is recalculated.
                      Supervisors, superintendents and engineers with no hours of their own are costed to the
                      worksites they answer for, weighted by their crew's hours; anyone with no worksites goes to
                      the overhead pool, spread by each site's share of worker cost.
                    </p>

                    {runIssues.missing_salary_structure_count > 0 && (
                      <p className="text-amber-900 leading-relaxed text-3xs font-semibold">
                        {runIssues.missing_salary_structure_count} with a missing salary structure{" "}
                        {runIssues.missing_salary_structure_count === 1 ? "is" : "are"} left out of the employer cost total
                        until a salary exists and the draft is recalculated.
                      </p>
                    )}
                    {(runIssues.inactive_no_last_working_day_count ?? 0) > 0 && (
                      <p className="text-amber-900 leading-relaxed text-3xs font-semibold">
                        Inactive with no last working day: set it, then re-run.{" "}
                        {runIssues.inactive_no_last_working_day_count} worker
                        {runIssues.inactive_no_last_working_day_count === 1 ? " is" : "s are"} not in this draft:{" "}
                        {runIssues.issues
                          .filter((iss) => iss.issue_type === "INACTIVE_NO_LAST_WORKING_DAY")
                          .map((iss) => iss.tally_id)
                          .join(", ")}
                        . Set it on the worker's page (Employees › the worker › Last working day), then re-run the draft
                        (DEC-90).
                      </p>
                    )}
                    {(runIssues.no_join_date_count ?? 0) > 0 && (
                      <p className="text-amber-900 leading-relaxed text-3xs font-semibold" data-testid="no-join-date">
                        No join date: set it, then re-run. {runIssues.no_join_date_count} worker
                        {runIssues.no_join_date_count === 1 ? " has" : "s have"} none:{" "}
                        {runIssues.issues
                          .filter((iss) => iss.issue_type === "NO_JOIN_DATE")
                          .map((iss) => iss.tally_id)
                          .join(", ")}
                        . Until it is set this draft pays the whole month. Set it on the worker's page (Employees › the
                        worker › Profile › Join date), then re-run the draft.
                      </p>
                    )}
                    {(runIssues.no_scheduled_work_count ?? 0) > 0 && (
                      <p className="text-amber-900 leading-relaxed text-3xs font-semibold">
                        {runIssues.no_scheduled_work_count} worker{runIssues.no_scheduled_work_count === 1 ? "" : "s"} had no
                        scheduled work this month:{" "}
                        {runIssues.issues
                          .filter((iss) => iss.issue_type === "NO_SCHEDULED_WORK")
                          .map((iss) => iss.tally_id)
                          .join(", ")}
                        . With no planned hours to miss, they are paid the monthly salary (plus approved overtime, less
                        approved unpaid leave). Check the plan before approving.
                      </p>
                    )}

                    {joinersLeaversCount(runIssues) > 0 && (
                      <p className="text-slate-700 leading-relaxed text-3xs">
                        For information: {runIssues.joined_in_month_count ?? 0} joined and{" "}
                        {runIssues.left_in_month_count ?? 0} left this month (
                        {runIssues.issues
                          .filter((iss) => iss.issue_type === "JOINED_IN_MONTH" || iss.issue_type === "LEFT_IN_MONTH")
                          .map((iss) => iss.tally_id)
                          .join(", ")}
                        ). Their fixed pay and provisions are prorated by calendar days, from the join date up to the
                        last working day (DEC-90).
                      </p>
                    )}

                    {issuesOpen && (
                      <div className="pt-2 border-t border-amber-200/60 space-y-1.5 max-h-48 overflow-y-auto">
                        {runIssues.issues.map((iss, i) => (
                          <div key={i} className="flex items-center justify-between bg-white/70 p-2 rounded border border-amber-200 text-3xs">
                            <div>
                              <span className="font-bold text-slate-800">{iss.employee_name}</span> ({iss.tally_id})
                              {iss.work_date && <span className="text-slate-500 ml-1.5 font-mono">Date: {iss.work_date}</span>}
                              <span className="block text-amber-800 mt-0.5">{iss.details}</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Worker Records Table */}
              <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
                <div className="p-4 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-bold text-slate-900">Worker Payroll Records</h3>
                    <span className="text-xs bg-slate-100 text-slate-600 px-2 py-0.5 rounded-full font-mono">
                      {filteredRecords.length} workers
                    </span>
                  </div>

                  <div className="flex items-center gap-2 flex-wrap">
                    <select
                      value={roleFilter}
                      onChange={(e) => setRoleFilter(e.target.value)}
                      className="px-3 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-lg font-medium text-slate-700 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                    >
                      <option value="ALL">All Roles</option>
                      <option value="WORKER">Workers</option>
                      <option value="SUPERVISOR">Supervisors</option>
                      <option value="SUPERINTENDENT">Superintendents</option>
                      <option value="ENGINEER">Engineers</option>
                      <option value="ADMIN">Admins</option>
                    </select>

                    <div className="relative w-full sm:w-64">
                      <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
                      <input
                        type="text"
                        placeholder="Search worker name or ID..."
                        value={recordSearch}
                        onChange={(e) => setRecordSearch(e.target.value)}
                        className="w-full pl-9 pr-3 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-1 focus:ring-indigo-500"
                      />
                    </div>
                  </div>
                </div>

                <div className="fw-table-scroll fw-sticky-first">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-50/70 border-b border-slate-200 text-3xs font-bold uppercase text-slate-500">
                        <th className="py-2.5 px-4">Worker</th>
                        <th className="py-2.5 px-3">Role</th>
                        <th className="py-2.5 px-3">
                          <span>Std / Sched / Worked</span>
                          <span className="block text-4xs normal-case text-slate-400 font-normal">26-day target, plan, actual</span>
                        </th>
                        <th className="py-2.5 px-3">Missed (Ded)</th>
                        <th className="py-2.5 px-3">OT1 (Normal)</th>
                        <th className="py-2.5 px-3">OT2 (Holiday)</th>
                        <th className="py-2.5 px-3">Gross Pay</th>
                        <th className="py-2.5 px-3">Net Pay</th>
                        <th className="py-2.5 px-3">Total Staff Cost</th>
                        <th className="py-2.5 px-4 text-right">Details</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {filteredRecords.map((r) => {
                        const role = (r.employee_role || r.role || "WORKER").toUpperCase();
                        const roleColor =
                          role === "ADMIN"
                            ? "bg-amber-50 text-amber-700 border-amber-200"
                            : role === "SUPERVISOR"
                            ? "bg-purple-50 text-purple-700 border-purple-200"
                            : role === "ENGINEER"
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : "bg-blue-50 text-blue-700 border-blue-200";
                        const stdDaily = Number(r.standard_hours || 8);
                        const stdMonthly = Number(r.standard_monthly_hours ?? stdDaily * 26);
                        const worked = Number(r.actual_worked_hours ?? r.worked_hours ?? 0);
                        const sched = Number(r.scheduled_hours ?? 0);
                        // A driver's plan is their planned camp-to-camp days (DEC-76).
                        const schedCampToCamp = r.snapshot?.scheduled_hours_basis === "DRIVER_PLAN";
                        const missed = Number(r.missed_hours ?? 0);
                        const missedDed = Number(r.missed_hours_deduction ?? 0);
                        const ot1 = Number(r.ot1_hours ?? 0);
                        const ot1Amt = Number(r.ot1_amount ?? 0);
                        const ot2 = Number(r.ot2_hours ?? 0);
                        const ot2Amt = Number(r.ot2_amount ?? 0);
                        const gross = Number(r.gross_pay ?? 0);
                        const net = Number(r.net_pay ?? 0);
                        const totalCost = Number(r.final_total_staff_cost ?? 0);
                        const noSalary = r.missing_salary_structure === true;
                        // No plan this month: the gross is the monthly salary (client feedback, 10 Dec 2026).
                        const noPlan = hasNoScheduledWork(r);
                        const noSalaryCell = (
                          <span className="text-slate-400" title="Missing salary structure: not counted in the totals">
                            —
                          </span>
                        );

                        return (
                          <tr key={r.id} className="hover:bg-slate-50/60 transition">
                            <td className="py-2.5 px-4">
                              <span className="font-bold text-slate-900 block">{r.employee_name}</span>
                              <span className="text-3xs font-mono text-slate-500">{r.employee_tally_id || r.tally_id || "—"}</span>
                              {noSalary && (
                                <span className="mt-0.5 flex items-center gap-1 text-3xs font-semibold text-amber-700">
                                  <AlertTriangle className="w-3 h-3" />
                                  Missing salary structure
                                </span>
                              )}
                            </td>
                            <td className="py-2.5 px-3">
                              <span className={`px-2 py-0.5 rounded text-3xs font-semibold border ${roleColor}`}>
                                {role}
                              </span>
                            </td>
                            <td className="py-2.5 px-3 font-mono">
                              <div className="flex flex-col">
                                <span className="text-slate-700 font-medium">
                                  {stdDaily}h/d ({stdMonthly.toFixed(0)}h)
                                </span>
                                {r.not_tracked ? (
                                  <span className="text-3xs text-slate-500 font-bold">Not tracked</span>
                                ) : (
                                  <>
                                    <span
                                      className="text-3xs text-slate-500"
                                      title={
                                        schedCampToCamp
                                          ? "Driver: the planned camp-to-camp days minus the break, the plan attendance measures them against"
                                          : "Hours of the scheduled site work this month"
                                      }
                                    >
                                      Sched: {sched.toFixed(1)}h{schedCampToCamp ? " (camp to camp)" : ""}
                                    </span>
                                    <span className="text-3xs text-indigo-700 font-bold">
                                      Worked: {worked.toFixed(1)}h
                                    </span>
                                  </>
                                )}
                              </div>
                            </td>
                            <td className="py-2.5 px-3 font-mono">
                              {missed > 0 ? (
                                <span className="text-rose-600 font-semibold">
                                  {missed.toFixed(1)}h ({money(-missedDed)})
                                </span>
                              ) : (
                                <span className="text-slate-400">0h</span>
                              )}
                            </td>
                            <td className="py-2.5 px-3 font-mono">
                              {ot1 > 0 ? (
                                <span className="text-amber-700 font-semibold">
                                  {ot1.toFixed(1)}h ({money(ot1Amt)})
                                </span>
                              ) : (
                                <span className="text-slate-400">0h</span>
                              )}
                            </td>
                            <td className="py-2.5 px-3 font-mono">
                              {ot2 > 0 ? (
                                <span className="text-indigo-700 font-semibold">
                                  {ot2.toFixed(1)}h ({money(ot2Amt)})
                                </span>
                              ) : (
                                <span className="text-slate-400">0h</span>
                              )}
                            </td>
                            <td className="py-2.5 px-3 font-mono font-bold text-slate-900">
                              {noSalary ? noSalaryCell : money(gross)}
                              {noPlan && (
                                <span
                                  className="block font-sans text-3xs font-medium text-slate-500"
                                  title={NO_PLAN_EXPLANATION}
                                >
                                  {NO_PLAN_LINE}
                                </span>
                              )}
                            </td>
                            <td className="py-2.5 px-3 font-mono font-bold text-indigo-700">
                              {noSalary ? noSalaryCell : money(net)}
                            </td>
                            <td className="py-2.5 px-3 font-mono font-semibold text-slate-800">
                              {noSalary ? noSalaryCell : money(totalCost)}
                            </td>
                            <td className="py-2.5 px-4 text-right">
                              <button
                                onClick={() => setSelectedRecord(r)}
                                className="px-2.5 py-1 text-3xs font-semibold bg-indigo-50 text-indigo-600 rounded-lg hover:bg-indigo-100 transition"
                              >
                                Breakdown
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          ) : (
            <div className="bg-white p-12 text-center rounded-2xl border border-slate-200 text-slate-400 space-y-2">
              <Calendar className="w-8 h-8 mx-auto text-slate-300" />
              <p className="text-sm">No payroll runs found. Click "Generate Draft Run" to create the first monthly draft.</p>
            </div>
          )}
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 2: SALARY REVISIONS                                                   */}
      {/* ========================================================================= */}
      {activeTab === "REVISIONS" && (
        <div className="space-y-6">
          {/* Revisions Control Bar */}
          <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="flex items-center gap-4 flex-wrap">
              <div>
                <label className="text-3xs uppercase font-bold text-slate-400 block mb-1">Select Revision Code</label>
                <select
                  value={selectedRevisionCode}
                  onChange={(e) => setSelectedRevisionCode(e.target.value)}
                  className="px-3 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-lg font-bold text-slate-800 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                >
                  {revisions.map((rev) => (
                    <option key={rev.code} value={rev.code}>
                      {rev.code} ({rev.name}) - {rev.country}
                    </option>
                  ))}
                </select>
              </div>

              {selectedRevisionCode && (
                <div className="text-xs text-slate-500 space-y-0.5">
                  <span className="font-semibold text-slate-700 block">
                    Active Effective Date:{" "}
                    {revisions.find((r) => r.code === selectedRevisionCode)?.effective_from}
                  </span>
                  <span className="text-3xs">
                    {revisionsLoading ? "Loading lines..." : `${activeRevisionLines.length} configured staff grade pricing lines`}
                  </span>
                </div>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                onClick={handleExportRevisionTemplate}
                className="px-3 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl text-xs font-semibold flex items-center gap-1.5 transition"
                title="Export pre-filled sheet with target revision code"
              >
                <Download className="w-3.5 h-3.5" />
                Export Template
              </button>

              {isAdmin && (
                <button
                  onClick={() => {
                    setTargetRevisionInput(`${selectedRevisionCode || "REV-2026"}-V2`);
                    setDiffModalOpen(true);
                  }}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow-xs transition"
                >
                  <Upload className="w-3.5 h-3.5" />
                  Import Revision & Diff
                </button>
              )}
            </div>
          </div>

          {/* Revision Grade Lines Table */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
            <div className="p-4 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Grade Cost Pricing Lines ({selectedRevisionCode})
                </h3>
                <p className="text-3xs text-slate-500">
                  Defines planned hourly cost used to price labor budgets for worksites and tenders.
                </p>
              </div>

              <div className="flex items-center gap-1 text-3xs text-indigo-600 bg-indigo-50 px-2.5 py-1 rounded-lg">
                <Info className="w-3.5 h-3.5" />
                <span>Planned Cost = (Salary + Provisions + 5% OH) / 208h</span>
              </div>
            </div>

            <div className="fw-table-scroll fw-sticky-first">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50/70 border-b border-slate-200 text-3xs font-bold uppercase text-slate-500">
                    <th className="py-2.5 px-4">Grade Code</th>
                    <th className="py-2.5 px-3">Title / Group</th>
                    <th className="py-2.5 px-3">Basic Salary</th>
                    <th className="py-2.5 px-3">Allowances (Spec/OT/Bon)</th>
                    <th className="py-2.5 px-3">Provisions (Visa/Air/Med/Acc)</th>
                    <th className="py-2.5 px-4 font-bold text-indigo-900">Planned Hourly Cost</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {activeRevisionLines.map((line) => {
                    const revCurrency = currencyForCountry(
                      revisions.find((r) => r.code === selectedRevisionCode)?.country,
                    );
                    const totalAllowances =
                      Number(line.special_allowance || 0) +
                      Number(line.fixed_ot_amount || 0) +
                      Number(line.bonus || 0);
                    const totalProvisions =
                      Number(line.visa_provision || 0) +
                      Number(line.air_ticket_provision || 0) +
                      Number(line.uniform_provision || 0) +
                      Number(line.medical_provision || 0) +
                      Number(line.accommodation_provision || 0);
                    return (
                      <tr key={line.grade_code} className="hover:bg-slate-50/60 transition">
                        <td className="py-2.5 px-4 font-mono font-bold text-slate-900">
                          {line.display_grade_code || line.grade_code}
                        </td>
                        <td className="py-2.5 px-3 text-slate-700">
                          {line.grade_group_title || "--"}
                        </td>
                        <td className="py-2.5 px-3 font-mono font-semibold text-slate-800">
                          {formatMoney(line.basic_salary, revCurrency)}
                        </td>
                        <td className="py-2.5 px-3 font-mono text-slate-600">
                          {formatMoney(totalAllowances, revCurrency)}
                        </td>
                        <td className="py-2.5 px-3 font-mono text-slate-600">
                          {formatMoney(totalProvisions, revCurrency)}
                        </td>
                        <td className="py-2.5 px-4 font-mono font-extrabold text-indigo-700 bg-indigo-50/30">
                          {formatMoney(line.planned_hourly_cost, revCurrency)} / hr
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 3: JOB BUDGET VS ACTUAL                                               */}
      {/* ========================================================================= */}
      {activeTab === "BUDGET" && (
        <div className="space-y-6">
          {/* Important Notice Banner: Provision Basis Difference */}
          <div className="bg-amber-50/80 border border-amber-300 rounded-2xl p-4 flex items-start gap-3 shadow-2xs">
            <Info className="w-5 h-5 text-amber-700 shrink-0 mt-0.5" />
            <div className="text-xs space-y-1">
              <span className="font-bold text-amber-900 block">
                Commercial Budget vs Actual Cost Basis Distinction
              </span>
              <p className="text-amber-800 leading-relaxed text-3xs">
                <strong>Planned Job Budgets</strong> use static commercial provisions explicitly specified in the active{" "}
                <em>Salary Revision</em> file for tender pricing. In contrast, <strong>Actual Allocated Costs</strong> use
                dynamic statutory employer provisions (gratuity accrual, leave salary, and company provisions) derived from live
                company settings and attendance records.
              </p>
            </div>
          </div>

          {/* Filter Bar */}
          <div className="bg-white p-4 rounded-xl border border-slate-200 flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <label className="text-3xs uppercase font-bold text-slate-400">Country:</label>
              <select
                value={countryBudgetFilter}
                onChange={(e) => setCountryBudgetFilter(e.target.value)}
                className="px-3 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-lg font-bold text-slate-700 focus:outline-none"
              >
                {activeCountries().map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.name} ({c.code})
                  </option>
                ))}
              </select>
              <DatePicker
                label="From"
                value={budgetFrom}
                onChange={(iso) => setBudgetFrom(iso)}
                size="lg"
              />
              <DatePicker
                label="To"
                value={budgetTo}
                onChange={(iso) => setBudgetTo(iso)}
                size="lg"
              />
              {(budgetFrom || budgetTo) && (
                <button
                  type="button"
                  onClick={() => {
                    setBudgetFrom("");
                    setBudgetTo("");
                  }}
                  className="text-3xs text-indigo-600 hover:underline"
                >
                  Contract years
                </button>
              )}
            </div>

            <button
              onClick={fetchBudgetVsActual}
              className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-500 transition"
              title="Refresh Budgets"
            >
              <RefreshCw className={`w-4 h-4 ${budgetLoading ? "animate-spin text-indigo-600" : ""}`} />
            </button>
          </div>

          {/* Worksites Budget Table (DEC-59: planned vs actual for the period) */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
            <div className="p-4 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Worksite planned vs actual (hours and cost)</h3>
                <p className="text-3xs text-slate-500">
                  Planned: job items pro-rated by day inside the item and contract dates, priced with the
                  revision line (salary, revision provisions, gratuity, leave salary, HR overhead). Actual:
                  approved attendance hours and approved payroll allocations. Default period: each
                  worksite's current contract year. Open a worksite for the per-item and monthly view.
                </p>
              </div>
            </div>

            <div className="fw-table-scroll fw-sticky-first">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50/70 border-b border-slate-200 text-3xs font-bold uppercase text-slate-500">
                    <th className="py-2.5 px-4">Worksite</th>
                    <th className="py-2.5 px-3">Revision</th>
                    <th className="py-2.5 px-3">Period</th>
                    <th className="py-2.5 px-3 text-right">Planned h</th>
                    <th className="py-2.5 px-3 text-right">Actual h</th>
                    <th className="py-2.5 px-3 text-right">Diff h</th>
                    <th className="py-2.5 px-3 text-right">Planned cost</th>
                    <th className="py-2.5 px-3 text-right">Actual cost</th>
                    <th className="py-2.5 px-4 text-right">Diff cost</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {budgetItems.map((item) => (
                    <tr key={item.worksite_id} className="hover:bg-slate-50/60 transition align-top">
                      <td className="py-2.5 px-4">
                        <span className="font-bold text-slate-900 block">{item.job_name}</span>
                        <span className="text-3xs font-mono text-slate-500">{item.job_number}</span>
                        {item.is_custom_budget_override && (
                          <span className="inline-block mt-0.5 px-1.5 py-0.2 bg-amber-100 text-amber-800 rounded text-3xs font-semibold">
                            Manual annual budget {fmtMoney(item.manual_budget_override, currencyForCountry(item.country))}
                          </span>
                        )}
                        {(item.warnings || []).map((w, i) => (
                          <span
                            key={`${w.code}-${w.sub_item_code ?? w.grade_code ?? i}`}
                            title={w.message}
                            className={`block mt-0.5 px-1.5 py-0.5 rounded text-3xs font-semibold border ${
                              w.code === "MISSING_GRADE_RATE"
                                ? "bg-rose-50 text-rose-700 border-rose-200"
                                : "bg-amber-50 text-amber-800 border-amber-200"
                            }`}
                          >
                            {w.code === "MISSING_GRADE_RATE"
                              ? `Item ${w.sub_item_code || "?"}: no rate for grade ${w.grade_code || "(blank)"}${
                                  w.annual_hours ? ` (${fmtHours(w.annual_hours)} not in budget)` : ""
                                }`
                              : w.message}
                          </span>
                        ))}
                      </td>

                      {/* Revision Code Binding Dropdown */}
                      <td className="py-2.5 px-3">
                        {isAdmin ? (
                          <select
                            value={item.assigned_revision_code || ""}
                            onChange={(e) => handleUpdateWorksiteRevision(item.worksite_id, e.target.value)}
                            disabled={updatingWorksiteRevId === item.worksite_id}
                            className="px-2 py-1 bg-slate-50 border border-slate-200 rounded text-xs font-mono font-semibold text-slate-800 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50"
                          >
                            <option value="">Default (Active Country Rev)</option>
                            {revisions.map((rev) => (
                              <option key={rev.code} value={rev.code}>
                                {rev.code}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <span className="font-mono font-semibold text-slate-700">
                            {item.assigned_revision_code || "Default"}
                          </span>
                        )}
                      </td>

                      <td className="py-2.5 px-3 text-3xs text-slate-600 whitespace-nowrap">
                        {item.period_from} – {item.period_to}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono">{fmtHours(item.planned_hours)}</td>
                      <td className="py-2.5 px-3 text-right font-mono">
                        {fmtHours(item.actual_hours)}
                        {Number(item.unplanned_hours || 0) > 0 && (
                          <span className="block text-3xs text-slate-400">
                            incl. {fmtHours(item.unplanned_hours)} unscheduled
                          </span>
                        )}
                      </td>
                      <td className={`py-2.5 px-3 text-right font-mono ${diffClass(item.hours_diff)}`}>
                        {fmtDiff(item.hours_diff, (n) => n.toLocaleString(undefined, { maximumFractionDigits: 1 }))}
                        <span className="block text-3xs">{fmtPct(item.hours_diff_pct)}</span>
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono">{fmtMoney(item.planned_cost, currencyForCountry(item.country))}</td>
                      <td className="py-2.5 px-3 text-right font-mono font-bold text-indigo-700">
                        {fmtMoney(item.actual_cost, currencyForCountry(item.country))}
                        {Number(item.supervision_cost ?? 0) > 0 && (
                          <span className="block text-3xs font-normal text-slate-500">
                            incl. supervision {fmtMoney(item.supervision_cost ?? null, currencyForCountry(item.country))}
                            {Number(item.unbudgeted_supervision_cost ?? 0) > 0 &&
                              ` (${fmtMoney(item.unbudgeted_supervision_cost ?? null, currencyForCountry(item.country))} unbudgeted)`}
                          </span>
                        )}
                      </td>
                      <td className={`py-2.5 px-4 text-right font-mono ${diffClass(item.cost_diff)}`}>
                        {fmtDiff(item.cost_diff, (n) => formatMoney(n, currencyForCountry(item.country)))}
                        <span className="block text-3xs">{fmtPct(item.cost_diff_pct)}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 1: WORKER RECORD DETAIL DRAWER                                      */}
      {/* ========================================================================= */}
      {selectedRecord && (
        <Modal
          open
          onClose={() => setSelectedRecord(null)}
          size="lg"
          title={<span className="inline-flex items-center gap-2">{selectedRecord.employee_name}</span>}
          description={<>{selectedRecord.employee_tally_id || selectedRecord.tally_id || "—"} • {selectedRecord.employee_role || selectedRecord.role || "WORKER"}</>}
        >
          <div className="p-6 space-y-6 text-xs">
            {/* Employee Earnings & Deductions */}
            <div className="space-y-3">
              <h4 className="text-xs font-bold uppercase text-slate-400 tracking-wider">
                Employee Monthly Earnings
              </h4>

              <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100 space-y-2">
                <div className="flex justify-between">
                  <span className="text-slate-600">Basic Salary:</span>
                  <span className="font-mono font-bold">{money(selectedRecord.basic_salary)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600">Special Allowance:</span>
                  <span className="font-mono">{money(selectedRecord.special_allowance)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600">Fixed Overtime:</span>
                  <span className="font-mono">{money(selectedRecord.fixed_ot_amount)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600">Bonus:</span>
                  <span className="font-mono">{money(selectedRecord.bonus)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600">Telephone Allowance:</span>
                  <span className="font-mono">{money(selectedRecord.telephone_allowance)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600">Housing / Transport Allowance:</span>
                  <span className="font-mono">{money(selectedRecord.housing_transport_allowance)}</span>
                </div>
                {isProrated(selectedRecord) && (
                  <div className="flex justify-between border-t border-slate-200 pt-1 text-slate-600">
                    <span>
                      Prorated: {selectedRecord.snapshot.employment.days_employed} of{" "}
                      {selectedRecord.snapshot.employment.days_in_month} days (
                      {selectedRecord.snapshot.employment.employed_from} to {selectedRecord.snapshot.employment.employed_to}):
                    </span>
                    <span className="font-mono">
                      {money(selectedRecord.snapshot.salary?.salary_portion_full_month)} ×{" "}
                      {selectedRecord.snapshot.employment.days_employed}/{selectedRecord.snapshot.employment.days_in_month}
                    </span>
                  </div>
                )}
                <div className="flex justify-between border-t border-slate-200 pt-1 font-bold text-slate-900">
                  <span>Base Salary Portion:</span>
                  <span className="font-mono">{money(selectedRecord.salary_portion)}</span>
                </div>
                {isProrated(selectedRecord) && (
                  <p className="text-3xs text-slate-500">
                    The allowances above are monthly amounts. A joiner or leaver is paid for the calendar days employed,
                    from the join date up to the last working day; the employer provisions below are prorated the same
                    way (DEC-90).
                  </p>
                )}
              </div>

              {/* Overtime Breakdown */}
              <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100 space-y-2">
                <div className="flex justify-between text-slate-600">
                  <span>OT1 (Normal Hours &gt; Std):</span>
                  <span className="font-mono">
                    {Number(selectedRecord.ot1_hours || 0).toFixed(1)}h × {money(selectedRecord.ot1_rate)} ={" "}
                    <strong className="text-slate-900">{money(selectedRecord.ot1_amount)}</strong>
                  </span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>OT2 (Holiday & Weekly Off):</span>
                  <span className="font-mono">
                    {Number(selectedRecord.ot2_hours || 0).toFixed(1)}h × {money(selectedRecord.ot2_rate)} ={" "}
                    <strong className="text-slate-900">{money(selectedRecord.ot2_amount)}</strong>
                  </span>
                </div>
                <div className="flex justify-between border-t border-slate-200 pt-1 font-bold text-slate-900">
                  <span>Gross Pay:</span>
                  <span className="font-mono">{money(selectedRecord.gross_pay)}</span>
                </div>
                {hasNoScheduledWork(selectedRecord) && (
                  <p className="text-3xs text-slate-500">{NO_PLAN_EXPLANATION}</p>
                )}
              </div>

              {/* Missed Hours Deductions */}
              <div className="bg-rose-50/60 p-3.5 rounded-xl border border-rose-100 space-y-1.5 text-rose-900">
                <div className="flex justify-between">
                  <span>Missed Hours ({Number(selectedRecord.missed_hours || 0).toFixed(1)}h @ Basic/208):</span>
                  <span className="font-mono font-bold">
                    {money(-Number(selectedRecord.missed_hours_deduction || 0) || 0) /* "|| 0": no "-0.00" */}
                  </span>
                </div>
                {Number(selectedRecord.snapshot?.shortfall_minutes_pending || 0) > 0 && (
                  <p className="text-3xs text-rose-800">
                    Pending review, not deducted:{" "}
                    {(Number(selectedRecord.snapshot.shortfall_minutes_pending) / 60).toFixed(2)}h of short days.
                    Deducted only once those days are approved (DEC-85).
                  </p>
                )}
                {Number(selectedRecord.snapshot?.shortfall_minutes_in_overtime_hours || 0) > 0 && (
                  <p className="text-3xs text-rose-800">
                    Not deducted:{" "}
                    {(Number(selectedRecord.snapshot.shortfall_minutes_in_overtime_hours) / 60).toFixed(2)}h short
                    in overtime hours (beyond the standard day, or on a holiday or weekly off). Missed overtime is not
                    paid, but it is never deducted.
                  </p>
                )}
                <div className="flex justify-between border-t border-rose-200/60 pt-1 font-bold text-sm text-indigo-900">
                  <span>Final Net Pay:</span>
                  <span className="font-mono">{money(selectedRecord.net_pay)}</span>
                </div>
              </div>
            </div>

            {/* Employer Statutory Provisions & Staff Cost */}
            <div className="space-y-3">
              {selectedRecord.missing_salary_structure && (
                <div className="bg-amber-50 border border-amber-200 rounded-xl p-3 text-xs text-amber-900">
                  Missing salary structure: no pay or employer cost is calculated, and this person is left out
                  of the run's totals until a salary exists and the draft is recalculated.
                </div>
              )}
              <h4 className="text-xs font-bold uppercase text-slate-400 tracking-wider">
                Employer Provisions & Total Staff Cost
              </h4>

              <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100 space-y-2">
                <div className="flex justify-between text-slate-600">
                  <span>Gratuity Provision (basic / 365 × 30):</span>
                  <span className="font-mono font-semibold">
                    {money(selectedRecord.gratuity_provision)}
                  </span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>Leave Salary Provision (basic / 12):</span>
                  <span className="font-mono font-semibold">
                    {money(selectedRecord.leave_salary_provision)}
                  </span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>Company Provisions (5 Items):</span>
                  <span className="font-mono font-semibold">
                    {money(selectedRecord.company_provisions_total)}
                  </span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>HR Overhead (5% of Subtotal):</span>
                  <span className="font-mono font-semibold">
                    {money(selectedRecord.hr_overhead_amount)}
                  </span>
                </div>
                <div className="flex justify-between border-t border-slate-200 pt-1 font-bold text-sm text-indigo-950">
                  <span>Final Total Staff Cost:</span>
                  <span className="font-mono">{money(selectedRecord.final_total_staff_cost)}</span>
                </div>
              </div>
            </div>
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* MODAL 2: GENERATE DRAFT PAYROLL                                           */}
      {/* ========================================================================= */}
      {generateModalOpen && (
        <Modal
          open
          onClose={() => setGenerateModalOpen(false)}
          size="md"
          title="Generate Monthly Payroll Draft"
          footer={
            <div className="flex w-full flex-wrap items-center justify-end gap-2">
              <button
                  onClick={() => setGenerateModalOpen(false)}
                  className="px-4 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl text-xs font-semibold"
                >
                  Cancel
                </button>
                <button
                  onClick={handleGenerateDraft}
                  disabled={
                    generating ||
                    draftJobActive ||
                    genMonthState.kind === "APPROVED" ||
                    genMonthState.kind === "OVERLAP"
                  }
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-bold disabled:opacity-50"
                >
                  {generating ? "Starting..." : "Generate Draft"}
                </button>
            </div>
          }
        >
          <div className="space-y-3 text-xs">
            <div>
              <label className="text-slate-700 font-semibold block mb-1">Country</label>
              <select
                value={genCountry}
                onChange={(e) => setGenCountry(e.target.value)}
                className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg font-bold"
              >
                {activeCountries().map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.name} ({c.code})
                  </option>
                ))}
              </select>
            </div>

            <MonthPicker value={genMonth} onChange={setGenMonth} monthLabel="Payroll month" />
            <p className="text-slate-500">
              Period: <span className="font-mono">{dates.monthPeriod(genMonth).start}</span> to{" "}
              <span className="font-mono">{dates.monthPeriod(genMonth).end}</span>. A payroll run always covers one whole
              calendar month of one country.
            </p>
            {genMonthState.kind === "DRAFT" && (
              <p className="p-2.5 rounded-lg bg-amber-50 border border-amber-200 text-amber-800">
                Draft Run #{genMonthState.runNo} exists for this month: generating re-runs it (it is replaced).
              </p>
            )}
            {genMonthState.kind === "APPROVED" && (
              <p className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800">
                Run #{genMonthState.runNo} for this month is approved and final: no second run can be made.
              </p>
            )}
            {genMonthState.kind === "OVERLAP" && (
              <p className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800">
                Run #{genMonthState.runNo} ({genMonthState.period}, {genMonthState.status}) covers part of this month.
                {genMonthState.status === "DRAFT" ? " Cancel that draft first." : ""}
              </p>
            )}

            <div>
              <label className="text-slate-700 font-semibold block mb-1">Notes / Description (Optional)</label>
              <input
                type="text"
                placeholder="e.g. October 2026 Regular Payroll"
                value={genNotes}
                onChange={(e) => setGenNotes(e.target.value)}
                className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>

            <label className="flex items-start gap-2.5 p-3 rounded-lg bg-teal-50/70 border border-teal-200 cursor-pointer">
              <input
                type="checkbox"
                checked={genTreatLeavesAsPaid}
                onChange={(e) => setGenTreatLeavesAsPaid(e.target.checked)}
                className="mt-0.5 rounded text-teal-600 focus:ring-teal-500 h-4 w-4"
              />
              <div className="space-y-0.5">
                <span className="font-semibold text-teal-900 block">
                  Treat all approved leaves as paid (no leave deduction)
                </span>
                <span className="text-[11px] text-teal-800/80 block leading-snug">
                  By default, Annual &amp; Sick leaves are paid while Unpaid, Emergency &amp; Other leaves are deducted. Enable this option to pay all approved leave hours in this payroll run.
                </span>
              </div>
            </label>
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* MODAL 3: APPROVE PAYROLL CONFIRMATION                                     */}
      {/* ========================================================================= */}
      {approveModalOpen && (
        <Modal
          open
          onClose={() => {
            setApproveModalOpen(false);
            setApproveTyped("");
          }}
          size="md"
          title="Approve & Lock Payroll Run"
        >
          <div className="space-y-4">
            <div className="bg-amber-50 p-3.5 rounded-xl border border-amber-200 text-xs text-amber-900 space-y-1.5">
              <span className="font-bold block">Important Notice:</span>
              <p className="text-3xs leading-relaxed">
                Approving will freeze this payroll run as an immutable audit snapshot. All worker attendance records
                for this period will be <strong>locked</strong> against automatic recomputation.
              </p>
            </div>

            <div className="text-xs space-y-1">
              <label className="text-slate-700 font-semibold block">Approval Notes (Optional)</label>
              <textarea
                rows={2}
                placeholder="e.g. Reviewed and verified against operations and timecards"
                value={approveNotes}
                onChange={(e) => setApproveNotes(e.target.value)}
                className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-xs"
              />
            </div>

            <TextField
              label={
                <>
                  Type <span className="font-mono font-semibold">APPROVE</span> to confirm
                </>
              }
              placeholder="Type APPROVE"
              autoComplete="off"
              value={approveTyped}
              onChange={(e) => setApproveTyped(e.target.value)}
            />

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                onClick={() => {
                  setApproveModalOpen(false);
                  setApproveTyped("");
                }}
                className="px-4 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl text-xs font-semibold"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  setApproveTyped("");
                  void handleApproveRun();
                }}
                disabled={approving || approveTyped.trim() !== "APPROVE"}
                className="px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold disabled:opacity-50"
              >
                {approving ? "Freezing..." : "Confirm Approval"}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* MODAL 4: SALARY REVISION EXCEL IMPORT & SIDE-BY-SIDE DIFF                 */}
      {/* ========================================================================= */}
      {diffModalOpen && (
        <Modal
          open
          onClose={() => setDiffModalOpen(false)}
          size="xl"
          title={<span className="inline-flex items-center gap-2"><FileSpreadsheet className="w-5 h-5 text-emerald-600" /> Import Revision from Excel (.xlsx) & Side-by-Side Diff</span>}
          description={<>Upload your edited Excel spreadsheet. The system parses all grade lines, diffs against base revision{" "}
                  <strong className="text-indigo-600 font-mono">{selectedRevisionCode}</strong>, and lets you review & edit before confirming.</>}
          footer={
            <div className="flex w-full flex-wrap items-center justify-between gap-2">
              <button
                  onClick={() => setDiffModalOpen(false)}
                  className="px-4 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl text-xs font-semibold"
                >
                  Cancel
                </button>
  
                <div className="flex items-center gap-2">
                  {previewLines.length > 0 && (
                    <button
                      onClick={handleSaveImportedRevision}
                      disabled={diffLoading}
                      className="px-5 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold disabled:opacity-50 flex items-center gap-1.5 shadow-xs transition"
                    >
                      <CheckCircle2 className="w-4 h-4" />
                      {diffLoading ? "Saving..." : `Confirm & Save ${targetRevisionInput || "Revision"}`}
                    </button>
                  )}
                </div>
            </div>
          }
        >
          <div className="space-y-4 text-xs pr-1">
            {/* Revision Metadata Fields */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 bg-slate-50/70 p-3.5 rounded-xl border border-slate-200">
              <div>
                <label className="text-3xs uppercase font-bold text-slate-500 block mb-1">Target Revision Code *</label>
                <input
                  type="text"
                  value={targetRevisionInput}
                  onChange={(e) => setTargetRevisionInput(e.target.value)}
                  placeholder="e.g. REV-2026-V2"
                  className="w-full px-3 py-1.5 bg-white border border-slate-200 rounded-lg font-mono font-bold text-slate-900 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                />
              </div>
              <div>
                <label className="text-3xs uppercase font-bold text-slate-500 block mb-1">Revision Name</label>
                <input
                  type="text"
                  value={targetRevisionName}
                  onChange={(e) => setTargetRevisionName(e.target.value)}
                  placeholder={`Revision ${targetRevisionInput || "2026"}`}
                  className="w-full px-3 py-1.5 bg-white border border-slate-200 rounded-lg text-slate-900 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                />
              </div>
              <div>
                <DatePicker
                  label="Effective From Date"
                  value={targetEffectiveDate}
                  onChange={(iso) => setTargetEffectiveDate(iso)}
                  size="lg"
                />
              </div>
            </div>

            {/* File Upload Zone */}
            <div className="border-2 border-dashed border-slate-200 hover:border-indigo-400 bg-slate-50/50 hover:bg-indigo-50/20 rounded-xl p-5 text-center transition">
              <input
                type="file"
                id="excel-file-input"
                accept=".xlsx, .xls, .csv"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    setUploadFile(file);
                    handleFileUploadAndPreview(file);
                  }
                }}
              />
              <label htmlFor="excel-file-input" className="cursor-pointer block space-y-2">
                <div className="w-10 h-10 mx-auto rounded-full bg-emerald-50 text-emerald-600 flex items-center justify-center">
                  <Upload className="w-5 h-5" />
                </div>
                <div>
                  <span className="font-bold text-indigo-600 hover:underline">Click to browse</span> or drag and drop your Excel template (.xlsx, .xls, .csv)
                </div>
                <p className="text-3xs text-slate-400">
                  Use the template exported from the active revision. The system reads Grade Code, Basic Salary, Allowances, and Provisions.
                </p>
              </label>

              {uploadFile && (
                <div className="mt-3 inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-white border border-slate-200 shadow-xs font-mono text-xs">
                  <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
                  <span className="font-bold text-slate-800">{uploadFile.name}</span>
                  <span className="text-3xs text-slate-400">({(uploadFile.size / 1024).toFixed(1)} KB)</span>
                  <button
                    type="button"
                    onClick={() => handleFileUploadAndPreview()}
                    disabled={diffLoading}
                    className="ml-2 px-2.5 py-1 bg-indigo-600 hover:bg-indigo-700 text-white rounded text-3xs font-bold disabled:opacity-50"
                  >
                    {diffLoading ? "Analyzing..." : "Re-Analyze Diff"}
                  </button>
                </div>
              )}
            </div>

            {/* Side-by-Side Diff Section */}
            {diffResult && (
              <div className="space-y-4">
                {/* Summary Chips */}
                <div className="flex items-center gap-3 flex-wrap">
                  <div className="px-3 py-1.5 rounded-lg bg-slate-100 text-slate-700 text-xs font-medium">
                    Base Revision: <strong className="font-mono text-slate-900">{diffResult.base_revision_code || "None"}</strong>
                  </div>
                  <div className="px-3 py-1.5 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200 text-xs font-semibold flex items-center gap-1.5">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>{diffResult.new_grades_count} New Grade(s)</span>
                  </div>
                  <div className="px-3 py-1.5 rounded-lg bg-amber-50 text-amber-700 border border-amber-200 text-xs font-semibold flex items-center gap-1.5">
                    <Info className="w-3.5 h-3.5" />
                    <span>{diffResult.updated_grades_count} Updated Grade(s)</span>
                  </div>
                  <div className="px-3 py-1.5 rounded-lg bg-slate-100 text-slate-600 text-xs">
                    <span>{diffResult.unchanged_grades_count} Unchanged</span>
                  </div>
                </div>

                {/* Changes Diff List (Red -> Green) */}
                {diffResult.diffs && diffResult.diffs.some((d: any) => d.is_changed) && (
                  <div className="border border-slate-200 rounded-xl overflow-hidden">
                    <div className="bg-slate-50 px-3 py-2 border-b border-slate-200 font-bold text-3xs uppercase text-slate-600 flex justify-between">
                      <span>Side-by-Side Field Changes (Old vs New)</span>
                      <span className="text-slate-400">Red: Previous Value → Green: Imported Value</span>
                    </div>
                    <div className="max-h-48 overflow-y-auto divide-y divide-slate-100 text-3xs">
                      {diffResult.diffs
                        .filter((d: any) => d.is_changed)
                        .map((d: any, idx: number) => (
                          <div key={idx} className="p-2.5 flex items-center justify-between hover:bg-slate-50/50">
                            <div className="flex items-center gap-2">
                              <span className="font-mono font-bold text-slate-900 bg-slate-100 px-1.5 py-0.5 rounded">
                                {d.grade_code}
                              </span>
                              <span className="text-slate-600 font-medium">{d.field_name}:</span>
                            </div>
                            <div className="flex items-center gap-2 font-mono">
                              <span className="bg-rose-50 text-rose-700 border border-rose-200 px-2 py-0.5 rounded line-through">
                                {d.old_value !== null ? Number(d.old_value).toFixed(2) : "None"}
                              </span>
                              <ArrowRight className="w-3 h-3 text-slate-400" />
                              <span className="bg-emerald-50 text-emerald-700 border border-emerald-200 px-2 py-0.5 rounded font-bold">
                                {d.new_value !== null ? Number(d.new_value).toFixed(2) : "0.00"}
                              </span>
                            </div>
                          </div>
                        ))}
                    </div>
                  </div>
                )}

                {/* Editable Preview Table */}
                <div className="border border-slate-200 rounded-xl overflow-hidden">
                  <div className="bg-slate-50 px-3 py-2 border-b border-slate-200 font-bold text-3xs uppercase text-slate-600 flex justify-between">
                    <span>Editable Grade Lines Preview ({previewLines.length} lines)</span>
                    <span className="text-indigo-600 font-normal">You can tweak numbers before saving</span>
                  </div>
                  <div className="max-h-60 overflow-y-auto">
                    <table className="w-full text-left border-collapse text-3xs">
                      <thead>
                        <tr className="bg-slate-100/70 border-b border-slate-200 font-semibold text-slate-600">
                          <th className="py-2 px-3">Grade</th>
                          <th className="py-2 px-3">Title</th>
                          <th className="py-2 px-2">Basic</th>
                          <th className="py-2 px-2">Special</th>
                          <th className="py-2 px-2">Fixed OT</th>
                          <th className="py-2 px-2">Bonus</th>
                          <th className="py-2 px-2">Visa</th>
                          <th className="py-2 px-2">Air Tkt</th>
                          <th className="py-2 px-2">Uniform</th>
                          <th className="py-2 px-2">Medical</th>
                          <th className="py-2 px-2">Accomm</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 font-mono">
                        {previewLines.map((line: any, idx: number) => (
                          <tr key={idx} className="hover:bg-slate-50/60">
                            <td className="py-1.5 px-3 font-bold text-slate-900">{line.grade_code}</td>
                            <td className="py-1.5 px-3 font-sans text-slate-600">{line.grade_group_title || "—"}</td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.basic_salary}
                                onChange={(e) => handleLineValueChange(idx, "basic_salary", parseFloat(e.target.value) || 0)}
                                className="w-16 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right font-bold text-slate-900 focus:bg-white"
                              />
                            </td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.special_allowance}
                                onChange={(e) => handleLineValueChange(idx, "special_allowance", parseFloat(e.target.value) || 0)}
                                className="w-16 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right text-slate-700 focus:bg-white"
                              />
                            </td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.fixed_ot_amount}
                                onChange={(e) => handleLineValueChange(idx, "fixed_ot_amount", parseFloat(e.target.value) || 0)}
                                className="w-16 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right text-slate-700 focus:bg-white"
                              />
                            </td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.bonus}
                                onChange={(e) => handleLineValueChange(idx, "bonus", parseFloat(e.target.value) || 0)}
                                className="w-14 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right text-slate-700 focus:bg-white"
                              />
                            </td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.visa_provision}
                                onChange={(e) => handleLineValueChange(idx, "visa_provision", parseFloat(e.target.value) || 0)}
                                className="w-14 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right text-slate-700 focus:bg-white"
                              />
                            </td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.air_ticket_provision}
                                onChange={(e) => handleLineValueChange(idx, "air_ticket_provision", parseFloat(e.target.value) || 0)}
                                className="w-14 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right text-slate-700 focus:bg-white"
                              />
                            </td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.uniform_provision}
                                onChange={(e) => handleLineValueChange(idx, "uniform_provision", parseFloat(e.target.value) || 0)}
                                className="w-14 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right text-slate-700 focus:bg-white"
                              />
                            </td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.medical_provision}
                                onChange={(e) => handleLineValueChange(idx, "medical_provision", parseFloat(e.target.value) || 0)}
                                className="w-14 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right text-slate-700 focus:bg-white"
                              />
                            </td>
                            <td className="py-1 px-1">
                              <input
                                type="number"
                                step="0.01"
                                value={line.accommodation_provision}
                                onChange={(e) => handleLineValueChange(idx, "accommodation_provision", parseFloat(e.target.value) || 0)}
                                className="w-16 px-1.5 py-0.5 bg-slate-50 border border-slate-200 rounded text-right text-slate-700 focus:bg-white"
                              />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            )}
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* MODAL 5: INFORMATIVE FORMULA GUIDE MODAL                                  */}
      {/* ========================================================================= */}
      {formulaModalOpen && (
        <Modal
          open
          onClose={() => setFormulaModalOpen(false)}
          size="lg"
          title="Payroll Rules & Cost Allocation Formula Guide"
          footer={
            <div className="flex w-full flex-wrap items-center justify-end gap-2">
              <button
                  onClick={() => setFormulaModalOpen(false)}
                  className="px-4 py-2 bg-indigo-600 text-white rounded-xl text-xs font-bold hover:bg-indigo-700"
                >
                  Close Guide
                </button>
            </div>
          }
        >
          <div className="space-y-4 text-xs leading-relaxed text-slate-700">
            <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100 space-y-1.5">
              <h4 className="font-bold text-indigo-900 text-xs">1. Overtime Calculation Basis</h4>
              <p className="text-3xs text-slate-600">
                Under UAE / GCC labor standards, the standard monthly working hour divisor is <strong>208 hours</strong>{" "}
                (calculated as 26 working days × 8 standard hours).
              </p>
              <div className="font-mono text-3xs bg-white p-2 rounded border border-slate-200 space-y-0.5">
                <div><strong>OT1 Rate (Normal Days Beyond Std):</strong> (Basic Salary / 208) × 1.25</div>
                <div><strong>OT2 Rate (Public Holidays & Weekly Off):</strong> (Basic Salary / 208) × 1.50</div>
              </div>
              <p className="text-3xs text-slate-500">
                <em>Benchmark:</em> Basic of AED 1,100 yields an OT1 rate of AED 6.61/hr and OT2 rate of AED 7.93/hr.
              </p>
            </div>

            <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100 space-y-1.5">
              <h4 className="font-bold text-indigo-900 text-xs">2. Missed Hours & Leave Deductions</h4>
              <p className="text-3xs text-slate-600">
                Workers are paid standard monthly salary portions. Missed hours (unpaid leave hours + shortfalls) are deducted
                proportionately from pay using the formula below. A day's shortfall counts only once that day is approved
                (DEC-85): beyond the grace, in whole 15-minute blocks (DEC-75). Only hours short of the standard day
                count: hours beyond it are overtime, never deducted (DEC-88), and public holidays and weekly offs are paid
                days off, never deducted whether worked or not (DEC-89).
              </p>
              <div className="font-mono text-3xs bg-white p-2 rounded border border-slate-200">
                Deduction = Missed Hours × (Basic Salary / 208)
              </div>
              <p className="text-3xs text-slate-500">
                Approved paid leaves (Annual, Sick) incur 0 deduction.
              </p>
            </div>

            <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100 space-y-1.5">
              <h4 className="font-bold text-indigo-900 text-xs">3. Employer Statutory Provisions & HR Overhead</h4>
              <p className="text-3xs text-slate-600">
                Employer staff cost calculation includes statutory end-of-service gratuity and leave salary accruals:
              </p>
              <div className="font-mono text-3xs bg-white p-2 rounded border border-slate-200 space-y-0.5">
                <div><strong>Gratuity Provision:</strong> Basic Salary / 365 × 30</div>
                <div><strong>Leave Salary Provision:</strong> Basic Salary / 12</div>
                <div><strong>5 Company Provisions:</strong> Visa, Air Ticket, Uniform, Medical, Accommodation</div>
                <div><strong>HR Overhead:</strong> 5% added to Total Staff Cost for the final figure.</div>
              </div>
            </div>

            <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-100 space-y-1.5">
              <h4 className="font-bold text-indigo-900 text-xs">4. Job Budget Provision Basis Distinction</h4>
              <p className="text-3xs text-slate-600">
                <strong>Planned Job Budgets</strong> use static commercial provisions explicitly specified in the active{" "}
                <em>Salary Revision</em> file for tender pricing. In contrast, <strong>Actual Allocated Costs</strong> use
                dynamic statutory employer provisions derived from live company settings and attendance records.
              </p>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
};
