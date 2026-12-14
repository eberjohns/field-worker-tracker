"""Pre-pilot audit PRIV-1 + SEC-1 (owner, 15 Dec 2026).

- Pay leaves the system only for roles allowed to see it (DEC-47: Admin): the data export
  (DSAR) made by another role has no pay.
- A stored month-end report downloaded by a non-Admin is rebuilt with that user's scope,
  as the live report pages are (DEC-57); the all-workers file stays the Admin's.
- Every export writes a DATA_EXPORTED audit entry: who, what, when.
"""

import io
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import openpyxl
import pytest
from sqlalchemy import func, select

from fw.adapters.storage import get_file_storage
from fw.core.clock import site_today
from fw.core.db import async_session_factory
from fw.modules.archive.service import ArchiveService
from fw.modules.attendance.models import AttendanceRecord
from fw.modules.audit import AuditLog
from fw.modules.identity import User
from fw.modules.imports.models import ImportBatch
from fw.modules.org.models import EmployeeReportingLine
from fw.modules.payroll.models import PayrollRecord, PayrollRun, SalaryRevision
from fw.modules.reports.models import GeneratedReport
from fw.modules.scheduling.models import ScheduledWork
from tests.test_batch6_features import db_required
from tests.test_dec57_scope import _h, _person
from tests.test_dec57_scope import ctx as ctx  # noqa: F401  (pytest fixture)

pytestmark = [db_required, pytest.mark.asyncio]

STORED_MARKER = b"STORED-FILE-WITH-EVERY-WORKER"


async def _export_count(export: str, actor_user_id: UUID | None = None) -> int:
    async with async_session_factory() as session:
        stmt = (
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "DATA_EXPORTED", AuditLog.diff["export"].astext == export)
        )
        if actor_user_id is not None:
            stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
        return int(await session.scalar(stmt) or 0)


async def _last_export(export: str) -> AuditLog:
    async with async_session_factory() as session:
        row = await session.scalar(
            select(AuditLog)
            .where(AuditLog.action == "DATA_EXPORTED", AuditLog.diff["export"].astext == export)
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
        assert row is not None
        return row


async def _user_id(employee_id: UUID) -> UUID:
    async with async_session_factory() as session:
        uid = await session.scalar(select(User.id).where(User.employee_id == employee_id))
        assert uid is not None
        return uid


def _sheet_values(content: bytes, sheet: str) -> list[list[Any]]:
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True)
    return [list(r) for r in wb[sheet].iter_rows(values_only=True)]


def _all_text(content: bytes) -> str:
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True)
    return " ".join(
        str(v) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for v in row if v
    )


# --- PRIV-1: the data export ---------------------------------------------------------


async def test_dsar_by_a_supervisor_has_no_pay_and_is_audited(ctx):  # noqa: F811
    client, s = ctx
    sup_user = await _user_id(s.sup_a.id)
    before = await _export_count("employee_dsar", sup_user)

    res = await client.get(f"/api/v1/employees/{s.wa.id}/export-dsar", headers=_h(s.sup_a_token))
    assert res.status_code == 200, res.text
    pay_sheet = _sheet_values(res.content, "Payroll Slips")
    headers = pay_sheet[0]
    assert "Gross Pay" not in headers and "Net Pay" not in headers
    assert "Admin" in str(pay_sheet[1][0])

    assert await _export_count("employee_dsar", sup_user) == before + 1
    entry = await _last_export("employee_dsar")
    assert entry.actor_role == "SUPERVISOR"
    assert entry.entity_id == str(s.wa.id)
    assert entry.diff["includes_pay"] is False
    assert entry.created_at is not None


async def test_dsar_by_an_admin_keeps_pay(ctx):  # noqa: F811
    client, s = ctx
    res = await client.get(f"/api/v1/employees/{s.wa.id}/export-dsar", headers=_h(s.admin_token))
    assert res.status_code == 200, res.text
    assert "Gross Pay" in _sheet_values(res.content, "Payroll Slips")[0]
    assert (await _last_export("employee_dsar")).diff["includes_pay"] is True


async def test_own_dsar_has_own_pay_but_a_crew_members_does_not(ctx):  # noqa: F811
    """DEC-47 exception (owner, 15 Dec 2026): a person's export of their own record has their
    own pay, whatever their role; their crew member's export still has none."""
    client, s = ctx
    async with async_session_factory() as session:
        run = PayrollRun(
            period_start=date(2019, 3, 1),
            period_end=date(2019, 3, 31),
            country="AE",
            status="CANCELLED",
            run_no=1,
        )
        session.add(run)
        await session.flush()
        session.add(
            PayrollRecord(
                payroll_run_id=run.id,
                employee_id=s.sup_a.id,
                gross_pay=Decimal("4321.00"),
                net_pay=Decimal("4321.00"),
            )
        )
        await session.commit()

    own = await client.get(f"/api/v1/employees/{s.sup_a.id}/export-dsar", headers=_h(s.sup_a_token))
    assert own.status_code == 200, own.text
    own_sheet = _sheet_values(own.content, "Payroll Slips")
    assert "Gross Pay" in own_sheet[0] and "Net Pay" in own_sheet[0]
    assert any(4321.0 in row for row in own_sheet[1:])
    own_entry = await _last_export("employee_dsar")
    assert own_entry.entity_id == str(s.sup_a.id)
    assert own_entry.diff["includes_pay"] is True and own_entry.diff["own_record"] is True

    crew = await client.get(f"/api/v1/employees/{s.wa.id}/export-dsar", headers=_h(s.sup_a_token))
    assert crew.status_code == 200, crew.text
    assert "Gross Pay" not in _sheet_values(crew.content, "Payroll Slips")[0]
    crew_entry = await _last_export("employee_dsar")
    assert crew_entry.diff["includes_pay"] is False and crew_entry.diff["own_record"] is False


# --- SEC-1: stored month-end reports -------------------------------------------------


async def _stored_daily_attendance() -> tuple[UUID, str]:
    """A stored daily attendance report for today, whose file stands for every worker."""
    today = site_today("AE")
    ref, size, digest = await get_file_storage().save(
        f"reports/test/{uuid4().hex}.xlsx", STORED_MARKER
    )
    async with async_session_factory() as session:
        rep = GeneratedReport(
            report_key="daily-attendance",
            country="AE",
            period_start=today,
            period_end=today,
            kind="MONTH_END",
            params={"country": "AE", "status": "DRAFT"},
            file_name=f"Test_Daily-Attendance_AE_{today:%Y-%m}_generated-x.xlsx",
            file_ref=ref,
            file_size_bytes=size,
            file_hash=digest,
            version_no=1,
            status="DRAFT",
            visible_roles=["ADMIN", "ENGINEER", "SUPERINTENDENT", "SUPERVISOR"],
            generated_by="system",
        )
        session.add(rep)
        await session.commit()
        return rep.id, ref


async def _worker_outside_sup_a(s: Any) -> str:
    """WC: in Supervisor B's crew, working today on B's site, with an attendance day."""
    today = site_today("AE")
    async with async_session_factory() as session:
        wc, _ = await _person(session, "WORKER", "WC")
        session.add(
            EmployeeReportingLine(
                employee_id=wc.id, manager_id=s.sup_b.id, relationship="SUPERVISOR"
            )
        )
        item_b = await session.scalar(
            select(ScheduledWork.job_item_id).where(ScheduledWork.employee_id == s.wa.id)
        )
        session.add(
            ScheduledWork(
                work_date=today,
                employee_id=wc.id,
                job_item_id=item_b,
                worksite_id=s.site_b.id,
                assigned_hours=Decimal("8.00"),
                status="ACTIVE",
            )
        )
        session.add(AttendanceRecord(employee_id=wc.id, work_date=today))
        await session.commit()
        return wc.tally_id


async def test_stored_report_for_a_supervisor_is_rebuilt_in_their_scope(ctx):  # noqa: F811
    client, s = ctx
    wc_tally = await _worker_outside_sup_a(s)
    report_id, _ = await _stored_daily_attendance()
    today = site_today("AE").isoformat()

    live = await client.get(
        "/api/v1/reports/daily-attendance",
        params={"country": "AE", "date_from": today, "date_to": today, "page_size": 500},
        headers=_h(s.sup_a_token),
    )
    assert live.status_code == 200, live.text
    live_ids = {str(r["worker_id"]) for r in live.json()["data"]}
    assert live_ids, "Supervisor A's live report shows someone"
    assert wc_tally not in live_ids

    sup_user = await _user_id(s.sup_a.id)
    before = await _export_count("generated_report", sup_user)
    res = await client.get(
        f"/api/v1/generated-reports/{report_id}/download", headers=_h(s.sup_a_token)
    )
    assert res.status_code == 200, res.text
    assert res.content != STORED_MARKER  # never the all-workers file
    text = _all_text(res.content)
    assert all(worker in text for worker in live_ids)  # the same workers as the live report
    assert wc_tally not in text  # outside Supervisor A's scope

    assert await _export_count("generated_report", sup_user) == before + 1
    entry = await _last_export("generated_report")
    assert entry.diff["scoped"] is True
    assert entry.entity_id == str(report_id)


async def test_stored_report_for_an_admin_is_the_stored_file(ctx):  # noqa: F811
    client, s = ctx
    report_id, _ = await _stored_daily_attendance()
    res = await client.get(
        f"/api/v1/generated-reports/{report_id}/download", headers=_h(s.admin_token)
    )
    assert res.status_code == 200, res.text
    assert res.content == STORED_MARKER
    assert (await _last_export("generated_report")).diff["scoped"] is False


# --- Every export is audited ---------------------------------------------------------


async def _admin_id() -> UUID:
    async with async_session_factory() as session:
        uid = await session.scalar(select(User.id).where(User.role == "ADMIN").limit(1))
        assert uid is not None
        return uid


async def test_every_export_writes_an_audit_entry(ctx):  # noqa: F811
    client, s = ctx
    admin = _h(s.admin_token)
    today = site_today("AE")
    monday = today - timedelta(days=today.weekday())
    admin_id = await _admin_id()

    async with async_session_factory() as session:
        batch = ImportBatch(
            filename="audit-test.xlsx", file_hash=uuid4().hex, uploaded_by_user_id=admin_id
        )
        revision = SalaryRevision(
            code=f"AUD{uuid4().hex[:6]}", name="Audit test", effective_from=today
        )
        session.add_all([batch, revision])
        await session.commit()
        batch_id, revision_code = batch.id, revision.code
        archive = await ArchiveService.create_yearly_archive(session=session, year=2020)
        archive_id = archive.id

    gets = {
        "employee_directory": "/api/v1/employees/export",
        "hierarchy_violations": "/api/v1/employees/hierarchy-violations/export",
        "worksites": "/api/v1/worksites/export",
        "boundaries": "/api/v1/boundaries/export",
        "weekly_roster": f"/api/v1/roster?week_start={monday.isoformat()}&format=xlsx",
        "planner_assignments": (
            f"/api/v1/operational-planner/assignments.xlsx?from_date={today}&to_date={today}"
        ),
        "import_errors": f"/api/v1/imports/{batch_id}/errors.xlsx",
        "salary_revision": f"/api/v1/salary-revisions/{revision_code}/export-template",
        "yearly_archive": f"/api/v1/admin/archives/{archive_id}/download",
    }
    for export, url in gets.items():
        before = await _export_count(export, admin_id)
        res = await client.get(url, headers=admin)
        assert res.status_code == 200, (export, res.status_code, res.text[:200])
        assert await _export_count(export, admin_id) == before + 1, export

    # A report export: once when it is made, once per download.
    made_before = await _export_count("report", admin_id)
    dl_before = await _export_count("report_download", admin_id)
    made = await client.post(
        "/api/v1/reports/daily-attendance/export",
        json={"format": "xlsx", "params": {"country": "AE"}},
        headers=admin,
    )
    assert made.status_code == 202, made.text
    entry = await _last_export("report")
    assert entry.diff["report_key"] == "daily-attendance" and entry.diff["format"] == "xlsx"
    dl = await client.get(f"/api/v1/exports/{made.json()['id']}/download", headers=admin)
    assert dl.status_code == 200, dl.text
    assert await _export_count("report", admin_id) == made_before + 1
    assert await _export_count("report_download", admin_id) == dl_before + 1
