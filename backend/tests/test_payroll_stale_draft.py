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

        # The overtime is approved after the draft, through the normal decision.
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
