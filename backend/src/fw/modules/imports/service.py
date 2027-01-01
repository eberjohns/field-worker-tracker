"""Service implementing the full bulk import pipeline.

Per docs/11-import-pipeline.md and DEC-51:
- Parse sheets by header row 4, data from row 5, skip '#' / 'EXAMPLE' in col A.
- Normalize strings, grade suffixes, SGD aliases.
- Cell rules: blank keeps, '_' clears optional (refused on required).
- Row-level diff tracking: old -> new per field.
- Atomic commit in one transaction for Phase 03 sheets in order.
- Safe rollback check.
"""

import hashlib
import io
import json
from collections import defaultdict
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import openpyxl
from geoalchemy2.shape import to_shape
from openpyxl.styles import Font, PatternFill
from shapely.geometry import shape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import site_today
from fw.core.config import get_settings
from fw.core.errors import AppError
from fw.core.events import HolidayChanged, TimeRuleChanged, event_bus
from fw.modules.audit import AuditService
from fw.modules.identity import get_default_password
from fw.modules.imports.models import ImportBatch, ImportRow
from fw.modules.imports.registry import SHEET_REGISTRY
from fw.modules.imports.schemas import (
    ImportCommitResponse,
    ImportCountryCorrection,
    ImportPreviewResponse,
    ImportRollbackResponse,
    ImportRowRead,
)
from fw.modules.jobs import JobItem, JobsService, Worksite, WorksiteSupervisor
from fw.modules.lookups import LookupService
from fw.modules.notifications import NotificationService
from fw.modules.org import (
    Accommodation,
    Employee,
    EmployeeDocument,
    EmployeeReportingLine,
    Group,
    OrgService,
    Zone,
    create_accounts_on_default,
    on_default_count,
)
from fw.modules.payroll import (
    EmployeeSalary,
    PayrollSalaryService,
    PayrollService,
    SalaryRevision,
    SalaryRevisionLine,
    correct_country,
    country_correction_blockers,
    draft_label,
)
from fw.modules.payroll.locks import locked_attendance_dates
from fw.modules.payroll.schemas import EmployeeSalaryCreate
from fw.modules.scheduling import LeaveRequest
from fw.modules.scheduling.events import LeaveApprovedEvent
from fw.modules.scheduling.materialise import RosterMaterialiser
from fw.modules.settings import (
    CompanySettingValue,
    PublicHoliday,
    SettingsService,
    TimeRule,
    outside_locations_allowed,
)
from fw.rules.accommodation import (
    ACCOMMODATION_CHOICE_REQUIRED,
    SELF_ACCOMMODATION,
    accommodation_answer_required,
)
from fw.rules.attendance.day_close import DAY_CLOSE_DELAY_KEY, parse_day_close_delay
from fw.rules.countries import countries_differ, country_mismatch_message, currency_for
from fw.rules.geo_bounds import (
    OUTSIDE_MESSAGE,
    SWAPPED_MESSAGE,
    any_country_label,
    boundary_country_issue,
    boundary_issue_any_country,
)
from fw.rules.grades import INVALID_GRADE_CODE, InvalidGradeCodeError, try_base_grade_code
from fw.rules.groups import INVALID_GROUP_CODE, is_group_code
from fw.rules.hierarchy import HierarchyRuleViolation, validate_reporting_link
from fw.rules.imports import (
    detect_file_key_clashes,
    detect_reporting_issues,
    header_messages,
    map_headers,
    normalize_frequency_text,
    normalize_grade_code,
    normalize_sgd,
    parse_boundary_polygon,
    parse_cell_value,
    validate_worksite_job_number,
)
from fw.rules.jobs import is_job_outdoor
from fw.rules.lookups import (
    GRADE_CODE,
    LOOKUP_VALUE_INACTIVE,
    STAFF_GRADE_DESCRIPTION,
    UNKNOWN_GRADE_CODE,
    did_you_mean,
    near_matches,
    value_key,
)
from fw.rules.payroll import compute_next_payroll_month_start
from fw.rules.role_fit import (
    DESIGNATION_NOT_FOR_ROLE,
    DRIVER_NOT_FOR_ROLE,
    can_be_driver,
    designation_fits,
    resulting_value,
    role_label,
)
from fw.rules.scheduling.leave import normalize_paid_leave_types
from fw.rules.settings_visibility import (
    RETIRED_SETTING_KEYS,
    is_secret_import_row,
    masked_import_payload,
)
from fw.rules.time_rules import DEFAULT_RULE_FIELDS, missing_default_fields

COUNTRY_MOVE_NOT_IMPORTED = "COUNTRY_MOVE_NOT_IMPORTED"
"""Warning: an existing worker's country in the file differs and something depends on the
current one (attendance, payroll, a move), so it is kept: a move is made on the Profile (DEC-86)."""
COUNTRY_CORRECTED = "COUNTRY_CORRECTED"
"""Warning: an existing worker's country in the file differs and nothing depends on the current
one yet, so the commit corrects it (DEC-87). The commit result lists each correction."""


async def _import_country_correction(
    session: AsyncSession,
    emp: Employee,
    country: str,
    batch: ImportBatch,
    user_id: UUID,
    actor_role: str,
) -> dict[str, Any]:
    """Correct a worker's country from the file (DEC-87), with the same checks and audit entry
    as the Profile. Checked again here: attendance may have arrived since the preview, and then
    the country is kept and the result says why."""
    old = emp.country
    entry: dict[str, Any] = {
        "tally_id": emp.tally_id,
        "name": emp.name,
        "old_country": old,
        "new_country": country,
        "currency": currency_for(country),
    }
    try:
        result = await correct_country(
            session,
            emp.id,
            country,
            f"Corrected by the import {batch.filename}",
            user_id,
            actor_role,
            salary_confirmed=False,
            import_batch_id=batch.id,
        )
    except AppError as exc:
        return {
            **entry,
            "applied": False,
            "message": f"Not corrected, the country stays {old}. {exc.detail}",
            "drafts_to_rerun": [],
        }
    return {
        **entry,
        "applied": True,
        "message": (
            f"Country corrected from {old} to {country}. Salary now read in "
            f"{result.currency}, check it."
        ),
        "drafts_to_rerun": [draft_label(d) for d in result.drafts_to_rerun],
    }


def _country_corrections(summary: dict[str, Any] | None) -> list[ImportCountryCorrection]:
    return [
        ImportCountryCorrection.model_validate(c)
        for c in (summary or {}).get("country_corrections", [])
    ]


def _paid_leave_problem(value: object) -> str | None:
    """Why an imported ``paid_leave_types`` value can't be used (DEC-78), or None."""
    try:
        normalize_paid_leave_types(value)
    except ValueError as exc:
        return str(exc)
    return None


def _setting_value_problem(key: object, value: object) -> str | None:
    """Why an imported setting value can't be used, or None (checked keys only)."""
    if key == "paid_leave_types":
        return _paid_leave_problem(value)
    if key == DAY_CLOSE_DELAY_KEY:
        try:
            parse_day_close_delay(value)
        except ValueError as exc:
            return str(exc)
    return None


def to_date_obj(val: Any) -> date | None:
    """Convert string/date to date object."""
    if val is None or val == "":
        return None
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return datetime.strptime(val[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def split_job_numbers(raw: Any) -> list[str]:
    """Job numbers from a comma-separated cell (Time_Rules ``worksites``)."""
    return [j.strip().upper() for j in str(raw or "").replace(";", ",").split(",") if j.strip()]


def time_rule_scope(
    vals: dict[str, Any],
) -> tuple[str | None, str | None, tuple[str, str, str] | None]:
    """The stored scope and level of a Time_Rules row, or the problem (field, code, message).

    ``level`` wins; without it the older ``scope_type`` decides (COMPANY: default or season by the
    end date). TEAM and outdoor/indoor-only no longer exist (DEC-71)."""
    applies = str(vals.get("applies_to") or "ALL").strip().upper()
    if applies != "ALL":
        return (
            None,
            None,
            (
                "applies_to",
                "APPLIES_TO_REMOVED",
                "Outdoor-only and indoor-only rules no longer exist: use level WORKSITES with the "
                "sites' job numbers",
            ),
        )
    level = str(vals.get("level") or "").strip().upper()
    scope = str(vals.get("scope_type") or "").strip().upper()
    end = vals.get("end_date")
    if not level:
        if scope == "TEAM":
            return (
                None,
                None,
                (
                    "scope_type",
                    "TEAM_RULES_REMOVED",
                    "Crew (TEAM) rules no longer exist: add an EMPLOYEE rule per person or a "
                    "WORKSITES rule",
                ),
            )
        if scope == "COMPANY":
            level = "COMPANY_SEASON" if end else "COMPANY_DEFAULT"
        elif scope in ("WORKSITES", "DRIVERS", "EMPLOYEE"):
            level = scope
        else:
            return None, None, ("level", "REQUIRED_VALUE_MISSING", "Give the rule's level")
    if level == "COMPANY_DEFAULT":
        if end:
            return (
                "COMPANY",
                level,
                (
                    "end_date",
                    "INVALID_LEVEL",
                    "The company default has no end date; a rule with one is COMPANY_SEASON",
                ),
            )
        return "COMPANY", level, None
    if level == "COMPANY_SEASON":
        if not end:
            return (
                "COMPANY",
                level,
                ("end_date", "SEASON_NEEDS_END_DATE", "A season needs an end date"),
            )
        return "COMPANY", level, None
    if level in ("WORKSITES", "DRIVERS", "EMPLOYEE"):
        return level, level, None
    return None, None, ("level", "INVALID_ENUM", f"Unknown level {level}")


def to_time_obj(val: Any) -> time | None:
    """Convert a normalised time (a `time`, or its stored text "HH:MM[:SS]") to a time."""
    if val is None or val == "":
        return None
    if isinstance(val, time):
        return val
    if isinstance(val, str):
        try:
            return time.fromisoformat(val.strip())
        except ValueError:
            return None
    return None


def to_json_serializable(val: Any) -> Any:
    """Recursively convert date, time, Decimal, UUID to JSON-serializable types."""
    if isinstance(val, (date, datetime, time)):
        return val.isoformat()
    if isinstance(val, Decimal):
        return str(val)
    if isinstance(val, UUID):
        return str(val)
    if isinstance(val, dict):
        return {k: to_json_serializable(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [to_json_serializable(x) for x in val]
    return val


def _comparable(value: Any) -> Any:
    """JSON values with every number as a normalised Decimal, so 8, 8.0 and "8.00" match."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value)).normalize()
    if isinstance(value, dict):
        return {str(k): _comparable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_comparable(v) for v in value]
    if isinstance(value, str):
        try:
            return Decimal(value.strip()).normalize()
        except InvalidOperation:
            return value
    return value


def _same_value(new: Any, old: Any) -> bool:
    """Whether an imported value equals the stored one (audit 2026-12-09 M4): numbers as numbers
    (``8.00`` = ``8.000``, ``1.50`` = ``1.5``), dates as dates, JSON settings by content, the rest
    as text. Text compared as text keeps codes such as ``007`` and ``7`` apart."""
    if old is None or new is None:
        return (old is None or str(old) == "") and (new is None or str(new) == "")
    if isinstance(old, bool):
        return str(new).strip().upper() in (
            ("TRUE", "1", "YES", "Y") if old else ("FALSE", "0", "NO", "N")
        )
    if isinstance(old, (int, float, Decimal)):
        try:
            return Decimal(str(new).strip()) == Decimal(str(old))
        except InvalidOperation:
            return False
    if isinstance(old, datetime):
        return str(new) == str(old)
    if isinstance(old, date):
        if isinstance(new, datetime):
            return new.date() == old
        if isinstance(new, date):
            return new == old
        try:
            return date.fromisoformat(str(new).strip()[:10]) == old
        except ValueError:
            return False
    if isinstance(old, (dict, list)):
        if isinstance(new, str):
            try:
                new = json.loads(new)
            except ValueError:
                return False
        return _comparable(new) == _comparable(old)
    return str(new) == str(old)


def _same_boundary(stored: Any, polygon: dict[str, Any]) -> bool:
    """Whether a stored boundary is the imported polygon (audit 2026-12-09 M4): the same shape
    within 1e-7 degrees (about 1 cm), whatever the starting corner or direction."""
    if stored is None:
        return False
    try:
        a, b = to_shape(stored), shape(polygon)
    except Exception:  # noqa: BLE001 - an unreadable geometry is simply "changed"
        return False
    return bool(a.normalize().equals_exact(b.normalize(), 1e-7))


def _flag_boundary_country(
    polygon: dict[str, Any] | None,
    country: str | None,
    row_codes: list[str],
    row_messages: list[dict[str, Any]],
    row_status: str,
    allow_outside: bool = False,
) -> str:
    """Swapped longitude/latitude is an error; points outside the country are a warning, or
    nothing while ``allow_outside_locations_for_testing`` is on.

    ``country`` None (accommodations, which have no country): any covered country will do.
    """
    if not polygon:
        return row_status
    issue = (
        boundary_country_issue(polygon, country) if country else boundary_issue_any_country(polygon)
    )
    if issue is None or (issue == "OUTSIDE_COUNTRY" and allow_outside):
        return row_status
    message = (SWAPPED_MESSAGE if issue == "SWAPPED_AXES" else OUTSIDE_MESSAGE).format(
        country=country or any_country_label()
    )
    row_codes.append(issue)
    row_messages.append({"field": "boundary_polygon", "code": issue, "message": message})
    if issue == "SWAPPED_AXES":
        return "ERROR"
    return row_status if row_status == "ERROR" else "WARNING"


class ImportService:
    @staticmethod
    async def _warn_new_sites_outside_time_rules(
        session: AsyncSession, rows: list[ImportRow]
    ) -> int:
        """Add a TIME_RULES_NOT_JOINED warning to each new worksite row (F1); returns how many
        rows newly became warnings."""
        new_sites = [
            r for r in rows if r.sheet == "Worksites" and r.action == "NEW" and r.status != "ERROR"
        ]
        if not new_sites:
            return 0
        in_file: dict[str, set[str]] = {}
        for r in rows:
            if r.sheet == "Time_Rules" and r.status != "ERROR":
                name = str(r.normalized.get("rule_name") or "").strip()
                in_file.setdefault(name, set()).update(
                    split_job_numbers(r.normalized.get("worksites"))
                )
        became_warning = 0
        for r in new_sites:
            job = str(r.normalized.get("job_number") or "").strip().upper()
            country = r.normalized.get("country")
            options = await JobsService.worksite_time_rule_options(
                session, job, str(country) if country else None
            )
            missing = [
                o.name for o in options if o.same_kind and job not in in_file.get(o.name, set())
            ]
            if not missing:
                continue
            r.codes = [*r.codes, "TIME_RULES_NOT_JOINED"]
            r.messages = [
                *r.messages,
                {
                    "field": "job_number",
                    "code": "TIME_RULES_NOT_JOINED",
                    "message": (
                        f"New site {job} is not in these Worksites time rules for its job kind: "
                        + ", ".join(missing)
                        + ". Add it in Settings > Time rules (or the Time_Rules sheet) if they "
                        "should apply."
                    ),
                },
            ]
            if r.status == "OK":
                r.status = "WARNING"
                became_warning += 1
        return became_warning

    @staticmethod
    async def _warn_country_mismatch(session: AsyncSession, rows: list[ImportRow]) -> int:
        """Owner, 7 Dec 2026 (DEC-73): a Worksite_Supervisors row whose supervisor's country differs
        from the worksite's gets a COUNTRY_MISMATCH warning (never an error). The file's own
        Employees and Worksites rows win over the database. Returns how many rows newly became
        warnings."""
        links = [r for r in rows if r.sheet == "Worksite_Supervisors" and r.status != "ERROR"]
        if not links:
            return 0

        def key(value: object) -> str:
            return str(value or "").strip().upper()

        emp_country: dict[str, str] = {}
        site_country: dict[str, str] = {}
        for r in rows:
            if r.status == "ERROR":
                continue
            if r.sheet == "Employees" and r.normalized.get("country"):
                emp_country[key(r.normalized.get("tally_id"))] = key(r.normalized.get("country"))
            elif r.sheet == "Worksites" and r.normalized.get("country"):
                site_country[key(r.normalized.get("job_number"))] = key(r.normalized.get("country"))
        tallies = {key(r.normalized.get("supervisor_tally_id")) for r in links} - set(emp_country)
        jobs = {key(r.normalized.get("job_number")) for r in links} - set(site_country)
        if tallies:
            for tally, country in (
                await session.execute(
                    select(Employee.tally_id, Employee.country).where(
                        Employee.tally_id.in_(tallies)
                    )
                )
            ).all():
                emp_country[key(tally)] = key(country)
        if jobs:
            for job, country in (
                await session.execute(
                    select(Worksite.job_number, Worksite.country).where(
                        Worksite.job_number.in_(jobs)
                    )
                )
            ).all():
                site_country[key(job)] = key(country)

        became_warning = 0
        for r in links:
            e = emp_country.get(key(r.normalized.get("supervisor_tally_id")))
            w = site_country.get(key(r.normalized.get("job_number")))
            if not countries_differ(e, w):
                continue
            r.codes = [*r.codes, "COUNTRY_MISMATCH"]
            r.messages = [
                *r.messages,
                {
                    "field": "supervisor_tally_id",
                    "code": "COUNTRY_MISMATCH",
                    "message": country_mismatch_message(e, w),
                },
            ]
            if r.status == "OK":
                r.status = "WARNING"
                became_warning += 1
        return became_warning

    @staticmethod
    async def parse_and_preview(
        session: AsyncSession,
        file_bytes: bytes,
        filename: str,
        user_id: UUID,
        selected_sheets: list[str] | None = None,
        actor_role: str = "ADMIN",
    ) -> ImportPreviewResponse:
        """Parse uploaded workbook, compare with database, and store preview rows with field-level diffs.

        Imports are Admin-only (DEC-61), so every sheet is read, salary sheets included.
        """
        file_hash = hashlib.sha256(file_bytes).hexdigest()
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        allow_outside = await outside_locations_allowed(session)

        selected_set: set[str] | None = set(selected_sheets) if selected_sheets else None
        if selected_set is not None:
            present = [s for s in selected_sheets or [] if s in wb.sheetnames]
            if not present:
                raise AppError(
                    code="SHEET_NOT_FOUND",
                    message=(
                        f"None of the selected sheet(s) ({', '.join(selected_sheets or [])}) were found "
                        f"in '{filename}'. Sheets present in workbook: {', '.join(wb.sheetnames)}."
                    ),
                    status_code=422,
                )

        # Check if already uploaded and previewed/committed
        batch = ImportBatch(
            kind="SELECTIVE_SHEETS" if selected_set is not None else "FULL_WORKBOOK",
            filename=filename,
            file_hash=file_hash,
            template_version="v1.0",
            uploaded_by_user_id=user_id,
            status="PREVIEWED",
            summary={},
        )
        session.add(batch)
        await session.flush()

        # Managed lists (DEC-60), loaded once for the whole preview.
        lookup_lists = await LookupService.lists_for_import(session)
        staff_rows = lookup_lists[STAFF_GRADE_DESCRIPTION]
        deployment_country = get_settings().DEPLOYMENT_COUNTRY
        active_staff_types = [r.value for r in staff_rows.values() if r.is_active]
        grade_rows = lookup_lists[GRADE_CODE]

        total_rows = 0
        skipped_comment_rows = 0
        counts = {
            "NEW": 0,
            "UPDATED": 0,
            "UNCHANGED": 0,
            "REACTIVATED": 0,
            "ERROR": 0,
            "WARNING": 0,
            "SKIPPED": 0,
        }
        sheet_counts: dict[str, dict[str, int]] = {}
        preview_rows_made: list[ImportRow] = []

        # Pre-load existing database entities for comparison
        existing_groups = {
            g.code: g for g in (await session.execute(select(Group))).scalars().all()
        }
        existing_zones = {z.code: z for z in (await session.execute(select(Zone))).scalars().all()}
        existing_accommodations = {
            a.accommodation_code: a
            for a in (await session.execute(select(Accommodation))).scalars().all()
        }
        existing_employees = {
            e.tally_id: e for e in (await session.execute(select(Employee))).scalars().all()
        }
        existing_reporting = {
            (r.employee_id, r.manager_id, r.relationship): r
            for r in (await session.execute(select(EmployeeReportingLine))).scalars().all()
        }
        existing_active_supervisors = {
            r.employee_id: r
            for r in (
                await session.execute(
                    select(EmployeeReportingLine).where(
                        EmployeeReportingLine.relationship == "SUPERVISOR",
                        EmployeeReportingLine.is_active == True,  # noqa: E712
                    )
                )
            )
            .scalars()
            .all()
        }
        emp_id_to_tally = {e.id: e.tally_id for e in existing_employees.values()}
        active_db_reporting_links: list[tuple[str, str, str]] = [
            (emp_id_to_tally[r.employee_id], emp_id_to_tally[r.manager_id], r.relationship)
            for r in existing_reporting.values()
            if getattr(r, "is_active", True)
            and r.employee_id in emp_id_to_tally
            and r.manager_id in emp_id_to_tally
        ]
        existing_salaries = {
            (s.employee_id, s.effective_from): s
            for s in (await session.execute(select(EmployeeSalary))).scalars().all()
        }
        existing_holidays = {
            (h.holiday_date, h.country): h
            for h in (await session.execute(select(PublicHoliday))).scalars().all()
        }
        # Open leave (requested or approved) by tally id, for the Leave sheet's overlap check.
        existing_leaves: dict[str, list[LeaveRequest]] = defaultdict(list)
        for lv, lv_tally in (
            await session.execute(
                select(LeaveRequest, Employee.tally_id)
                .join(Employee, Employee.id == LeaveRequest.employee_id)
                .where(
                    LeaveRequest.status.in_(("REQUESTED", "APPROVED")),
                    LeaveRequest.is_active.is_(True),
                )
            )
        ).all():
            existing_leaves[lv_tally].append(lv)
        file_leaves: dict[str, list[tuple[date, date, int]]] = defaultdict(list)
        existing_settings = {
            (s.setting_key, s.country, s.effective_from): s
            for s in (await session.execute(select(CompanySettingValue))).scalars().all()
        }
        existing_time_rules = {
            (r.name, r.scope_type, r.scope_employee_id, r.start_date): r
            for r in (await session.execute(select(TimeRule))).scalars().all()
        }
        existing_worksites = {
            w.job_number: w for w in (await session.execute(select(Worksite))).scalars().all()
        }
        existing_job_items = {
            (j.worksite_id, j.sub_item_code): j
            for j in (await session.execute(select(JobItem))).scalars().all()
        }
        existing_revisions = {
            r.code: r for r in (await session.execute(select(SalaryRevision))).scalars().all()
        }
        existing_revision_lines = {
            (r.revision_id, r.grade_code): r
            for r in (await session.execute(select(SalaryRevisionLine))).scalars().all()
        }
        existing_worksite_supervisors = {
            (r.worksite_id, r.supervisor_id): r
            for r in (await session.execute(select(WorksiteSupervisor))).scalars().all()
        }

        # Pre-collect natural keys present in this workbook for same-file foreign key resolution
        def _sheet_enabled(name: str) -> bool:
            return name in wb.sheetnames and (selected_set is None or name in selected_set)

        file_groups: set[str] = set()
        if _sheet_enabled("Groups"):
            ws_g = wb["Groups"]
            for r_idx in range(5, ws_g.max_row + 1):
                if ws_g.cell(r_idx, 1).value:
                    continue
                v = ws_g.cell(r_idx, 2).value
                if v and str(v).strip():
                    file_groups.add(str(v).strip())

        file_zones: set[str] = set()
        if _sheet_enabled("Zones"):
            ws_z = wb["Zones"]
            for r_idx in range(5, ws_z.max_row + 1):
                if ws_z.cell(r_idx, 1).value:
                    continue
                v = ws_z.cell(r_idx, 2).value
                if v and str(v).strip():
                    file_zones.add(str(v).strip())

        file_worksites: set[str] = set()
        if _sheet_enabled("Worksites"):
            ws_w = wb["Worksites"]
            for r_idx in range(5, ws_w.max_row + 1):
                if ws_w.cell(r_idx, 1).value:
                    continue
                v = ws_w.cell(r_idx, 2).value
                if v and str(v).strip():
                    file_worksites.add(str(v).strip())

        file_accommodations: set[str] = set()
        if _sheet_enabled("Accommodations"):
            ws_acc = wb["Accommodations"]
            for r_idx in range(5, ws_acc.max_row + 1):
                col_a = ws_acc.cell(r_idx, 1).value
                if col_a is not None and str(col_a).strip() != "":
                    continue
                val = ws_acc.cell(r_idx, 2).value
                if val is not None and str(val).strip() != "":
                    file_accommodations.add(str(val).strip())

        file_employees: set[str] = set()
        file_employees_roles: dict[str, str] = {}
        if _sheet_enabled("Employees"):
            ws_emp = wb["Employees"]
            for r_idx in range(5, ws_emp.max_row + 1):
                col_a = ws_emp.cell(r_idx, 1).value
                if col_a is not None and str(col_a).strip() != "":
                    continue
                val = ws_emp.cell(r_idx, 2).value
                if val is not None and str(val).strip() != "":
                    t_id = str(val).strip()
                    file_employees.add(t_id)
                    col_role = ws_emp.cell(r_idx, 4).value
                    if col_role is not None and str(col_role).strip() != "":
                        file_employees_roles[t_id] = str(col_role).strip().upper()

        file_revisions: set[str] = set()
        if _sheet_enabled("Salary_Revisions"):
            ws_sr = wb["Salary_Revisions"]
            for r_idx in range(5, ws_sr.max_row + 1):
                col_a = ws_sr.cell(r_idx, 1).value
                if col_a is not None and str(col_a).strip() != "":
                    continue
                val = ws_sr.cell(r_idx, 2).value
                if val is not None and str(val).strip() != "":
                    file_revisions.add(str(val).strip())

        # Grade codes this file puts in an ACTIVE salary revision. A grade code exists only by
        # being in a revision (DEC-60, owner decision 23 Nov 2026); Engineers' imports skip the
        # salary sheets, so only an Admin's file can bring new grades.
        file_revision_grades: set[str] = set()
        if _sheet_enabled("Salary_Revision_Lines"):

            def _cell_text(sheet: Any, r_idx: int, col_name: str, sheet_name: str) -> str:
                cols = [c.name for c in SHEET_REGISTRY[sheet_name].columns]
                v = sheet.cell(r_idx, cols.index(col_name) + 2).value
                return str(v).strip() if v is not None else ""

            revision_status = {code: rev.status for code, rev in existing_revisions.items()}
            if _sheet_enabled("Salary_Revisions"):
                ws_sr = wb["Salary_Revisions"]
                for r_idx in range(5, ws_sr.max_row + 1):
                    if str(ws_sr.cell(r_idx, 1).value or "").strip():
                        continue
                    code = _cell_text(ws_sr, r_idx, "revision_code", "Salary_Revisions")
                    if code:
                        raw_status = (
                            _cell_text(ws_sr, r_idx, "status", "Salary_Revisions") or "ACTIVE"
                        ).upper()
                        revision_status[code] = (
                            "ACTIVE" if raw_status in ("APPROVED", "ACTIVE") else raw_status
                        )
            ws_srl = wb["Salary_Revision_Lines"]
            for r_idx in range(5, ws_srl.max_row + 1):
                if str(ws_srl.cell(r_idx, 1).value or "").strip():
                    continue
                rev_code = _cell_text(ws_srl, r_idx, "revision_code", "Salary_Revision_Lines")
                grade = try_base_grade_code(
                    _cell_text(ws_srl, r_idx, "grade_code", "Salary_Revision_Lines")
                )
                if grade and revision_status.get(rev_code) == "ACTIVE":
                    file_revision_grades.add(value_key(grade))

        def _grade_in_a_revision(code: str) -> bool:
            row = grade_rows.get(value_key(code))
            return (row is not None and row.is_active) or value_key(code) in file_revision_grades

        # Process each sheet defined in registry
        for sheet_name, sheet_def in SHEET_REGISTRY.items():
            if selected_set is not None and sheet_name not in selected_set:
                continue

            sheet_counts[sheet_name] = {
                "total": 0,
                "new": 0,
                "updated": 0,
                "unchanged": 0,
                "errors": 0,
                "warnings": 0,
                "skipped": 0,
            }

            if sheet_name not in wb.sheetnames:
                continue

            ws = wb[sheet_name]

            # Out of scope sheet check
            if not sheet_def.is_in_scope_phase_03:
                # Validate headers row 4, report as SKIPPED
                _row4 = [ws.cell(4, c).value for c in range(2, len(sheet_def.columns) + 2)]
                row_objs = []
                for r_idx in range(5, ws.max_row + 1):
                    col_a = ws.cell(r_idx, 1).value
                    if col_a is not None and str(col_a).strip() != "":
                        skipped_comment_rows += 1
                        continue
                    vals = [ws.cell(r_idx, c).value for c in range(2, len(sheet_def.columns) + 2)]
                    if not any(v is not None and str(v).strip() != "" for v in vals):
                        continue
                    ir = ImportRow(
                        batch_id=batch.id,
                        sheet=sheet_name,
                        row_number=r_idx,
                        natural_key=str(vals[0] or f"row-{r_idx}"),
                        action="SKIPPED",
                        status="INFO",
                        codes=["OUT_OF_SCOPE_PHASE_03"],
                        messages=[
                            {
                                "field": None,
                                "code": "OUT_OF_SCOPE_PHASE_03",
                                "message": f"Sheet {sheet_name} is deferred to a later phase.",
                            }
                        ],
                        diff={},
                        normalized={},
                        raw_row={
                            sheet_def.columns[i].name: str(vals[i])
                            for i in range(len(vals))
                            if vals[i] is not None
                        },
                    )
                    row_objs.append(ir)
                    counts["SKIPPED"] += 1
                    sheet_counts[sheet_name]["skipped"] += 1
                    sheet_counts[sheet_name]["total"] += 1
                session.add_all(row_objs)
                continue

            # In-scope sheet processing
            # 1. Parse raw rows: each column found by its header name in row 4, not its position.
            header_map = map_headers(
                ((c, ws.cell(4, c).value) for c in range(2, (ws.max_column or 1) + 1)),
                [(col.name, col.required) for col in sheet_def.columns],
            )
            header_msgs = header_messages(header_map)
            raw_rows: list[tuple[int, dict[str, Any]]] = []
            for r_idx in range(5, ws.max_row + 1):
                col_a = ws.cell(r_idx, 1).value
                if col_a is not None and str(col_a).strip() != "":
                    # Skip comment or example row
                    skipped_comment_rows += 1
                    continue
                row_dict: dict[str, Any] = {}
                has_any_val = False
                for col in sheet_def.columns:
                    c_idx = header_map.index.get(col.name)
                    # A missing optional column reads as blank (keeps the existing value).
                    cell_val = ws.cell(r_idx, c_idx).value if c_idx is not None else None
                    row_dict[col.name] = cell_val
                    if cell_val is not None and str(cell_val).strip() != "":
                        has_any_val = True
                if has_any_val:
                    raw_rows.append((r_idx, row_dict))

            # 2. Clashes and validation
            key_clashes = detect_file_key_clashes([r[1] for r in raw_rows], sheet_def.primary_key)
            reporting_issues = (
                detect_reporting_issues([r[1] for r in raw_rows])
                if sheet_name == "Employee_Reporting"
                else {}
            )

            for idx, (r_idx, raw_dict) in enumerate(raw_rows):
                total_rows += 1
                sheet_counts[sheet_name]["total"] += 1

                normalized_dict: dict[str, Any] = {}
                row_diff: dict[str, Any] = {}
                row_codes: list[str] = []
                row_messages: list[dict[str, Any]] = []
                row_action = "NEW"
                row_status = "OK"

                # Header problems: errors on every row, warnings once (first row).
                for hmsg in header_msgs:
                    if hmsg["status"] == "WARNING" and idx != 0:
                        continue
                    row_codes.append(hmsg["code"])
                    row_messages.append(
                        {"field": hmsg["field"], "code": hmsg["code"], "message": hmsg["message"]}
                    )
                    if hmsg["status"] == "ERROR":
                        row_status = "ERROR"
                    elif row_status != "ERROR":
                        row_status = "WARNING"

                # Check clashes
                if idx in key_clashes:
                    for code in key_clashes[idx]:
                        row_codes.append(code)
                        row_messages.append(
                            {
                                "field": sheet_def.primary_key[0],
                                "code": code,
                                "message": f"Duplicate natural key clash in file: {code}",
                            }
                        )
                        row_status = "ERROR"

                # Check reporting issues
                if idx in reporting_issues:
                    for code in reporting_issues[idx]:
                        row_codes.append(code)
                        row_messages.append(
                            {
                                "field": "reporting",
                                "code": code,
                                "message": f"Reporting issue: {code}",
                            }
                        )
                        row_status = "ERROR"

                # Parse and normalize each column
                for col in sheet_def.columns:
                    raw_val = raw_dict.get(col.name)
                    parsed_val, cell_action, err_code = parse_cell_value(
                        raw_val=raw_val,
                        col_type=col.col_type,
                        is_required=col.required,
                        enum_values=col.allowed_values(),
                    )

                    if err_code:
                        row_codes.append(err_code)
                        row_messages.append(
                            {
                                "field": col.name,
                                "code": err_code,
                                "message": f"Column {col.name} error: {err_code}",
                            }
                        )
                        row_status = "ERROR"

                    # Additional normalizations
                    if col.name == "staff_grade_description" and parsed_val is not None:
                        sgd_val, sgd_code = normalize_sgd(parsed_val, active_staff_types)
                        inactive_row = (
                            staff_rows.get(value_key(sgd_val or ""))
                            if sgd_code == "SGD_UNKNOWN"
                            else None
                        )
                        if inactive_row is not None:
                            # Deactivated value: existing records may still carry it (DEC-60).
                            sgd_val, sgd_code = inactive_row.value, None
                            row_codes.append(LOOKUP_VALUE_INACTIVE)
                            row_messages.append(
                                {
                                    "field": col.name,
                                    "code": LOOKUP_VALUE_INACTIVE,
                                    "message": (
                                        f"Staff Grade Description '{inactive_row.value}' has been "
                                        "deactivated."
                                    ),
                                }
                            )
                            if row_status != "ERROR":
                                row_status = "WARNING"
                        parsed_val = sgd_val
                        if sgd_code == "SGD_ALIAS_APPLIED":
                            row_codes.append("SGD_ALIAS_APPLIED")
                            row_messages.append(
                                {
                                    "field": col.name,
                                    "code": "SGD_ALIAS_APPLIED",
                                    "message": f"SGD alias normalized to {sgd_val}",
                                }
                            )
                        elif sgd_code == "SGD_UNKNOWN":
                            # Values are added on screen, never by import (DEC-60).
                            hints = near_matches(
                                STAFF_GRADE_DESCRIPTION, str(sgd_val), active_staff_types
                            )
                            row_codes.append("SGD_UNKNOWN")
                            row_messages.append(
                                {
                                    "field": col.name,
                                    "code": "SGD_UNKNOWN",
                                    "message": (
                                        f"Staff Grade Description '{raw_val}' is not in the list."
                                        f"{did_you_mean(hints)} An Admin can add it under "
                                        "Settings > Managed Lists; then import again."
                                    ),
                                }
                            )
                            row_status = "ERROR"

                    elif (
                        col.name in ("grade_code", "planned_grade_code") and parsed_val is not None
                    ):
                        try:
                            parsed_val = normalize_grade_code(parsed_val)
                        except InvalidGradeCodeError as exc:
                            row_codes.append(INVALID_GRADE_CODE)
                            row_messages.append(
                                {"field": col.name, "code": INVALID_GRADE_CODE, "message": str(exc)}
                            )
                            row_status = "ERROR"
                        else:
                            if parsed_val and not _grade_in_a_revision(parsed_val):
                                row_codes.append(UNKNOWN_GRADE_CODE)
                                row_messages.append(
                                    {
                                        "field": col.name,
                                        "code": UNKNOWN_GRADE_CODE,
                                        "message": (
                                            f"Grade {parsed_val} has no line in an active salary "
                                            "revision. Add it to Salary_Revision_Lines (in this "
                                            "file or an earlier import) first."
                                        ),
                                    }
                                )
                                row_status = "ERROR"

                    normalized_dict[col.name] = {
                        "value": parsed_val,
                        "action": cell_action,
                    }

                # Construct natural key string
                nat_key_parts = []
                for pk_col in sheet_def.primary_key:
                    pk_val = normalized_dict.get(pk_col, {}).get("value")
                    if pk_val is None:
                        pk_val = raw_dict.get(pk_col)
                    nat_key_parts.append(str(pk_val or ""))
                natural_key_str = ":".join(nat_key_parts)

                # Compare with DB state
                # Groups
                if sheet_name == "Groups":
                    code = normalized_dict["group_code"]["value"]
                    if code in existing_groups:
                        g = existing_groups[code]
                        if not g.is_active:
                            row_action = "REACTIVATED"
                        name_action = normalized_dict["group_name"]["action"]
                        name_val = normalized_dict["group_name"]["value"]
                        if name_action == "SET" and name_val != g.name:
                            row_action = "UPDATED"
                            row_diff["group_name"] = {"old": g.name, "new": name_val}
                        elif row_action != "REACTIVATED":
                            row_action = "UNCHANGED"
                    elif code and not is_group_code(str(code)):
                        # New groups get 3-digit codes, as on screen (DEC-60 amendment).
                        row_codes.append(INVALID_GROUP_CODE)
                        row_messages.append(
                            {
                                "field": "group_code",
                                "code": INVALID_GROUP_CODE,
                                "message": (
                                    f"New group code '{code}' must be 3 digits, for example 152."
                                ),
                            }
                        )
                        row_status = "ERROR"

                # Zones
                elif sheet_name == "Zones":
                    code = normalized_dict["zone_code"]["value"]
                    if code in existing_zones:
                        z = existing_zones[code]
                        if not z.is_active:
                            row_action = "REACTIVATED"
                        name_action = normalized_dict["zone_name"]["action"]
                        name_val = normalized_dict["zone_name"]["value"]
                        if name_action == "SET" and name_val != z.name:
                            row_action = "UPDATED"
                            row_diff["zone_name"] = {"old": z.name, "new": name_val}
                        elif row_action != "REACTIVATED":
                            row_action = "UNCHANGED"

                # Accommodations
                elif sheet_name == "Accommodations":
                    acc_code = normalized_dict["accommodation_code"]["value"]
                    poly_entry = normalized_dict.get("boundary_polygon", {})
                    parsed_poly: dict[str, Any] | None = None
                    if poly_entry.get("action") == "SET" and poly_entry.get("value"):
                        parsed_poly, poly_err = parse_boundary_polygon(poly_entry["value"])
                        if poly_err:
                            row_codes.append("INVALID_POLYGON")
                            row_messages.append(
                                {
                                    "field": "boundary_polygon",
                                    "code": "INVALID_POLYGON",
                                    "message": poly_err,
                                }
                            )
                            row_status = "ERROR"
                        else:
                            normalized_dict["boundary_polygon"]["value"] = parsed_poly
                            # Accommodations have no country (one server for every country).
                            row_status = _flag_boundary_country(
                                parsed_poly,
                                None,
                                row_codes,
                                row_messages,
                                row_status,
                                allow_outside,
                            )

                    if acc_code in existing_accommodations:
                        acc = existing_accommodations[acc_code]
                        if not acc.is_active:
                            row_action = "REACTIVATED"
                        for field_name in ("name", "address"):
                            act = normalized_dict[field_name]["action"]
                            new_v = normalized_dict[field_name]["value"]
                            old_v = getattr(acc, field_name)
                            if act == "CLEAR" and old_v is not None:
                                row_action = "UPDATED"
                                row_diff[field_name] = {"old": old_v, "new": None}
                            elif act == "SET" and new_v != old_v:
                                row_action = "UPDATED"
                                row_diff[field_name] = {"old": old_v, "new": new_v}
                        if parsed_poly is not None and _same_boundary(acc.boundary, parsed_poly):
                            # The same polygon: not rewritten, so phones aren't sent it again.
                            normalized_dict["boundary_polygon"]["value"] = None
                        elif parsed_poly is not None:
                            row_action = "UPDATED"
                            pts_n = max(len(parsed_poly["coordinates"][0]) - 1, 0)
                            row_diff["boundary_polygon"] = {
                                "old": "set" if acc.boundary is not None else "unset",
                                "new": f"polygon ({pts_n} pts)",
                            }
                        if row_action != "REACTIVATED" and not row_diff:
                            row_action = "UNCHANGED"

                # Employees
                elif sheet_name == "Employees":
                    tally_id = normalized_dict["tally_id"]["value"]
                    if tally_id in existing_employees:
                        emp = existing_employees[tally_id]
                        if not emp.is_active:
                            row_action = "REACTIVATED"

                        for field_name in (
                            "name",
                            "role",
                            "grade_code",
                            "staff_grade_description",
                            "country",
                            "weekly_off_day",
                            "is_driver",
                            "join_date",
                            "employment_end_date",
                        ):
                            act = normalized_dict[field_name]["action"]
                            new_v = normalized_dict[field_name]["value"]
                            old_v = getattr(emp, field_name)
                            if field_name == "country" and act == "SET" and new_v != old_v:
                                # Nothing depends on the country yet: a mistake, corrected at
                                # the commit (DEC-87). Otherwise a move, dated and with the
                                # salary in the new currency, made on the Profile (DEC-86).
                                blockers = (await country_correction_blockers(session, [emp.id]))[
                                    emp.id
                                ]
                                if blockers:
                                    code = COUNTRY_MOVE_NOT_IMPORTED
                                    message = (
                                        f"Country stays {old_v}: the worker has "
                                        f"{', '.join(b.message for b in blockers)}, so move "
                                        f"them to {new_v} on their Profile (from the 1st of a "
                                        "month, with the salary in the new currency)."
                                    )
                                else:
                                    code = COUNTRY_CORRECTED
                                    message = (
                                        f"Country corrected from {old_v} to {new_v}: the worker "
                                        "has no attendance or payroll yet, so every day reads "
                                        f"{new_v}. Salary now read in {currency_for(new_v)}, "
                                        "check it."
                                    )
                                    row_action = "UPDATED"
                                    row_diff["country"] = {"old": str(old_v), "new": str(new_v)}
                                row_codes.append(code)
                                row_messages.append(
                                    {"field": "country", "code": code, "message": message}
                                )
                                if row_status != "ERROR":
                                    row_status = "WARNING"
                                continue
                            if act == "CLEAR" and old_v is not None:
                                row_action = "UPDATED"
                                row_diff[field_name] = {"old": str(old_v), "new": None}
                            elif act == "SET" and new_v != old_v:
                                row_action = "UPDATED"
                                row_diff[field_name] = {
                                    "old": str(old_v) if old_v is not None else None,
                                    "new": str(new_v),
                                }

                        if row_action != "REACTIVATED" and not row_diff:
                            row_action = "UNCHANGED"

                    # Join date (owner, 22 Dec 2026): required for a new employee, never
                    # guessed; an existing one's can be changed but not cleared.
                    jd = normalized_dict["join_date"]
                    if tally_id in existing_employees:
                        jd_problem = (
                            "Join date can't be cleared." if jd["action"] == "CLEAR" else None
                        )
                    else:
                        jd_problem = (
                            None
                            if jd["action"] == "SET" and jd["value"]
                            else "Join date is required for a new employee (YYYY-MM-DD)."
                        )
                    if jd_problem:
                        row_codes.append("JOIN_DATE_REQUIRED")
                        row_messages.append(
                            {
                                "field": "join_date",
                                "code": "JOIN_DATE_REQUIRED",
                                "message": jd_problem,
                            }
                        )
                        row_status = "ERROR"

                    # Role fit (owner, 2 Jan 2027): a driver flag and a designation the role
                    # doesn't fit are refused. On an existing employee only what changes is checked.
                    fit_emp = existing_employees.get(tally_id)
                    is_new = fit_emp is None
                    fit_role, role_changed = resulting_value(
                        normalized_dict["role"], fit_emp.role if fit_emp else None, is_new
                    )
                    fit_sgd, sgd_changed = resulting_value(
                        normalized_dict["staff_grade_description"],
                        fit_emp.staff_grade_description if fit_emp else None,
                        is_new,
                    )
                    fit_driver, driver_changed = resulting_value(
                        normalized_dict["is_driver"],
                        fit_emp.is_driver if fit_emp else False,
                        is_new,
                    )
                    if (
                        (role_changed or driver_changed)
                        and fit_driver
                        and not can_be_driver(fit_role)
                    ):
                        row_codes.append(DRIVER_NOT_FOR_ROLE)
                        row_messages.append(
                            {
                                "field": "is_driver",
                                "code": DRIVER_NOT_FOR_ROLE,
                                "message": f"A {role_label(fit_role)} can't be a designated driver.",
                            }
                        )
                        row_status = "ERROR"
                    sgd_row = staff_rows.get(value_key(str(fit_sgd or "")))
                    if (
                        (role_changed or sgd_changed)
                        and fit_sgd
                        and sgd_row is not None
                        and not designation_fits(fit_role, sgd_row.roles)
                    ):
                        row_codes.append(DESIGNATION_NOT_FOR_ROLE)
                        row_messages.append(
                            {
                                "field": "staff_grade_description",
                                "code": DESIGNATION_NOT_FOR_ROLE,
                                "message": (
                                    f"{sgd_row.value} is not a designation for a "
                                    f"{role_label(fit_role)} (it is for: "
                                    f"{', '.join(r.title() for r in sgd_row.roles or [])})."
                                ),
                            }
                        )
                        row_status = "ERROR"

                    # Accommodation reference check (applies to both new and existing employees)
                    acc_code_act = normalized_dict["accommodation_code"]["action"]
                    acc_code_v = normalized_dict["accommodation_code"]["value"]
                    # "SELF" (or "_") is the explicit answer "no company accommodation" (owner,
                    # 2 Jan 2027). Stored as SELF so the commit can tell it from a blank cell.
                    if (
                        acc_code_act == "CLEAR"
                        or str(acc_code_v or "").strip().upper() == SELF_ACCOMMODATION
                    ):
                        normalized_dict["accommodation_code"] = {
                            **normalized_dict["accommodation_code"],
                            "action": "SET",
                            "value": SELF_ACCOMMODATION,
                        }
                        acc_code_act, acc_code_v = "SET", SELF_ACCOMMODATION
                    row_role = normalized_dict["role"]["value"] or (
                        existing_employees[tally_id].role
                        if tally_id in existing_employees
                        else None
                    )
                    if (
                        tally_id not in existing_employees
                        and accommodation_answer_required(row_role)
                        and not (acc_code_act == "SET" and acc_code_v)
                    ):
                        row_codes.append(ACCOMMODATION_CHOICE_REQUIRED)
                        row_messages.append(
                            {
                                "field": "accommodation_code",
                                "code": ACCOMMODATION_CHOICE_REQUIRED,
                                "message": (
                                    "A new worker needs an accommodation: an accommodation code, "
                                    "or SELF for self accommodation."
                                ),
                            }
                        )
                        row_status = "ERROR"
                    if tally_id in existing_employees and acc_code_act == "SET" and acc_code_v:
                        # A camp change (or SELF) on an existing employee is a change: before, it
                        # was left out unless another column changed too.
                        emp_now = existing_employees[tally_id]
                        target = existing_accommodations.get(acc_code_v)
                        new_acc_id = (
                            None
                            if acc_code_v == SELF_ACCOMMODATION
                            else (target.id if target else acc_code_v)
                        )
                        if new_acc_id != emp_now.accommodation_id:
                            if row_action == "UNCHANGED":
                                row_action = "UPDATED"
                            old_code = next(
                                (
                                    a.accommodation_code
                                    for a in existing_accommodations.values()
                                    if a.id == emp_now.accommodation_id
                                ),
                                None,
                            )
                            row_diff["accommodation_code"] = {"old": old_code, "new": acc_code_v}
                    if acc_code_act == "SET" and acc_code_v and acc_code_v != SELF_ACCOMMODATION:
                        if (
                            acc_code_v not in existing_accommodations
                            and acc_code_v not in file_accommodations
                        ):
                            row_codes.append("REFERENCE_NOT_FOUND")
                            row_messages.append(
                                {
                                    "field": "accommodation_code",
                                    "code": "REFERENCE_NOT_FOUND",
                                    "message": f"Accommodation {acc_code_v} not found",
                                }
                            )
                            row_status = "ERROR"

                # Employee_Reporting
                elif sheet_name == "Employee_Reporting":
                    emp_tally = normalized_dict["employee_tally_id"]["value"]
                    mgr_tally = normalized_dict["manager_tally_id"]["value"]
                    rel = normalized_dict["relationship"]["value"]

                    emp_exists = (emp_tally in existing_employees) or (emp_tally in file_employees)
                    mgr_exists = (mgr_tally in existing_employees) or (mgr_tally in file_employees)
                    if not emp_exists:
                        row_codes.append("REFERENCE_NOT_FOUND")
                        row_messages.append(
                            {
                                "field": "employee_tally_id",
                                "code": "REFERENCE_NOT_FOUND",
                                "message": f"Employee {emp_tally} not found",
                            }
                        )
                        row_status = "ERROR"
                    if not mgr_exists:
                        row_codes.append("REFERENCE_NOT_FOUND")
                        row_messages.append(
                            {
                                "field": "manager_tally_id",
                                "code": "REFERENCE_NOT_FOUND",
                                "message": f"Manager {mgr_tally} not found",
                            }
                        )
                        row_status = "ERROR"

                    emp_role = (
                        file_employees_roles.get(emp_tally)
                        if emp_tally in file_employees_roles
                        else (
                            existing_employees[emp_tally].role
                            if emp_tally in existing_employees
                            else None
                        )
                    )
                    mgr_role = (
                        file_employees_roles.get(mgr_tally)
                        if mgr_tally in file_employees_roles
                        else (
                            existing_employees[mgr_tally].role
                            if mgr_tally in existing_employees
                            else None
                        )
                    )

                    # Links for validation: active DB links, excluding any supervisor link being replaced for this employee
                    links_for_validation = [
                        link
                        for link in active_db_reporting_links
                        if not (
                            rel == "SUPERVISOR" and link[0] == emp_tally and link[2] == "SUPERVISOR"
                        )
                    ]

                    if emp_exists and mgr_exists and rel:
                        try:
                            validate_reporting_link(
                                existing_links=links_for_validation,
                                employee_id=emp_tally,
                                manager_id=mgr_tally,
                                relationship=rel,
                                employee_role=emp_role,
                                manager_role=mgr_role,
                            )
                        except HierarchyRuleViolation as e:
                            row_codes.append(e.code)
                            row_messages.append(
                                {
                                    "field": "relationship",
                                    "code": e.code,
                                    "message": e.message,
                                }
                            )
                            row_status = "ERROR"

                    if rel == "SUPERVISOR" and emp_tally in existing_employees:
                        emp_obj = existing_employees[emp_tally]
                        active_sup = existing_active_supervisors.get(emp_obj.id)
                        if active_sup:
                            old_mgr = next(
                                (
                                    e
                                    for e in existing_employees.values()
                                    if e.id == active_sup.manager_id
                                ),
                                None,
                            )
                            old_mgr_tally = (
                                old_mgr.tally_id if old_mgr else str(active_sup.manager_id)
                            )
                            if old_mgr_tally == mgr_tally:
                                row_action = "UNCHANGED"
                            else:
                                row_action = "UPDATED"
                                row_diff["manager_tally_id"] = {
                                    "old": old_mgr_tally,
                                    "new": mgr_tally,
                                    "description": f"supervisor {old_mgr_tally} -> {mgr_tally}",
                                }
                        else:
                            rep_key = (
                                (emp_obj.id, existing_employees[mgr_tally].id, rel)
                                if mgr_tally in existing_employees
                                else None
                            )
                            if rep_key and rep_key in existing_reporting:
                                existing_line = existing_reporting[rep_key]
                                if getattr(existing_line, "is_active", True):
                                    row_action = "UNCHANGED"
                                else:
                                    row_action = "REACTIVATED"
                            else:
                                row_action = "NEW"
                    elif emp_tally in existing_employees and mgr_tally in existing_employees:
                        emp_obj = existing_employees[emp_tally]
                        mgr_obj = existing_employees[mgr_tally]
                        if emp_obj and mgr_obj and rel:
                            rep_key = (emp_obj.id, mgr_obj.id, rel)
                            if rep_key in existing_reporting:
                                existing_line = existing_reporting[rep_key]
                                if getattr(existing_line, "is_active", True):
                                    row_action = "UNCHANGED"
                                else:
                                    row_action = "REACTIVATED"
                            else:
                                row_action = "NEW"
                    else:
                        row_action = "NEW"

                # Employee_Salary
                elif sheet_name == "Employee_Salary":
                    tally_id = normalized_dict["tally_id"]["value"]
                    eff_from = normalized_dict["effective_from"]["value"]
                    if not eff_from:
                        eff_from = compute_next_payroll_month_start(site_today())
                        normalized_dict["effective_from"]["value"] = eff_from

                    emp_exists = (tally_id in existing_employees) or (tally_id in file_employees)
                    if not emp_exists:
                        row_codes.append("REFERENCE_NOT_FOUND")
                        row_messages.append(
                            {
                                "field": "tally_id",
                                "code": "REFERENCE_NOT_FOUND",
                                "message": f"Employee {tally_id} not found for salary structure",
                            }
                        )
                        row_status = "ERROR"
                    else:
                        emp_obj = existing_employees.get(tally_id)
                        if emp_obj:
                            sal_key = (emp_obj.id, eff_from)
                            if sal_key in existing_salaries:
                                sal = existing_salaries[sal_key]
                                for s_field in (
                                    "standard_hours",
                                    "basic_salary",
                                    "special_allowance",
                                    "fixed_ot_amount",
                                    "bonus",
                                    "telephone_allowance",
                                    "housing_transport_allowance",
                                ):
                                    act = normalized_dict[s_field]["action"]
                                    new_v = normalized_dict[s_field]["value"]
                                    old_v = getattr(sal, s_field)
                                    if act == "SET" and new_v != old_v:
                                        row_action = "UPDATED"
                                        row_diff[s_field] = {"old": str(old_v), "new": str(new_v)}
                                if not row_diff:
                                    row_action = "UNCHANGED"

                # Public_Holidays
                elif sheet_name == "Public_Holidays":
                    h_date = normalized_dict["holiday_date"]["value"]
                    h_country = normalized_dict["country"]["value"]
                    h_name = normalized_dict["holiday_name"]["value"]
                    h_tent = normalized_dict.get("is_tentative", {}).get("value")
                    if (h_date, h_country) in existing_holidays:
                        h = existing_holidays[(h_date, h_country)]
                        if h_name != h.name:
                            row_action = "UPDATED"
                            row_diff["holiday_name"] = {"old": h.name, "new": h_name}
                        if h_tent is not None and bool(h_tent) != h.is_tentative:
                            row_action = "UPDATED"
                            row_diff["is_tentative"] = {
                                "old": str(h.is_tentative),
                                "new": str(bool(h_tent)),
                            }
                        if row_action != "UPDATED":
                            row_action = "UNCHANGED"
                    elif h_date and h_country:
                        # A new holiday date changes OT2 for attendance already paid (Batch 10 C).
                        h_day = to_date_obj(h_date)
                        if h_day and await locked_attendance_dates(session, h_country, [h_day]):
                            row_codes.append("HOLIDAY_PAYROLL_LOCKED")
                            row_messages.append(
                                {
                                    "field": "holiday_date",
                                    "code": "HOLIDAY_PAYROLL_LOCKED",
                                    "message": (
                                        f"Payroll is approved for {h_day} and there is attendance "
                                        "on that date, so a holiday can't be added there."
                                    ),
                                }
                            )
                            row_status = "ERROR"

                # Leave (validated like the Admin leave import, plus dates and overlaps)
                elif sheet_name == "Leave":
                    lv_tally = normalized_dict["tally_id"]["value"]
                    lv_from = to_date_obj(normalized_dict["from_date"]["value"])
                    lv_to = to_date_obj(normalized_dict["to_date"]["value"])
                    lv_type = normalized_dict["leave_type"]["value"]
                    lv_status = (normalized_dict["status"]["value"] or "APPROVED").upper()
                    if lv_tally and not (
                        lv_tally in existing_employees or lv_tally in file_employees
                    ):
                        row_codes.append("REFERENCE_NOT_FOUND")
                        row_messages.append(
                            {
                                "field": "tally_id",
                                "code": "REFERENCE_NOT_FOUND",
                                "message": f"Employee {lv_tally} not found",
                            }
                        )
                        row_status = "ERROR"
                    if lv_from and lv_to and lv_to < lv_from:
                        row_codes.append("INVALID_DATE_RANGE")
                        row_messages.append(
                            {
                                "field": "to_date",
                                "code": "INVALID_DATE_RANGE",
                                "message": "to_date is before from_date",
                            }
                        )
                        row_status = "ERROR"
                    elif lv_tally and lv_from and lv_to:
                        same = next(
                            (
                                lv
                                for lv in existing_leaves.get(lv_tally, [])
                                if lv.from_date == lv_from
                                and lv.to_date == lv_to
                                and lv.leave_type == lv_type
                            ),
                            None,
                        )
                        if same is not None:
                            # Re-importing the same leave changes nothing.
                            row_action = "UNCHANGED"
                        else:
                            clash = next(
                                (
                                    lv
                                    for lv in existing_leaves.get(lv_tally, [])
                                    if lv.from_date <= lv_to and lv.to_date >= lv_from
                                ),
                                None,
                            )
                            file_clash = any(
                                f <= lv_to and t >= lv_from and other_row != r_idx
                                for f, t, other_row in file_leaves.get(lv_tally, [])
                            )
                            if clash is not None or file_clash:
                                where = (
                                    f"existing {clash.status.lower()} leave "
                                    f"{clash.from_date}..{clash.to_date}"
                                    if clash is not None
                                    else "another row in this file"
                                )
                                row_codes.append("LEAVE_OVERLAP")
                                row_messages.append(
                                    {
                                        "field": "from_date",
                                        "code": "LEAVE_OVERLAP",
                                        "message": f"Overlaps {where}",
                                    }
                                )
                                row_status = "ERROR"
                            file_leaves[lv_tally].append((lv_from, lv_to, r_idx))
                    normalized_dict["status"] = {"value": lv_status, "action": "SET"}

                # Company_Settings
                elif sheet_name == "Company_Settings":
                    s_key = normalized_dict["setting_key"]["value"]
                    s_country = normalized_dict["country"]["value"]
                    s_eff = normalized_dict["effective_from"]["value"]
                    s_val = normalized_dict["value"]["value"]
                    if s_key in RETIRED_SETTING_KEYS:
                        # Old workbooks still carry the company default password: not an
                        # error, the row is simply not imported (owner, 2 Dec 2026).
                        row_action = "SKIPPED"
                        row_codes.append("SETTING_RETIRED")
                        row_messages.append(
                            {
                                "field": "setting_key",
                                "code": "SETTING_RETIRED",
                                "message": (
                                    "Not imported: the company default password is set in "
                                    "Settings > Passwords (DEC-74). This row is skipped; you "
                                    "can delete it."
                                ),
                            }
                        )
                        if row_status == "OK":
                            row_status = "WARNING"
                    elif _setting_value_problem(s_key, s_val):
                        row_status = "ERROR"
                        row_codes.append("INVALID_SETTING_VALUE")
                        row_messages.append(
                            {
                                "field": "value",
                                "code": "INVALID_SETTING_VALUE",
                                "message": _setting_value_problem(s_key, s_val) or "",
                            }
                        )
                    elif (s_key, s_country, s_eff) in existing_settings:
                        s_obj = existing_settings[(s_key, s_country, s_eff)]
                        # Compare json string or raw
                        if not _same_value(s_val, s_obj.value):
                            row_action = "UPDATED"
                            row_diff["value"] = {"old": str(s_obj.value), "new": str(s_val)}
                        else:
                            row_action = "UNCHANGED"

                # Time_Rules (DEC-71: levels; worksites and employee columns)
                elif sheet_name == "Time_Rules":
                    r_name = normalized_dict["rule_name"]["value"]
                    r_start = normalized_dict["start_date"]["value"]

                    tr_errs: list[tuple[str, str, str]] = []
                    tr_error = tr_errs.append

                    tr_vals = {k: v.get("value") for k, v in normalized_dict.items()}
                    r_scope, r_level, tr_problem = time_rule_scope(tr_vals)
                    if tr_problem:
                        tr_error(tr_problem)

                    scope_emp_id = None
                    r_person = tr_vals.get("employee") or tr_vals.get("scope_id")
                    if r_scope == "EMPLOYEE":
                        tally_key = str(r_person or "").strip()
                        if not tally_key:
                            tr_error(
                                (
                                    "employee",
                                    "REQUIRED_VALUE_MISSING",
                                    "EMPLOYEE rules need the employee's Tally ID",
                                )
                            )
                        elif tally_key in existing_employees:
                            scope_emp_id = existing_employees[tally_key].id
                        elif tally_key not in file_employees:
                            tr_error(
                                (
                                    "employee",
                                    "REFERENCE_NOT_FOUND",
                                    f"Time rule employee {tally_key} not found",
                                )
                            )
                    if r_scope == "WORKSITES":
                        jobs = split_job_numbers(tr_vals.get("worksites"))
                        if not jobs:
                            tr_error(
                                (
                                    "worksites",
                                    "REQUIRED_VALUE_MISSING",
                                    "WORKSITES rules need job numbers",
                                )
                            )
                        for job in jobs:
                            if job not in existing_worksites and job not in file_worksites:
                                tr_error(
                                    (
                                        "worksites",
                                        "REFERENCE_NOT_FOUND",
                                        f"Worksite {job} not found",
                                    )
                                )

                    # The company default must set all five planned points (owner, 1 Dec).
                    tr_view = SimpleNamespace(
                        scope_type=r_scope,
                        end_date=tr_vals.get("end_date"),
                        **{k: tr_vals.get(k) for k in DEFAULT_RULE_FIELDS},
                    )
                    tr_missing = missing_default_fields(tr_view)
                    if tr_missing:
                        tr_error(
                            (
                                tr_missing[0],
                                "DEFAULT_RULE_INCOMPLETE",
                                "The company default rule (COMPANY_DEFAULT, no end date) must set "
                                "all five planned times; missing: " + ", ".join(tr_missing),
                            )
                        )

                    for tr_field, tr_code, tr_msg in tr_errs:
                        row_codes.append(tr_code)
                        row_messages.append({"field": tr_field, "code": tr_code, "message": tr_msg})
                        row_status = "ERROR"

                    tr_key = (r_name, r_scope, scope_emp_id, r_start)
                    if tr_key in existing_time_rules:
                        row_action = "UNCHANGED"

                # Worksites
                elif sheet_name == "Worksites":
                    job_num = normalized_dict.get("job_number", {}).get("value")
                    # Format check
                    jn_err = validate_worksite_job_number(job_num)
                    if jn_err:
                        row_codes.append(jn_err)
                        row_messages.append(
                            {
                                "field": "job_number",
                                "code": jn_err,
                                "message": (
                                    f"Job number '{job_num}' must match 2 digits + letter (A/B/C) + 5 digits "
                                    "without hyphens, slashes, or combined formats."
                                ),
                            }
                        )
                        row_status = "ERROR"

                    # Group check
                    g_code = normalized_dict.get("group_code", {}).get("value")
                    if g_code and g_code not in existing_groups and g_code not in file_groups:
                        row_codes.append("FOREIGN_KEY_MISSING")
                        row_messages.append(
                            {
                                "field": "group_code",
                                "code": "FOREIGN_KEY_MISSING",
                                "message": f"Group {g_code} not found.",
                            }
                        )
                        row_status = "ERROR"

                    # Zone check
                    z_code = normalized_dict.get("zone_code", {}).get("value")
                    if z_code and z_code not in existing_zones and z_code not in file_zones:
                        row_codes.append("FOREIGN_KEY_MISSING")
                        row_messages.append(
                            {
                                "field": "zone_code",
                                "code": "FOREIGN_KEY_MISSING",
                                "message": f"Zone {z_code} not found.",
                            }
                        )
                        row_status = "ERROR"

                    # Optional boundary polygon validation
                    ws_poly_entry = normalized_dict.get("boundary_polygon", {})
                    ws_parsed_poly: dict[str, Any] | None = None
                    if ws_poly_entry.get("action") == "SET" and ws_poly_entry.get("value"):
                        ws_parsed_poly, ws_poly_err = parse_boundary_polygon(ws_poly_entry["value"])
                        if ws_poly_err:
                            row_codes.append("INVALID_POLYGON")
                            row_messages.append(
                                {
                                    "field": "boundary_polygon",
                                    "code": "INVALID_POLYGON",
                                    "message": ws_poly_err,
                                }
                            )
                            row_status = "ERROR"
                        else:
                            normalized_dict["boundary_polygon"]["value"] = ws_parsed_poly
                            ws_country = (normalized_dict.get("country") or {}).get("value")
                            row_status = _flag_boundary_country(
                                ws_parsed_poly,
                                ws_country or deployment_country,
                                row_codes,
                                row_messages,
                                row_status,
                                allow_outside,
                            )

                    if job_num and job_num in existing_worksites:
                        ws_obj = existing_worksites[job_num]
                        if not ws_obj.is_active:
                            row_action = "REACTIVATED"
                        for field_name in (
                            "job_name",
                            "renewal_reference",
                            "customer_type",
                            "contract_start_date",
                            "contract_end_date",
                            "labour_budget_amount",
                        ):
                            act = normalized_dict.get(field_name, {}).get("action")
                            new_v = normalized_dict.get(field_name, {}).get("value")
                            attr_name = (
                                "budget_amount"
                                if field_name == "labour_budget_amount"
                                else "start_date"
                                if field_name == "contract_start_date"
                                else "end_date"
                                if field_name == "contract_end_date"
                                else field_name
                            )
                            old_v = getattr(ws_obj, attr_name, None)
                            if act == "CLEAR" and old_v is not None:
                                row_action = "UPDATED"
                                row_diff[field_name] = {"old": str(old_v), "new": None}
                            elif (
                                act == "SET" and new_v is not None and not _same_value(new_v, old_v)
                            ):
                                row_action = "UPDATED"
                                row_diff[field_name] = {
                                    "old": str(old_v) if old_v is not None else None,
                                    "new": str(new_v),
                                }
                        if ws_parsed_poly is not None and _same_boundary(
                            ws_obj.boundary, ws_parsed_poly
                        ):
                            # The same polygon: not rewritten, so phones aren't sent it again.
                            normalized_dict["boundary_polygon"]["value"] = None
                        elif ws_parsed_poly is not None:
                            row_action = "UPDATED"
                            pts_n = max(len(ws_parsed_poly["coordinates"][0]) - 1, 0)
                            row_diff["boundary_polygon"] = {
                                "old": "set" if ws_obj.boundary is not None else "unset",
                                "new": f"polygon ({pts_n} pts)",
                            }
                        if row_action != "REACTIVATED" and not row_diff:
                            row_action = "UNCHANGED"

                # Job_Items
                elif sheet_name == "Job_Items":
                    j_num = normalized_dict.get("job_number", {}).get("value")
                    sub_code = normalized_dict.get("sub_item_code", {}).get("value")

                    # FK check to worksite
                    if j_num and j_num not in existing_worksites and j_num not in file_worksites:
                        row_codes.append("FOREIGN_KEY_MISSING")
                        row_messages.append(
                            {
                                "field": "job_number",
                                "code": "FOREIGN_KEY_MISSING",
                                "message": f"Worksite {j_num} not found.",
                            }
                        )
                        row_status = "ERROR"

                    # Free-text frequency normalization
                    raw_freq = raw_dict.get("frequency_unit")
                    freq_res = normalize_frequency_text(raw_freq)
                    if freq_res:
                        f_unit, f_occ, f_int = freq_res
                        normalized_dict["frequency_unit"]["value"] = f_unit
                        normalized_dict["occurrences_per_period"]["value"] = f_occ
                        normalized_dict["period_interval"]["value"] = f_int

                    ws_id = (
                        existing_worksites[j_num].id
                        if j_num and j_num in existing_worksites
                        else None
                    )
                    if ws_id and (ws_id, sub_code) in existing_job_items:
                        ji_obj = existing_job_items[(ws_id, sub_code)]
                        if not ji_obj.is_active:
                            row_action = "REACTIVATED"
                        for field_name in (
                            "staff_grade_description",
                            "planned_grade_code",
                            "frequency_unit",
                            "occurrences_per_period",
                            "period_interval",
                            "required_staff_count",
                            "hours_per_occurrence_per_staff",
                            "deployment_type",
                            "break_override_minutes",
                        ):
                            act = normalized_dict.get(field_name, {}).get("action")
                            new_v = normalized_dict.get(field_name, {}).get("value")
                            old_v = getattr(ji_obj, field_name, None)
                            if act == "CLEAR" and old_v is not None:
                                row_action = "UPDATED"
                                row_diff[field_name] = {"old": str(old_v), "new": None}
                            elif (
                                act == "SET" and new_v is not None and not _same_value(new_v, old_v)
                            ):
                                row_action = "UPDATED"
                                row_diff[field_name] = {
                                    "old": str(old_v) if old_v is not None else None,
                                    "new": str(new_v),
                                }
                        if row_action != "REACTIVATED" and not row_diff:
                            row_action = "UNCHANGED"

                elif sheet_name == "Salary_Revisions":
                    rev_code = normalized_dict.get("revision_code", {}).get("value")
                    if rev_code and rev_code in existing_revisions:
                        rev_obj = existing_revisions[rev_code]
                        for field_name, model_attr in (
                            ("revision_name", "name"),
                            ("country", "country"),
                            ("effective_from", "effective_from"),
                            ("status", "status"),
                            ("notes", "notes"),
                        ):
                            act = normalized_dict.get(field_name, {}).get("action")
                            new_v = normalized_dict.get(field_name, {}).get("value")
                            old_v = getattr(rev_obj, model_attr)
                            if act == "CLEAR" and old_v is not None:
                                row_action = "UPDATED"
                                row_diff[field_name] = {"old": str(old_v), "new": None}
                            elif act == "SET" and new_v is not None:
                                if model_attr == "effective_from":
                                    old_str = (
                                        old_v.isoformat()
                                        if old_v is not None and hasattr(old_v, "isoformat")
                                        else str(old_v or "")
                                    )
                                    new_str = (
                                        new_v.isoformat()
                                        if hasattr(new_v, "isoformat")
                                        else str(new_v)
                                    )
                                    if old_str != new_str:
                                        row_action = "UPDATED"
                                        row_diff[field_name] = {"old": old_str, "new": new_str}
                                elif model_attr == "status":
                                    norm_new_status = (
                                        "ACTIVE"
                                        if str(new_v).upper() in ("APPROVED", "ACTIVE")
                                        else str(new_v).upper()
                                    )
                                    norm_old_status = (
                                        "ACTIVE"
                                        if str(old_v).upper() in ("APPROVED", "ACTIVE")
                                        else str(old_v).upper()
                                    )
                                    if norm_new_status != norm_old_status:
                                        row_action = "UPDATED"
                                        row_diff[field_name] = {
                                            "old": str(old_v),
                                            "new": str(new_v),
                                        }
                                else:
                                    if str(old_v or "") != str(new_v):
                                        row_action = "UPDATED"
                                        row_diff[field_name] = {
                                            "old": str(old_v) if old_v is not None else None,
                                            "new": str(new_v),
                                        }
                        if not row_diff:
                            row_action = "UNCHANGED"
                    else:
                        row_action = "NEW"

                elif sheet_name == "Worksite_Supervisors":
                    ws_job = normalized_dict.get("job_number", {}).get("value")
                    sup_tally = normalized_dict.get("supervisor_tally_id", {}).get("value")
                    ws_job = str(ws_job).strip() if ws_job is not None else None
                    sup_tally = str(sup_tally).strip() if sup_tally is not None else None
                    ws_exists = ws_job in existing_worksites or ws_job in file_worksites
                    sup_exists = sup_tally in existing_employees or sup_tally in file_employees
                    if ws_job and not ws_exists:
                        row_codes.append("REFERENCE_NOT_FOUND")
                        row_messages.append(
                            {
                                "field": "job_number",
                                "code": "REFERENCE_NOT_FOUND",
                                "message": f"Worksite {ws_job} not found",
                            }
                        )
                        row_status = "ERROR"
                    if sup_tally and not sup_exists:
                        row_codes.append("REFERENCE_NOT_FOUND")
                        row_messages.append(
                            {
                                "field": "supervisor_tally_id",
                                "code": "REFERENCE_NOT_FOUND",
                                "message": f"Employee {sup_tally} not found",
                            }
                        )
                        row_status = "ERROR"
                    sup_role = (
                        file_employees_roles.get(sup_tally)
                        if sup_tally in file_employees_roles
                        else (
                            existing_employees[sup_tally].role
                            if sup_tally in existing_employees
                            else None
                        )
                    )
                    if sup_exists and (sup_role or "").upper() != "SUPERVISOR":
                        row_codes.append("NOT_A_SUPERVISOR")
                        row_messages.append(
                            {
                                "field": "supervisor_tally_id",
                                "code": "NOT_A_SUPERVISOR",
                                "message": (
                                    f"Employee {sup_tally} has role {sup_role or 'none'}; "
                                    "only a SUPERVISOR can be assigned to a worksite"
                                ),
                            }
                        )
                        row_status = "ERROR"
                    if (
                        sup_tally in existing_employees
                        and sup_tally not in file_employees
                        and not existing_employees[sup_tally].is_active
                    ):
                        row_codes.append("EMPLOYEE_INACTIVE")
                        row_messages.append(
                            {
                                "field": "supervisor_tally_id",
                                "code": "EMPLOYEE_INACTIVE",
                                "message": f"Employee {sup_tally} is deactivated",
                            }
                        )
                        row_status = "ERROR"
                    row_action = "NEW"
                    if ws_job in existing_worksites and sup_tally in existing_employees:
                        pair = (
                            existing_worksites[ws_job].id,
                            existing_employees[sup_tally].id,
                        )
                        existing_ws_sup = existing_worksite_supervisors.get(pair)
                        if existing_ws_sup is not None:
                            row_action = "UNCHANGED" if existing_ws_sup.is_active else "REACTIVATED"

                elif sheet_name == "Salary_Revision_Lines":
                    rev_code = normalized_dict.get("revision_code", {}).get("value")
                    grade_code = normalized_dict.get("grade_code", {}).get("value")

                    # Check FK to Salary_Revisions
                    rev_exists = (rev_code in existing_revisions) or (rev_code in file_revisions)
                    if not rev_exists:
                        row_codes.append("FOREIGN_KEY_MISSING")
                        row_messages.append(
                            {
                                "field": "revision_code",
                                "code": "FOREIGN_KEY_MISSING",
                                "message": f"Salary revision '{rev_code}' not found.",
                            }
                        )
                        row_status = "ERROR"

                    rev_obj = existing_revisions.get(rev_code) if rev_code else None
                    line_obj = (
                        existing_revision_lines.get((rev_obj.id, grade_code))
                        if rev_obj and grade_code
                        else None
                    )
                    if line_obj:
                        for field_name in (
                            "grade_group_title",
                            "basic_salary",
                            "special_allowance",
                            "fixed_ot_amount",
                            "bonus",
                            "visa_provision",
                            "air_ticket_provision",
                            "uniform_provision",
                            "medical_provision",
                            "accommodation_provision",
                            "transportation_provision",
                            "telephone_allowance",
                            "housing_transport_allowance",
                        ):
                            act = normalized_dict.get(field_name, {}).get("action")
                            new_v = normalized_dict.get(field_name, {}).get("value")
                            old_v = getattr(line_obj, field_name)
                            if act == "CLEAR" and old_v is not None:
                                row_action = "UPDATED"
                                row_diff[field_name] = {"old": str(old_v), "new": None}
                            elif act == "SET" and new_v is not None:
                                if field_name == "grade_group_title":
                                    if str(old_v or "") != str(new_v):
                                        row_action = "UPDATED"
                                        row_diff[field_name] = {
                                            "old": str(old_v) if old_v is not None else None,
                                            "new": str(new_v),
                                        }
                                else:
                                    if Decimal(str(new_v)) != Decimal(str(old_v or 0)):
                                        row_action = "UPDATED"
                                        row_diff[field_name] = {
                                            "old": str(old_v),
                                            "new": str(new_v),
                                        }
                        if not row_diff:
                            row_action = "UNCHANGED"
                    else:
                        row_action = "NEW"

                # Tally counts
                if row_status == "ERROR":
                    counts["ERROR"] += 1
                    sheet_counts[sheet_name]["errors"] += 1
                elif row_status == "WARNING":
                    counts["WARNING"] += 1
                    sheet_counts[sheet_name]["warnings"] += 1

                if row_status != "ERROR":
                    counts[row_action] += 1
                    sheet_counts[sheet_name][row_action.lower()] += 1

                ir = ImportRow(
                    batch_id=batch.id,
                    sheet=sheet_name,
                    row_number=r_idx,
                    natural_key=natural_key_str,
                    action=row_action,
                    status=row_status,
                    codes=row_codes,
                    messages=row_messages,
                    diff=to_json_serializable(row_diff),
                    normalized=to_json_serializable(
                        {
                            k: v["value"]
                            for k, v in normalized_dict.items()
                            if v["value"] is not None
                        }
                    ),
                    raw_row={k: str(v) for k, v in raw_dict.items() if v is not None},
                )
                if is_secret_import_row(ir.sheet, ir.natural_key, ir.normalized):
                    # A retired default password from an old workbook: never stored.
                    ir.normalized, ir.raw_row, ir.diff = masked_import_payload(
                        ir.normalized, ir.raw_row, ir.diff
                    )
                session.add(ir)
                preview_rows_made.append(ir)

        # F1 (owner, 2 Dec 2026): a new worksite gets a warning listing the active Worksites
        # time rules of its job kind that it won't be in (rules this file's Time_Rules sheet
        # already gives it are left out).
        added = await ImportService._warn_new_sites_outside_time_rules(session, preview_rows_made)
        counts["WARNING"] += added
        if added:
            sheet_counts["Worksites"]["warnings"] += added
        # DEC-73: a supervisor whose country differs from the worksite's (a warning only).
        added = await ImportService._warn_country_mismatch(session, preview_rows_made)
        counts["WARNING"] += added
        if added and "Worksite_Supervisors" in sheet_counts:
            sheet_counts["Worksite_Supervisors"]["warnings"] += added

        # Batch summary
        can_commit = counts["ERROR"] == 0 and total_rows > 0
        batch.summary = {
            "total_rows": total_rows,
            "skipped_comment_rows": skipped_comment_rows,
            "counts": counts,
            "sheet_counts": sheet_counts,
            "can_commit": can_commit,
            "selected_sheets": selected_sheets,
        }
        await session.flush()

        # Fetch preview rows to return
        rows_stmt = (
            select(ImportRow)
            .where(ImportRow.batch_id == batch.id)
            .order_by(ImportRow.sheet.asc(), ImportRow.row_number.asc())
            .limit(200)
        )
        rows_res = await session.execute(rows_stmt)
        preview_rows = [ImportRowRead.model_validate(r) for r in rows_res.scalars().all()]

        return ImportPreviewResponse(
            batch_id=batch.id,
            filename=filename,
            template_version="v1.0",
            status=batch.status,
            can_commit=can_commit,
            summary=batch.summary,
            rows=preview_rows,
            filtered_total=total_rows,
        )

    @staticmethod
    async def commit_batch(
        session: AsyncSession,
        batch_id: UUID,
        user_id: UUID,
        actor_role: str = "ADMIN",
    ) -> ImportCommitResponse:
        """Atomic commit of all rows in the batch in strict dependency order.

        The batch row is locked first (audit 2026-12-09 M4): a second commit of the same batch
        (a double click, two tabs) waits, then finds it COMMITTED and changes nothing."""
        b_stmt = (
            select(ImportBatch)
            .where(ImportBatch.id == batch_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        b_res = await session.execute(b_stmt)
        batch = b_res.scalar_one_or_none()
        if not batch:
            raise ValueError(f"Import batch {batch_id} not found")

        if batch.status == "COMMITTED":
            return ImportCommitResponse(
                batch_id=batch.id,
                status=batch.status,
                committed_at=batch.committed_at or datetime.now(UTC),
                summary=batch.summary,
                country_corrections=_country_corrections(batch.summary),
                accounts_on_default_password=await on_default_count(
                    session, await ImportService.batch_tally_ids(session, batch.id)
                ),
                default_password_set=await get_default_password(session) is not None,
            )

        # Check errors
        err_stmt = select(ImportRow).where(
            ImportRow.batch_id == batch_id, ImportRow.status == "ERROR"
        )
        err_res = await session.execute(err_stmt)
        if err_res.scalars().first() is not None:
            raise ValueError("Cannot commit batch containing errors")

        # Load all rows for this batch grouped by sheet
        rows_stmt = (
            select(ImportRow)
            .where(ImportRow.batch_id == batch_id)
            .order_by(ImportRow.row_number.asc())
        )
        rows_res = await session.execute(rows_stmt)
        all_rows = list(rows_res.scalars().all())

        sheet_to_rows: dict[str, list[ImportRow]] = defaultdict(list)
        for r in all_rows:
            sheet_to_rows[r.sheet].append(r)

        # Order of execution: Groups, Zones, Accommodations, Employees, Reporting, Salary, Holidays, Settings, TimeRules
        # 1. Groups
        for r in sheet_to_rows.get("Groups", []):
            if r.action in ("NEW", "UPDATED", "REACTIVATED"):
                code = r.normalized.get("group_code")
                name = r.normalized.get("group_name")
                stmt = select(Group).where(Group.code == code)
                existing = (await session.execute(stmt)).scalar_one_or_none()
                if existing:
                    if name:
                        existing.name = name
                    existing.is_active = True
                else:
                    session.add(Group(code=code, name=name))

        await session.flush()

        # 2. Zones
        for r in sheet_to_rows.get("Zones", []):
            if r.action in ("NEW", "UPDATED", "REACTIVATED"):
                code = r.normalized.get("zone_code")
                name = r.normalized.get("zone_name")
                stmt = select(Zone).where(Zone.code == code)
                existing = (await session.execute(stmt)).scalar_one_or_none()
                if existing:
                    if name:
                        existing.name = name
                    existing.is_active = True
                else:
                    session.add(Zone(code=code, name=name))

        await session.flush()

        # 3. Accommodations
        acc_polygons_to_apply: list[tuple[Accommodation, dict[str, Any]]] = []
        for r in sheet_to_rows.get("Accommodations", []):
            if r.action in ("NEW", "UPDATED", "REACTIVATED"):
                acc_code = r.normalized.get("accommodation_code")
                stmt = select(Accommodation).where(Accommodation.accommodation_code == acc_code)
                existing = (await session.execute(stmt)).scalar_one_or_none()
                if existing:
                    for field_name in ("name", "address"):
                        if field_name in r.normalized:
                            setattr(existing, field_name, r.normalized[field_name])
                    existing.is_active = True
                    target_acc = existing
                else:
                    target_acc = Accommodation(
                        accommodation_code=acc_code,
                        name=r.normalized.get("name"),
                        address=r.normalized.get("address"),
                    )
                    session.add(target_acc)
                poly = r.normalized.get("boundary_polygon")
                if isinstance(poly, dict):
                    acc_polygons_to_apply.append((target_acc, poly))

        await session.flush()

        for target_acc, poly in acc_polygons_to_apply:
            await JobsService.update_accommodation_boundary(
                session=session,
                accommodation_id=target_acc.id,
                geojson_dict=poly,
                actor_user_id=user_id,
                actor_role="ADMIN",
            )

        # 4. Employees & Documents & Web Roles User Provisioning
        acc_map = {
            a.accommodation_code: a.id
            for a in (await session.execute(select(Accommodation))).scalars().all()
        }
        # Employees that may need an account (made after the loop, awaiting a first password).
        account_candidates: list[Employee] = []
        # Countries corrected (DEC-87), listed in the result so a correction is never silent.
        country_corrections: list[dict[str, Any]] = []

        for r in sheet_to_rows.get("Employees", []):
            if r.action in ("NEW", "UPDATED", "REACTIVATED"):
                t_id = r.normalized.get("tally_id")
                stmt = select(Employee).where(Employee.tally_id == t_id)
                emp = (await session.execute(stmt)).scalar_one_or_none()

                acc_code = r.normalized.get("accommodation_code")
                acc_self = acc_code == SELF_ACCOMMODATION
                acc_id = acc_map.get(acc_code) if acc_code and not acc_self else None

                if emp:
                    # Not "country": an existing worker moves only on their Profile (DEC-86);
                    # a country entered by mistake is corrected below (DEC-87).
                    for f in (
                        "name",
                        "role",
                        "grade_code",
                        "staff_grade_description",
                        "weekly_off_day",
                        "is_driver",
                        "phone",
                        "email",
                    ):
                        if f in r.normalized:
                            setattr(emp, f, r.normalized[f])
                    if "join_date" in r.normalized:
                        emp.join_date = to_date_obj(r.normalized["join_date"])
                    if "employment_end_date" in r.normalized:
                        emp.employment_end_date = to_date_obj(r.normalized["employment_end_date"])
                    if acc_id is not None:
                        emp.accommodation_id = acc_id
                    elif acc_self:
                        emp.accommodation_id = None  # moved out of company accommodation
                    emp.is_active = True
                    new_country = r.normalized.get("country")
                    if COUNTRY_CORRECTED in (r.codes or []) and new_country != emp.country:
                        country_corrections.append(
                            await _import_country_correction(
                                session, emp, str(new_country), batch, user_id, actor_role
                            )
                        )
                else:
                    emp = Employee(
                        tally_id=t_id,
                        name=r.normalized.get("name"),
                        role=r.normalized.get("role"),
                        grade_code=r.normalized.get("grade_code"),
                        staff_grade_description=r.normalized.get("staff_grade_description"),
                        country=r.normalized.get("country", "AE"),
                        weekly_off_day=r.normalized.get("weekly_off_day"),
                        is_driver=bool(r.normalized.get("is_driver", False)),
                        phone=r.normalized.get("phone"),
                        email=r.normalized.get("email"),
                        accommodation_id=acc_id,
                        join_date=to_date_obj(r.normalized.get("join_date")),
                        employment_end_date=to_date_obj(r.normalized.get("employment_end_date")),
                    )
                    session.add(emp)

                await session.flush()

                # Document validity records
                doc_cols = {
                    "visa_expiry_date": "VISA",
                    "passport_expiry_date": "PASSPORT",
                    "emirates_id_expiry_date": "EMIRATES_ID",
                    "labour_card_expiry_date": "LABOUR_CARD",
                    "driving_licence_expiry_date": "DRIVING_LICENCE",
                }
                for col_name, doc_type in doc_cols.items():
                    exp_date = to_date_obj(r.normalized.get(col_name))
                    if exp_date:
                        d_stmt = select(EmployeeDocument).where(
                            EmployeeDocument.employee_id == emp.id,
                            EmployeeDocument.document_type == doc_type,
                        )
                        doc_rec = (await session.execute(d_stmt)).scalar_one_or_none()
                        if doc_rec:
                            doc_rec.expiry_date = exp_date
                            doc_rec.is_active = True
                        else:
                            session.add(
                                EmployeeDocument(
                                    employee_id=emp.id,
                                    document_type=doc_type,
                                    expiry_date=exp_date,
                                    is_active=True,
                                )
                            )

                account_candidates.append(emp)

        await session.flush()
        # Every role, workers included, gets an account on the company default password, to be
        # changed at the first sign-in (owner, 7 Dec 2026). Phones don't create accounts.
        await create_accounts_on_default(session, account_candidates)

        # 5. Employee_Reporting
        all_emps = (await session.execute(select(Employee))).scalars().all()
        emp_id_map = {e.tally_id: e.id for e in all_emps}
        emp_obj_map = {e.id: e for e in all_emps}

        for r in sheet_to_rows.get("Employee_Reporting", []):
            emp_t = r.normalized.get("employee_tally_id")
            mgr_t = r.normalized.get("manager_tally_id")
            rel = r.normalized.get("relationship")
            notes = r.normalized.get("notes")
            if emp_t in emp_id_map and mgr_t in emp_id_map and rel:
                e_id = emp_id_map[emp_t]
                m_id = emp_id_map[mgr_t]
                if rel == "SUPERVISOR":
                    # Check for an existing active supervisor link for this worker
                    old_sup_stmt = select(EmployeeReportingLine).where(
                        EmployeeReportingLine.employee_id == e_id,
                        EmployeeReportingLine.relationship == "SUPERVISOR",
                        EmployeeReportingLine.is_active == True,  # noqa: E712
                    )
                    old_sup_line = (await session.execute(old_sup_stmt)).scalar_one_or_none()
                    if old_sup_line and old_sup_line.manager_id != m_id:
                        old_sup_line.is_active = False
                        old_sup_line.deactivated_at = datetime.now(UTC)
                        old_sup_line.deactivated_by = user_id
                        await session.flush()
                        await AuditService.log_action(
                            session=session,
                            actor_user_id=user_id,
                            actor_role=actor_role,
                            action="REPORTING_LINE_DEACTIVATED",
                            entity_type="employee_reporting_lines",
                            entity_id=str(old_sup_line.id),
                            diff={
                                "employee_id": str(e_id),
                                "old_manager_id": str(old_sup_line.manager_id),
                                "reason": "SUPERVISOR_REPLACED_VIA_IMPORT",
                            },
                            reason="Supervisor replaced via import",
                        )

                rep_stmt = select(EmployeeReportingLine).where(
                    EmployeeReportingLine.employee_id == e_id,
                    EmployeeReportingLine.manager_id == m_id,
                    EmployeeReportingLine.relationship == rel,
                )
                existing_rep = (await session.execute(rep_stmt)).scalar_one_or_none()
                if not existing_rep:
                    session.add(
                        EmployeeReportingLine(
                            employee_id=e_id,
                            manager_id=m_id,
                            relationship=rel,
                            notes=notes,
                            is_active=True,
                        )
                    )
                elif not existing_rep.is_active:
                    existing_rep.is_active = True
                    existing_rep.deactivated_at = None
                    existing_rep.deactivated_by = None
                    existing_rep.notes = notes

        await session.flush()

        # 6. Employee_Salary
        for r in sheet_to_rows.get("Employee_Salary", []):
            t_id = r.normalized.get("tally_id")
            if t_id in emp_id_map:
                emp_id = emp_id_map[t_id]
                eff = to_date_obj(r.normalized.get("effective_from"))
                if not eff:
                    eff = compute_next_payroll_month_start(site_today())

                raw_break = r.normalized.get("break_minutes")
                break_mins = None
                if raw_break is not None:
                    try:
                        break_mins = int(raw_break)
                    except (ValueError, TypeError):
                        break_mins = None

                sal_data = EmployeeSalaryCreate(
                    effective_from=eff,
                    standard_hours=Decimal(str(r.normalized.get("standard_hours", 8.0))),
                    basic_salary=Decimal(str(r.normalized.get("basic_salary", 0.00))),
                    special_allowance=Decimal(str(r.normalized.get("special_allowance", 0.00))),
                    fixed_ot_amount=Decimal(str(r.normalized.get("fixed_ot_amount", 0.00))),
                    bonus=Decimal(str(r.normalized.get("bonus", 0.00))),
                    telephone_allowance=Decimal(str(r.normalized.get("telephone_allowance", 0.00))),
                    housing_transport_allowance=Decimal(
                        str(r.normalized.get("housing_transport_allowance", 0.00))
                    ),
                    break_minutes=break_mins,
                )
                await PayrollSalaryService.create_or_update_salary(
                    session=session,
                    employee_id=emp_id,
                    data=sal_data,
                    actor_user_id=user_id,
                    actor_role=actor_role,
                    batch_id=batch.id,
                )

        await session.flush()

        # Propagate crew breaks to workers linked in Employee_Reporting AFTER Employee_Salary is committed
        for r in sheet_to_rows.get("Employee_Reporting", []):
            rel = r.normalized.get("relationship")
            if rel == "SUPERVISOR":
                e_t = r.normalized.get("employee_tally_id")
                m_t = r.normalized.get("manager_tally_id")
                if e_t in emp_id_map and m_t in emp_id_map:
                    e_id = emp_id_map[e_t]
                    m_id = emp_id_map[m_t]
                    mgr_obj = emp_obj_map.get(m_id)
                    if (
                        mgr_obj
                        and mgr_obj.break_override_minutes
                        and mgr_obj.break_override_minutes > 0
                    ):
                        await PayrollSalaryService.propagate_crew_break_to_worker(
                            session=session,
                            worker_id=e_id,
                            break_minutes=mgr_obj.break_override_minutes,
                            effective_from=site_today(),
                            actor_user_id=user_id,
                            actor_role=actor_role,
                        )

        await session.flush()

        # 7. Public_Holidays
        new_holidays: dict[str, list[date]] = defaultdict(list)
        for r in sheet_to_rows.get("Public_Holidays", []):
            h_date = to_date_obj(r.normalized.get("holiday_date"))
            h_country = r.normalized.get("country", "AE")
            h_name = r.normalized.get("holiday_name")
            if h_date and h_country and h_name:
                h_stmt = select(PublicHoliday).where(
                    PublicHoliday.holiday_date == h_date,
                    PublicHoliday.country == h_country,
                )
                existing_h = (await session.execute(h_stmt)).scalar_one_or_none()
                h_tent = r.normalized.get("is_tentative")  # blank keeps the current value
                if existing_h:
                    existing_h.name = h_name
                    if h_tent is not None:
                        existing_h.is_tentative = bool(h_tent)
                else:
                    session.add(
                        PublicHoliday(
                            holiday_date=h_date,
                            country=h_country,
                            name=h_name,
                            is_tentative=bool(h_tent),
                            created_by_user_id=user_id,
                        )
                    )
                    new_holidays[h_country].append(h_date)

        await session.flush()
        # New holiday dates reach the phones on their next incremental sync (O6).
        for h_country, h_dates in new_holidays.items():
            await event_bus.publish(
                HolidayChanged(country=h_country, dates=h_dates), session=session
            )

        # 7b. Leave: pending leave waits in the approvals inbox; approved leave takes the worker
        #     off the materialised roster and raises the usual cover-needed alert.
        leave_rows = [r for r in sheet_to_rows.get("Leave", []) if r.action == "NEW"]
        approved_leaves: list[tuple[LeaveRequest, Employee]] = []
        if leave_rows:
            emp_by_tally_lv = {
                e.tally_id: e for e in (await session.execute(select(Employee))).scalars().all()
            }
            lv_now = datetime.now(UTC)
            for r in leave_rows:
                emp = emp_by_tally_lv.get(str(r.normalized.get("tally_id") or "").strip())
                lv_from = to_date_obj(r.normalized.get("from_date"))
                lv_to = to_date_obj(r.normalized.get("to_date"))
                if emp is None or lv_from is None or lv_to is None:
                    continue
                approved = (r.normalized.get("status") or "APPROVED").upper() == "APPROVED"
                leave = LeaveRequest(
                    employee_id=emp.id,
                    leave_type=str(r.normalized.get("leave_type")).upper(),
                    from_date=lv_from,
                    to_date=lv_to,
                    reason=str(r.normalized.get("reason") or "Imported leave").strip(),
                    status="APPROVED" if approved else "REQUESTED",
                    recorded_by_user_id=user_id,
                    approved_by_user_id=user_id if approved else None,
                    approved_at=lv_now if approved else None,
                )
                session.add(leave)
                if approved:
                    approved_leaves.append((leave, emp))
            await session.flush()
            if approved_leaves:
                await RosterMaterialiser.run(
                    session, employee_ids={emp.id for _, emp in approved_leaves}
                )
                for leave, emp in approved_leaves:
                    if leave.to_date >= site_today(emp.country or "AE"):
                        await event_bus.publish(
                            LeaveApprovedEvent(
                                leave_id=leave.id,
                                employee_id=emp.id,
                                date_from=leave.from_date,
                                date_to=leave.to_date,
                                worker_name=emp.name,
                                approved_by_user_id=user_id,
                            ),
                            session=session,
                        )
            await session.flush()

        # 8. Company_Settings
        for r in sheet_to_rows.get("Company_Settings", []):
            s_key = r.normalized.get("setting_key")
            s_val = r.normalized.get("value")
            if is_secret_import_row(r.sheet, r.natural_key, r.normalized):
                # The retired default password (migration 0035): never imported, and the row
                # keeps only the mask.
                r.normalized, r.raw_row, r.diff = masked_import_payload(
                    r.normalized, r.raw_row, r.diff
                )
                continue
            s_unit = r.normalized.get("unit")
            s_country = r.normalized.get("country")
            s_eff = to_date_obj(r.normalized.get("effective_from"))

            # Parse JSON value if needed
            parsed_val: Any = s_val
            if isinstance(s_val, str):
                trimmed = s_val.strip()
                if (trimmed.startswith("{") and trimmed.endswith("}")) or (
                    trimmed.startswith("[") and trimmed.endswith("]")
                ):
                    try:
                        parsed_val = json.loads(trimmed)
                    except Exception:
                        parsed_val = trimmed
                else:
                    try:
                        parsed_val = float(trimmed) if "." in trimmed else int(trimmed)
                    except ValueError:
                        parsed_val = trimmed

            if s_key == "paid_leave_types":  # DEC-78; checked in the preview
                parsed_val = normalize_paid_leave_types(parsed_val)
            if s_key == DAY_CLOSE_DELAY_KEY:  # checked in the preview
                parsed_val = parse_day_close_delay(parsed_val)
            if s_key == "budget_only_staff_types":
                if isinstance(parsed_val, str):
                    if parsed_val.startswith("[") and parsed_val.endswith("]"):
                        try:
                            parsed_val = json.loads(parsed_val)
                        except Exception:
                            parsed_val = [
                                x.strip().strip("'\"")
                                for x in parsed_val.strip("[]").split(",")
                                if x.strip()
                            ]
                    else:
                        parsed_val = [
                            x.strip().strip("'\"") for x in parsed_val.split(",") if x.strip()
                        ]
                elif not isinstance(parsed_val, list):
                    parsed_val = [str(parsed_val)]

                # Option A: Intersect imported budget_only_staff_types with resolved staff grades
                # across active employees, active job items, and incoming Job_Items in this batch.
                emp_grades = await OrgService.get_unique_staff_grades(session)
                job_grades = await JobsService.get_unique_staff_grades(
                    session
                ) + await LookupService.active_values(session, STAFF_GRADE_DESCRIPTION)
                incoming_job_grades = [
                    str(jr.normalized.get("staff_grade_description")).strip()
                    for jr in sheet_to_rows.get("Job_Items", [])
                    if jr.normalized.get("staff_grade_description")
                ]
                resolved_map: dict[str, str] = {}
                for g in emp_grades + job_grades + incoming_job_grades:
                    key = g.strip().lower()
                    if key and key not in resolved_map:
                        resolved_map[key] = g.strip()

                if resolved_map:
                    filtered: list[str] = []
                    seen: set[str] = set()
                    for raw_role in parsed_val:
                        rk = str(raw_role).strip().lower()
                        if rk in resolved_map and rk not in seen:
                            filtered.append(resolved_map[rk])
                            seen.add(rk)
                    parsed_val = filtered

            if s_key and s_eff:
                await SettingsService.set_setting(
                    session=session,
                    key=s_key,
                    value=parsed_val,
                    country=s_country,
                    effective_from=s_eff,
                    unit=s_unit,
                    created_by_user_id=user_id,
                )

        await session.flush()

        # 9. Time_Rules (DEC-71). Worksites rules get their sites after step 10, so sites
        # added by the same file count.
        new_rules: list[TimeRule] = []
        pending_sites: list[tuple[TimeRule, list[str]]] = []
        for r in sheet_to_rows.get("Time_Rules", []):
            r_name = r.normalized.get("rule_name")
            r_country = r.normalized.get("country")
            r_scope, _r_level, r_problem = time_rule_scope(dict(r.normalized))
            r_start = to_date_obj(r.normalized.get("start_date"))
            r_end = to_date_obj(r.normalized.get("end_date"))
            if r_problem or not r_scope:
                continue
            r_person = r.normalized.get("employee") or r.normalized.get("scope_id")
            scope_emp_id = (
                emp_id_map.get(str(r_person).strip())
                if r_scope == "EMPLOYEE" and r_person
                else None
            )

            if r_name and r_start:
                tr_stmt = select(TimeRule).where(
                    TimeRule.name == r_name,
                    TimeRule.scope_type == r_scope,
                    TimeRule.scope_employee_id == scope_emp_id,
                    TimeRule.start_date == r_start,
                )
                existing_tr = (await session.execute(tr_stmt)).scalar_one_or_none()
                if not existing_tr:
                    rule = TimeRule(
                        name=r_name,
                        country=r_country,
                        scope_type=r_scope,
                        scope_employee_id=scope_emp_id,
                        start_date=r_start,
                        end_date=r_end,
                        accommodation_start=to_time_obj(r.normalized.get("accommodation_start")),
                        first_site_start=to_time_obj(r.normalized.get("first_site_start")),
                        break_minutes=r.normalized.get("break_minutes"),
                        last_site_end=to_time_obj(r.normalized.get("last_site_end")),
                        accommodation_end=to_time_obj(r.normalized.get("accommodation_end")),
                        standard_hours_change_minutes=r.normalized.get(
                            "standard_hours_change_minutes", 0
                        ),
                        notes=r.normalized.get("notes"),
                        created_by_user_id=user_id,
                    )
                    rule.worksite_links = []
                    new_rules.append(rule)
                    session.add(rule)
                    if r_scope == "WORKSITES":
                        pending_sites.append(
                            (rule, split_job_numbers(r.normalized.get("worksites")))
                        )

        await session.flush()

        # 10. Worksites
        group_map = {g.code: g.id for g in (await session.execute(select(Group))).scalars().all()}
        zone_map = {z.code: z.id for z in (await session.execute(select(Zone))).scalars().all()}

        ws_polygons_to_apply: list[tuple[Worksite, dict[str, Any]]] = []
        for r in sheet_to_rows.get("Worksites", []):
            if r.action in ("NEW", "UPDATED", "REACTIVATED"):
                j_num = r.normalized.get("job_number")
                g_code = r.normalized.get("group_code")
                z_code = r.normalized.get("zone_code")
                g_id = group_map.get(str(g_code).strip()) if g_code else None
                z_id = zone_map.get(str(z_code).strip()) if z_code else None

                if not g_id or not z_id or not j_num:
                    continue

                outdoor = is_job_outdoor(j_num)
                ws_stmt = select(Worksite).where(Worksite.job_number == j_num)
                existing_ws = (await session.execute(ws_stmt)).scalar_one_or_none()

                if existing_ws:
                    if "job_name" in r.normalized:
                        existing_ws.job_name = r.normalized["job_name"]
                    if "renewal_reference" in r.normalized:
                        existing_ws.renewal_reference = r.normalized["renewal_reference"]
                    if "customer_type" in r.normalized:
                        existing_ws.customer_type = r.normalized["customer_type"]
                    if "contract_start_date" in r.normalized:
                        existing_ws.start_date = to_date_obj(r.normalized["contract_start_date"])
                    if "contract_end_date" in r.normalized:
                        existing_ws.end_date = to_date_obj(r.normalized["contract_end_date"])
                    if "labour_budget_amount" in r.normalized:
                        existing_ws.budget_amount = r.normalized["labour_budget_amount"]
                    existing_ws.is_active = True
                    target_ws = existing_ws
                else:
                    target_ws = Worksite(
                        job_number=j_num,
                        job_name=r.normalized.get("job_name", "Untitled Worksite"),
                        renewal_reference=r.normalized.get("renewal_reference"),
                        group_id=g_id,
                        zone_id=z_id,
                        customer_type=r.normalized.get("customer_type"),
                        is_outdoor=outdoor,
                        country=r.normalized.get("country", "AE"),
                        contract_group_ref=r.normalized.get("contract_group_ref"),
                        start_date=to_date_obj(r.normalized.get("contract_start_date")),
                        end_date=to_date_obj(r.normalized.get("contract_end_date")),
                        budget_amount=r.normalized.get("labour_budget_amount"),
                    )
                    session.add(target_ws)

                ws_poly = r.normalized.get("boundary_polygon")
                if isinstance(ws_poly, dict):
                    ws_polygons_to_apply.append((target_ws, ws_poly))

        await session.flush()

        for target_ws, ws_poly in ws_polygons_to_apply:
            await JobsService.update_worksite_boundary(
                session=session,
                worksite_id=target_ws.id,
                geojson_dict=ws_poly,
                actor_user_id=user_id,
                actor_role="ADMIN",
            )

        # 11. Job_Items
        ws_id_map = {
            w.job_number: w.id for w in (await session.execute(select(Worksite))).scalars().all()
        }

        # Worksites rules from step 9 get their sites now; new rules reach the phones like those
        # made in Settings (shared resolver).
        for tr_rule, jobs in pending_sites:
            tr_rule.set_worksites([ws_id_map[j] for j in jobs if j in ws_id_map])
        await session.flush()
        for new_rule in new_rules:
            await event_bus.publish(
                TimeRuleChanged(
                    country=new_rule.country,
                    scope_type=new_rule.scope_type,
                    scope_employee_id=new_rule.scope_employee_id,
                    worksite_ids=list(new_rule.worksite_ids),
                    start_date=new_rule.start_date,
                    end_date=new_rule.end_date,
                ),
                session=session,
            )

        for r in sheet_to_rows.get("Job_Items", []):
            if r.action in ("NEW", "UPDATED", "REACTIVATED"):
                j_num = r.normalized.get("job_number")
                sub_code = r.normalized.get("sub_item_code")
                ws_id = ws_id_map.get(str(j_num).strip()) if j_num else None

                if not ws_id or not sub_code:
                    continue

                wp = r.normalized.get("weekday_pattern")
                wp_list: list[str] | None = None
                if wp:
                    if isinstance(wp, list):
                        wp_list = [str(x).strip().upper() for x in wp]
                    elif isinstance(wp, str):
                        wp_list = [x.strip().upper() for x in wp.split(",") if x.strip()]

                ji_stmt = select(JobItem).where(
                    JobItem.worksite_id == ws_id,
                    JobItem.sub_item_code == str(sub_code).strip(),
                )
                existing_ji = (await session.execute(ji_stmt)).scalar_one_or_none()

                item_obj: JobItem
                if existing_ji:
                    for f in (
                        "staff_grade_description",
                        "planned_grade_code",
                        "frequency_unit",
                        "occurrences_per_period",
                        "period_interval",
                        "required_staff_count",
                        "hours_per_occurrence_per_staff",
                        "deployment_type",
                        "break_override_minutes",
                    ):
                        if f in r.normalized:
                            setattr(existing_ji, f, r.normalized[f])
                    if "start_date" in r.normalized:
                        existing_ji.start_date = (
                            to_date_obj(r.normalized["start_date"]) or existing_ji.start_date
                        )
                    if "end_date" in r.normalized:
                        existing_ji.end_date = to_date_obj(r.normalized["end_date"])
                    if wp_list is not None:
                        existing_ji.weekday_pattern = wp_list
                    existing_ji.is_active = True
                    item_obj = existing_ji
                else:
                    item_obj = JobItem(
                        worksite_id=ws_id,
                        sub_item_code=str(sub_code).strip(),
                        staff_grade_description=r.normalized.get(
                            "staff_grade_description", "Worker"
                        ),
                        planned_grade_code=r.normalized.get("planned_grade_code", "G1A"),
                        frequency_unit=r.normalized.get("frequency_unit", "WEEK"),
                        occurrences_per_period=Decimal(
                            str(r.normalized.get("occurrences_per_period", 1))
                        ),
                        period_interval=int(r.normalized.get("period_interval", 1)),
                        weekday_pattern=wp_list,
                        required_staff_count=int(r.normalized.get("required_staff_count", 1)),
                        hours_per_occurrence_per_staff=Decimal(
                            str(r.normalized.get("hours_per_occurrence_per_staff", 9))
                        ),
                        start_date=to_date_obj(r.normalized.get("start_date"))
                        or datetime.now(UTC).date(),
                        end_date=to_date_obj(r.normalized.get("end_date")),
                        deployment_type=r.normalized.get("deployment_type", "PERMANENT"),
                        break_override_minutes=r.normalized.get("break_override_minutes"),
                    )
                    session.add(item_obj)

                await session.flush()
                # Trigger automatic occurrence generation for the committed job item
                await JobsService.generate_job_occurrences(
                    session=session,
                    job_item_id=item_obj.id,
                    from_date=item_obj.start_date,
                    to_date=None,
                    actor_user_id=user_id,
                    actor_role=actor_role,
                )

        await session.flush()

        # 12. Salary_Revisions
        rev_id_map: dict[str, UUID] = {}
        for r in sheet_to_rows.get("Salary_Revisions", []):
            if r.action in ("NEW", "UPDATED", "REACTIVATED"):
                rev_code = str(r.normalized.get("revision_code") or "").strip()
                if not rev_code:
                    continue
                rev_name = str(r.normalized.get("revision_name") or rev_code).strip()
                country = str(r.normalized.get("country") or "AE").strip()
                eff_from = to_date_obj(r.normalized.get("effective_from")) or site_today(country)
                raw_status = str(r.normalized.get("status") or "ACTIVE").strip().upper()
                status = "ACTIVE" if raw_status in ("APPROVED", "ACTIVE") else raw_status
                notes = r.normalized.get("notes")

                stmt = select(SalaryRevision).where(SalaryRevision.code == rev_code)
                existing_rev = (await session.execute(stmt)).scalar_one_or_none()
                if existing_rev:
                    if rev_name:
                        existing_rev.name = rev_name
                    if country:
                        existing_rev.country = country
                    if eff_from:
                        existing_rev.effective_from = eff_from
                    if not existing_rev.suffix_label:
                        existing_rev.suffix_label = str(existing_rev.effective_from.year)
                    existing_rev.status = status
                    if notes is not None:
                        existing_rev.notes = notes
                    rev_id_map[rev_code] = existing_rev.id
                else:
                    new_rev = SalaryRevision(
                        code=rev_code,
                        name=rev_name,
                        country=country,
                        effective_from=eff_from,
                        status=status,
                        notes=notes,
                        suffix_label=str(eff_from.year),
                    )
                    session.add(new_rev)
                    await session.flush()
                    rev_id_map[rev_code] = new_rev.id

        await session.flush()

        # Prepopulate rev_id_map with all active DB revisions for Salary_Revision_Lines FK
        all_revs = (await session.execute(select(SalaryRevision))).scalars().all()
        for rev in all_revs:
            rev_id_map[rev.code] = rev.id

        # 13. Salary_Revision_Lines
        for r in sheet_to_rows.get("Salary_Revision_Lines", []):
            if r.action in ("NEW", "UPDATED", "REACTIVATED"):
                rev_code = str(r.normalized.get("revision_code") or "").strip()
                # Stored as the base code (DEC-58); normalized in preview.
                grade_code = str(r.normalized.get("grade_code") or "").strip()
                rev_id = rev_id_map.get(rev_code)
                if not rev_id or not grade_code:
                    continue

                line_stmt = select(SalaryRevisionLine).where(
                    SalaryRevisionLine.revision_id == rev_id,
                    SalaryRevisionLine.grade_code == grade_code,
                )
                existing_line = (await session.execute(line_stmt)).scalar_one_or_none()
                if existing_line:
                    for field_name in (
                        "grade_group_title",
                        "basic_salary",
                        "special_allowance",
                        "fixed_ot_amount",
                        "bonus",
                        "visa_provision",
                        "air_ticket_provision",
                        "uniform_provision",
                        "medical_provision",
                        "accommodation_provision",
                        "transportation_provision",
                        "telephone_allowance",
                        "housing_transport_allowance",
                    ):
                        if field_name in r.normalized:
                            val = r.normalized[field_name]
                            if val is None and field_name in (
                                "telephone_allowance",
                                "housing_transport_allowance",
                            ):
                                setattr(existing_line, field_name, Decimal("0.00"))
                                continue
                            if val is not None and field_name != "grade_group_title":
                                setattr(existing_line, field_name, Decimal(str(val)))
                            else:
                                setattr(existing_line, field_name, val)
                else:
                    trans_val = r.normalized.get("transportation_provision")
                    trans_dec = Decimal(str(trans_val)) if trans_val is not None else None
                    new_line = SalaryRevisionLine(
                        revision_id=rev_id,
                        grade_code=grade_code,
                        grade_group_title=r.normalized.get("grade_group_title"),
                        basic_salary=Decimal(str(r.normalized.get("basic_salary") or 0)),
                        special_allowance=Decimal(str(r.normalized.get("special_allowance") or 0)),
                        fixed_ot_amount=Decimal(str(r.normalized.get("fixed_ot_amount") or 0)),
                        bonus=Decimal(str(r.normalized.get("bonus") or 0)),
                        visa_provision=Decimal(str(r.normalized.get("visa_provision") or 0)),
                        air_ticket_provision=Decimal(
                            str(r.normalized.get("air_ticket_provision") or 0)
                        ),
                        uniform_provision=Decimal(str(r.normalized.get("uniform_provision") or 0)),
                        medical_provision=Decimal(str(r.normalized.get("medical_provision") or 0)),
                        accommodation_provision=Decimal(
                            str(r.normalized.get("accommodation_provision") or 0)
                        ),
                        transportation_provision=trans_dec,
                        telephone_allowance=Decimal(
                            str(r.normalized.get("telephone_allowance") or 0)
                        ),
                        housing_transport_allowance=Decimal(
                            str(r.normalized.get("housing_transport_allowance") or 0)
                        ),
                    )
                    session.add(new_line)

        await session.flush()

        # 14. Worksite_Supervisors (after Worksites and Employees; DEC-57)
        ws_sup_rows = [
            r
            for r in sheet_to_rows.get("Worksite_Supervisors", [])
            if r.action in ("NEW", "REACTIVATED")
        ]
        if ws_sup_rows:
            ws_by_job = {
                w.job_number: w.id
                for w in (await session.execute(select(Worksite))).scalars().all()
            }
            emp_by_tally = {
                e.tally_id: e.id for e in (await session.execute(select(Employee))).scalars().all()
            }
            for r in ws_sup_rows:
                ws_id = ws_by_job.get(str(r.normalized.get("job_number") or "").strip())
                sup_id = emp_by_tally.get(
                    str(r.normalized.get("supervisor_tally_id") or "").strip()
                )
                if ws_id is None or sup_id is None:
                    continue
                # Idempotent: assigning an already active pair is a no-op.
                await JobsService.assign_worksite_supervisor(
                    session=session,
                    worksite_id=ws_id,
                    supervisor_id=sup_id,
                    actor_user_id=user_id,
                    actor_role=actor_role,
                )
        # Role or status changes in this file can make existing assignments invalid.
        await JobsService.end_assignments_for_ineligible_supervisors(
            session,
            actor_user_id=user_id,
            actor_role=actor_role,
            reason="Supervisor no longer eligible after import",
        )
        await session.flush()

        # The grade list follows the active salary revisions (DEC-60).
        await PayrollService.refresh_grade_list(
            session, actor_user_id=user_id, actor_role=actor_role
        )

        # Update batch status
        commit_now = datetime.now(UTC)
        if country_corrections:
            batch.summary = {**(batch.summary or {}), "country_corrections": country_corrections}
        batch.status = "COMMITTED"
        batch.committed_at = commit_now

        # Audit log
        await AuditService.log_action(
            session=session,
            actor_user_id=user_id,
            actor_role=actor_role,
            action="IMPORT_COMMITTED",
            entity_type="IMPORT_BATCH",
            entity_id=str(batch.id),
            diff={"filename": batch.filename, "summary": batch.summary},
            reason="Bulk master data import confirmed",
        )
        # Document expiry alerts at once, not at the next daily run (owner, 1 Dec 2026).
        await NotificationService.check_document_expiry_alerts(session)

        return ImportCommitResponse(
            batch_id=batch.id,
            status=batch.status,
            committed_at=commit_now,
            summary=batch.summary,
            country_corrections=_country_corrections(batch.summary),
            default_password_set=await get_default_password(session) is not None,
            accounts_on_default_password=await on_default_count(
                session,
                [
                    str(t)
                    for t in (
                        r.normalized.get("tally_id") for r in sheet_to_rows.get("Employees", [])
                    )
                    if t
                ],
            ),
        )

    @staticmethod
    async def batch_tally_ids(session: AsyncSession, batch_id: UUID) -> list[str]:
        """Tally IDs on the batch's Employees sheet."""
        rows = await session.execute(
            select(ImportRow.normalized).where(
                ImportRow.batch_id == batch_id, ImportRow.sheet == "Employees"
            )
        )
        return [str(n["tally_id"]) for (n,) in rows.all() if n and n.get("tally_id")]

    @staticmethod
    async def rollback_batch(
        session: AsyncSession,
        batch_id: UUID,
        user_id: UUID,
        actor_role: str = "ADMIN",
    ) -> ImportRollbackResponse:
        """Rollback an import batch if safe."""
        b_stmt = select(ImportBatch).where(ImportBatch.id == batch_id)
        batch = (await session.execute(b_stmt)).scalar_one_or_none()
        if not batch:
            raise ValueError(f"Batch {batch_id} not found")
        if batch.status != "COMMITTED":
            raise ValueError(f"Batch {batch_id} is in status '{batch.status}' (cannot rollback)")

        # Revert salary records created by this batch
        del_sal = select(EmployeeSalary).where(EmployeeSalary.import_batch_id == batch.id)
        sal_records = (await session.execute(del_sal)).scalars().all()
        for sal in sal_records:
            await session.delete(sal)

        batch.status = "ROLLED_BACK"
        await session.flush()

        await AuditService.log_action(
            session=session,
            actor_user_id=user_id,
            actor_role=actor_role,
            action="IMPORT_ROLLED_BACK",
            entity_type="IMPORT_BATCH",
            entity_id=str(batch.id),
            # salaries_removed: a payroll draft run before this is out of date (PAY-3)
            diff={"status": "ROLLED_BACK", "salaries_removed": len(sal_records)},
            reason="Admin triggered import rollback",
        )
        await NotificationService.check_document_expiry_alerts(session)

        return ImportRollbackResponse(
            batch_id=batch.id,
            status=batch.status,
            summary=batch.summary,
        )

    @staticmethod
    async def export_errors_xlsx(session: AsyncSession, batch_id: UUID) -> bytes:
        """Export error and warning rows as a downloadable Excel report."""
        stmt = select(ImportRow).where(
            ImportRow.batch_id == batch_id,
            ImportRow.status.in_(["ERROR", "WARNING"]),
        )
        stmt = stmt.order_by(ImportRow.sheet.asc(), ImportRow.row_number.asc())
        res = await session.execute(stmt)
        rows = list(res.scalars().all())

        wb = openpyxl.Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "Import_Errors"  # type: ignore

        headers = ["Sheet", "Row", "Natural Key", "Status", "Error Codes", "Messages"]
        font_bold = Font(bold=True)
        fill_header = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

        for c_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=c_idx, value=h)
            cell.font = font_bold
            cell.fill = fill_header

        for r_idx, r in enumerate(rows, start=2):
            msg_text = "; ".join(m.get("message", "") for m in r.messages)
            ws.cell(row=r_idx, column=1, value=r.sheet)
            ws.cell(row=r_idx, column=2, value=r.row_number)
            ws.cell(row=r_idx, column=3, value=r.natural_key)
            ws.cell(row=r_idx, column=4, value=r.status)
            ws.cell(row=r_idx, column=5, value=", ".join(r.codes))
            ws.cell(row=r_idx, column=6, value=msg_text)

        ws.column_dimensions["A"].width = 20
        ws.column_dimensions["B"].width = 10
        ws.column_dimensions["C"].width = 25
        ws.column_dimensions["D"].width = 12
        ws.column_dimensions["E"].width = 25
        ws.column_dimensions["F"].width = 60

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
