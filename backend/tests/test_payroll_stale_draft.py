"""Pre-pilot audit PAY-3 (owner, 15 Dec 2026): approving a draft must refuse, with a clear
message, if the month's attendance changed after the draft was last run, and offer a re-run.

Before, approval froze the draft's figures and locked the month: overtime approved after the
draft (the audit's probe: 2 Sep, 1.50 h paid instead of 2.50 h) was lost for good.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.attendance.models import AttendanceCalculation, AttendanceRecord
from fw.modules.audit import AuditService
from fw.modules.org import COUNTRY_ATTRIBUTE, EmployeeAttributeHistory
from fw.modules.payroll.models import EmployeeSalary, PayrollRun
from fw.modules.scheduling.models import LeaveRequest
from tests.test_payroll_api import _cleanup_period, _create_test_employee, _create_test_user

pytestmark = pytest.mark.asyncio

MONTH = {"period_start": "2026-04-01", "period_end": "2026-04-30", "country": "AE"}
START, END = date(2026, 4, 1), date(2026, 4, 30)
DAY = date(2026, 4, 14)


async def _worker_with_pending_overtime(session: AsyncSession) -> tuple[UUID, str, UUID]:
    """A worker on 1,100 basic with a 10-hour day (2 h OT1) still in review."""
    tally = f"PS{uuid4().hex[:6]}"
    emp = await _create_test_employee(session, tally, "Stale Draft Worker")
    session.add(
        EmployeeSalary(
            employee_id=emp.id,
            effective_from=date(2026, 1, 1),
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("1100.00"),
        )
    )
    rec = AttendanceRecord(
        id=uuid4(),
        employee_id=emp.id,
        work_date=DAY,
        business_status="PRESENT",
        review_status="PENDING_REVIEW",
        locked=False,
    )
    session.add(rec)
    await session.flush()
    calc = AttendanceCalculation(
        id=uuid4(),
        attendance_record_id=rec.id,
        version_no=1,
        input_hash=f"h{uuid4().hex[:8]}",
        calculated_at=datetime.now(UTC) - timedelta(days=1),
        worked_minutes=600,
        ot1_minutes=120,
        review_reasons=["OVERTIME_PENDING"],
    )
    session.add(calc)
    await session.flush()
    rec.current_calculation_id = calc.id
    await session.commit()
    return emp.id, tally, rec.id


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _worker_row(run: dict, emp_id: UUID) -> dict:
    return next(r for r in run["records"] if r["employee_id"] == str(emp_id))


async def test_overtime_approved_after_the_draft_blocks_approval_until_rerun(
    db_session: AsyncSession,
):
    await _cleanup_period(db_session, START, END)
    _, admin = await _create_test_user(db_session, None, "ADMIN")
    emp_id, tally, rec_id = await _worker_with_pending_overtime(db_session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        draft = (await client.post("/api/v1/payroll/runs", headers=_h(admin), json=MONTH)).json()
        assert Decimal(str(_worker_row(draft, emp_id)["ot1_hours"])) == Decimal("0.00")

        # The overtime is approved after the draft, through the normal decision; beyond the
        # limit, it is explained first (owner, 2 Jan 2027).
        explained = await client.post(
            f"/api/v1/attendance/{rec_id}/comments",
            headers=_h(admin),
            json={"comment_type": "EXPLANATION", "comment_text": "Urgent irrigation repair"},
        )
        assert explained.status_code == 200, explained.text
        decided = await client.post(
            f"/api/v1/attendance/{rec_id}/decisions",
            headers=_h(admin),
            json={"decision": "APPROVED", "comment": "overtime ok"},
        )
        assert decided.status_code == 200, decided.text

        refused = await client.post(
            f"/api/v1/payroll/runs/{draft['id']}/approve", headers=_h(admin)
        )
        assert refused.status_code == 409, refused.text
        body = refused.json()
        assert body["code"] == "PAYROLL_DRAFT_STALE"
        assert f"{tally} on {DAY.isoformat()}" in body["detail"]
        assert "Re-run the draft" in body["detail"]
        assert body["changed_attendance_days"] >= 1
        assert {"tally_id": tally, "work_date": DAY.isoformat()} in body["examples"]
        assert (body["period_start"], body["period_end"], body["country"]) == (
            "2026-04-01",
            "2026-04-30",
            "AE",
        )

        # Nothing was approved or locked.
        run = await db_session.get(PayrollRun, UUID(draft["id"]))
        assert run is not None
        await db_session.refresh(run)
        assert run.status == "DRAFT"
        locked = await db_session.scalar(
            select(AttendanceRecord.locked).where(AttendanceRecord.id == rec_id)
        )
        assert locked is False

        # The re-run pays the overtime and approves.
        rerun = (await client.post("/api/v1/payroll/runs", headers=_h(admin), json=MONTH)).json()
        assert Decimal(str(_worker_row(rerun, emp_id)["ot1_hours"])) == Decimal("2.00")
        approved = await client.post(
            f"/api/v1/payroll/runs/{rerun['id']}/approve", headers=_h(admin)
        )
        assert approved.status_code == 200, approved.text
    await _cleanup_period(db_session, START, END)


async def test_a_recalculated_day_blocks_approval(db_session: AsyncSession):
    """A new calculation version (recalculation, manual time) after the draft counts too."""
    await _cleanup_period(db_session, START, END)
    _, admin = await _create_test_user(db_session, None, "ADMIN")
    _, tally, rec_id = await _worker_with_pending_overtime(db_session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        draft = (await client.post("/api/v1/payroll/runs", headers=_h(admin), json=MONTH)).json()
        # A raw-SQL style change that bypasses the record's updated_at: only the new
        # calculation's timestamp shows it.
        calc = AttendanceCalculation(
            id=uuid4(),
            attendance_record_id=rec_id,
            version_no=2,
            input_hash=f"h{uuid4().hex[:8]}",
            calculated_at=datetime.now(UTC),
            worked_minutes=540,
            ot1_minutes=60,
        )
        db_session.add(calc)
        await db_session.flush()
        await db_session.execute(
            update(AttendanceRecord)
            .where(AttendanceRecord.id == rec_id)
            .values(current_calculation_id=calc.id, updated_at=datetime(2026, 5, 1, tzinfo=UTC))
        )
        await db_session.commit()

        refused = await client.post(
            f"/api/v1/payroll/runs/{draft['id']}/approve", headers=_h(admin)
        )
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "PAYROLL_DRAFT_STALE"
        assert tally in refused.json()["detail"]
    await _cleanup_period(db_session, START, END)


async def test_leave_approved_after_the_draft_blocks_approval(db_session: AsyncSession):
    await _cleanup_period(db_session, START, END)
    admin_user, admin = await _create_test_user(db_session, None, "ADMIN")
    emp_id, _, _ = await _worker_with_pending_overtime(db_session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        draft = (await client.post("/api/v1/payroll/runs", headers=_h(admin), json=MONTH)).json()
        db_session.add(
            LeaveRequest(
                employee_id=emp_id,
                leave_type="UNPAID",
                from_date=date(2026, 4, 20),
                to_date=date(2026, 4, 21),
                status="APPROVED",
                reason="family",
                recorded_by_user_id=admin_user.id,
                approved_by_user_id=admin_user.id,
                approved_at=datetime.now(UTC),
            )
        )
        await db_session.commit()

        refused = await client.post(
            f"/api/v1/payroll/runs/{draft['id']}/approve", headers=_h(admin)
        )
        assert refused.status_code == 409, refused.text
        body = refused.json()
        assert body["code"] == "PAYROLL_DRAFT_STALE"
        assert body["changed_leave_requests"] == 1
        assert "1 approved leave request" in body["detail"]
    await _cleanup_period(db_session, START, END)


async def test_an_unchanged_draft_approves(db_session: AsyncSession):
    await _cleanup_period(db_session, START, END)
    _, admin = await _create_test_user(db_session, None, "ADMIN")
    await _worker_with_pending_overtime(db_session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        draft = (await client.post("/api/v1/payroll/runs", headers=_h(admin), json=MONTH)).json()
        approved = await client.post(
            f"/api/v1/payroll/runs/{draft['id']}/approve", headers=_h(admin)
        )
        assert approved.status_code == 200, approved.text
    await _cleanup_period(db_session, START, END)


# --- Salary and country changes (owner, 15 Dec 2026) -------------------------------------


async def _add_salary(session: AsyncSession, emp_id: UUID, effective_from: date) -> None:
    session.add(
        EmployeeSalary(
            employee_id=emp_id,
            effective_from=effective_from,
            standard_hours=Decimal("8.0"),
            basic_salary=Decimal("1300.00"),
        )
    )


async def _add_country_move(session: AsyncSession, emp_id: UUID, admin_id: UUID) -> None:
    # What OrgService.move_country records when a move into AE takes effect on the 1st.
    session.add(
        EmployeeAttributeHistory(
            employee_id=emp_id,
            attribute_name=COUNTRY_ATTRIBUTE,
            old_value="SA",
            new_value="AE",
            effective_from=START,
            changed_by_user_id=admin_id,
            reason="moved",
        )
    )


async def _add_country_correction(session: AsyncSession, emp_id: UUID, admin_id: UUID) -> None:
    # What OrgService.correct_country records (no history row, DEC-87).
    await AuditService.log_action(
        session=session,
        action="CORRECT_EMPLOYEE_COUNTRY",
        entity_type="employee",
        entity_id=str(emp_id),
        diff={"country": {"old": "SA", "new": "AE"}},
        actor_user_id=admin_id,
        actor_role="ADMIN",
        reason="entered by mistake",
    )


async def _add_salary_rollback(session: AsyncSession, emp_id: UUID, admin_id: UUID) -> None:
    # What ImportService.rollback_batch records when it removes salary rows.
    await AuditService.log_action(
        session=session,
        action="IMPORT_ROLLED_BACK",
        entity_type="IMPORT_BATCH",
        entity_id=str(uuid4()),
        diff={"status": "ROLLED_BACK", "salaries_removed": 2},
        actor_user_id=admin_id,
        actor_role="ADMIN",
        reason="Admin triggered import rollback",
    )


@pytest.mark.parametrize(
    ("change", "field", "words"),
    [
        ("salary", "changed_salaries", "1 salary record"),
        ("move", "country_moves", "1 country move"),
        ("correction", "country_corrections", "1 country correction"),
        ("rollback", "salary_import_rollbacks", "1 salary import rollback"),
    ],
)
async def test_salary_or_country_change_after_the_draft_blocks_approval(
    db_session: AsyncSession, change: str, field: str, words: str
):
    await _cleanup_period(db_session, START, END)
    admin_user, admin = await _create_test_user(db_session, None, "ADMIN")
    emp_id, _, _ = await _worker_with_pending_overtime(db_session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        draft = (await client.post("/api/v1/payroll/runs", headers=_h(admin), json=MONTH)).json()
        if change == "salary":
            await _add_salary(db_session, emp_id, date(2026, 4, 1))  # a raise from 1 April
        elif change == "move":
            await _add_country_move(db_session, emp_id, admin_user.id)
        elif change == "correction":
            await _add_country_correction(db_session, emp_id, admin_user.id)
        else:
            await _add_salary_rollback(db_session, emp_id, admin_user.id)
        await db_session.commit()

        refused = await client.post(
            f"/api/v1/payroll/runs/{draft['id']}/approve", headers=_h(admin)
        )
        assert refused.status_code == 409, refused.text
        body = refused.json()
        assert body["code"] == "PAYROLL_DRAFT_STALE"
        assert body[field] == 1
        assert words in body["detail"]
    await _cleanup_period(db_session, START, END)


async def test_changes_outside_the_month_dont_block_approval(db_session: AsyncSession):
    """A salary from a later month, or a move taking effect in a later month, doesn't change
    this month's pay."""
    await _cleanup_period(db_session, START, END)
    admin_user, admin = await _create_test_user(db_session, None, "ADMIN")
    emp_id, _, _ = await _worker_with_pending_overtime(db_session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        draft = (await client.post("/api/v1/payroll/runs", headers=_h(admin), json=MONTH)).json()
        await _add_salary(db_session, emp_id, date(2026, 5, 1))
        db_session.add(
            EmployeeAttributeHistory(
                employee_id=emp_id,
                attribute_name=COUNTRY_ATTRIBUTE,
                old_value="AE",
                new_value="SA",
                effective_from=date(2026, 5, 1),
                changed_by_user_id=admin_user.id,
                reason="moves next month",
            )
        )
        await db_session.commit()
        approved = await client.post(
            f"/api/v1/payroll/runs/{draft['id']}/approve", headers=_h(admin)
        )
        assert approved.status_code == 200, approved.text
    await _cleanup_period(db_session, START, END)
