"""Audit 2026-12-01 correctness must-fix (owner, 2 Dec 2026): M1-M4, H6 and F1.

- M1: review decisions are refused on payroll-locked days.
- M2: leave and reassignment detail, and the standing assignments list, follow DEC-57 scope.
- M3: only a visible alert can be resolved, and the resolve is audited.
- M4: a failing draft-time report no longer breaks the payroll transaction.
- H6: the payroll draft stays manual; the Admin dashboard lists months without a draft.
- F1: a new worksite is offered the active Worksites time rules of its kind (wizard), and a
  new site in an import gets a warning listing the rules it won't be in.
"""

import random
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text

from fw.core.clock import site_today
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.attendance import AttendanceService
from fw.modules.attendance.models import AttendanceCalculation
from fw.modules.audit.models import AuditLog
from fw.modules.imports.models import ImportRow
from fw.modules.imports.service import ImportService
from fw.modules.jobs.models import JobItem, Worksite
from fw.modules.notifications.models import Alert
from fw.modules.payroll import PayrollService
from fw.modules.payroll.models import PayrollRun
from fw.modules.reports import listeners as report_listeners
from fw.modules.reports.service import ReportService
from fw.modules.scheduling.models import LeaveRequest, StandingAssignment
from fw.modules.settings.models import TimeRule
from tests.test_batch6_features import db_required, get_admin_user_and_token
from tests.test_dec57_scope import _build, _person

pytestmark = [db_required, pytest.mark.asyncio]


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def ctx():
    scenario = await _build()
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, scenario


# --- M1 ------------------------------------------------------------------------------------


async def test_decision_refused_on_payroll_locked_day(ctx, monkeypatch) -> None:
    client, s = ctx
    async with async_session_factory() as session:
        calc = AttendanceCalculation(
            attendance_record_id=s.rec_wa.id,
            version_no=1,
            input_hash=uuid4().hex,
            review_reasons=["LATE_ARRIVAL"],
        )
        session.add(calc)
        await session.flush()
        await session.execute(
            text("UPDATE attendance_records SET current_calculation_id = :c WHERE id = :r"),
            {"c": calc.id, "r": s.rec_wa.id},
        )
        await session.commit()

    async def locked(_session, _emp, _day) -> bool:
        return True

    monkeypatch.setattr(AttendanceService, "is_payroll_locked", staticmethod(locked))
    resp = await client.post(
        f"/api/v1/attendance/{s.rec_wa.id}/decisions",
        headers=_h(s.eng_token),
        json={"decision": "APPROVED"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "PAYROLL_LOCKED"

    monkeypatch.undo()
    # The day is today: let it be decided (the scheduled-end rule has its own tests).
    monkeypatch.setattr("fw.modules.attendance.service.decision_is_open", lambda _at: True)
    ok = await client.post(
        f"/api/v1/attendance/{s.rec_wa.id}/decisions",
        headers=_h(s.eng_token),
        json={"decision": "APPROVED"},
    )
    assert ok.status_code == 200, ok.text


# --- M2 ------------------------------------------------------------------------------------


async def test_leave_detail_follows_request_scope(ctx) -> None:
    client, s = ctx
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        day = site_today("AE") + timedelta(days=30)
        leaves = {}
        for who in (s.wa, s.wb):
            lr = LeaveRequest(
                employee_id=who.id,
                leave_type="ANNUAL",
                from_date=day,
                to_date=day,
                reason="test",
                recorded_by_user_id=admin.id,
            )
            session.add(lr)
            await session.flush()
            leaves[who.id] = lr.id
        await session.commit()
    own = await client.get(f"/api/v1/leave-requests/{leaves[s.wa.id]}", headers=_h(s.sup_a_token))
    assert own.status_code == 200, own.text
    other = await client.get(f"/api/v1/leave-requests/{leaves[s.wb.id]}", headers=_h(s.sup_a_token))
    assert other.status_code == 404
    admin_view = await client.get(
        f"/api/v1/leave-requests/{leaves[s.wb.id]}", headers=_h(s.admin_token)
    )
    assert admin_view.status_code == 200


async def test_standing_assignments_list_follows_scope(ctx) -> None:
    client, s = ctx
    async with async_session_factory() as session:
        # Neither worker is in Supervisor A's crew. One works only on unassigned site U, the
        # other on A's site (which puts them in A's directory, DEC-57).
        only_u, _ = await _person(session, "WORKER", "Only U")
        on_mine, _ = await _person(session, "WORKER", "On A")
        item_a = (
            await session.execute(select(JobItem).where(JobItem.worksite_id == s.site_a.id))
        ).scalar_one()
        start = site_today("AE") - timedelta(days=3)
        row_u = StandingAssignment(
            employee_id=only_u.id, job_item_id=s.item_u.id, start_date=start, is_active=True
        )
        row_a = StandingAssignment(
            employee_id=on_mine.id, job_item_id=item_a.id, start_date=start, is_active=True
        )
        session.add_all([row_u, row_a])
        await session.commit()

    async def seen(token: str, employee_id) -> set[str]:
        resp = await client.get(
            f"/api/v1/standing-assignments?employee_id={employee_id}", headers=_h(token)
        )
        assert resp.status_code == 200, resp.text
        return {r["id"] for r in resp.json()}

    assert str(row_u.id) not in await seen(s.sup_a_token, only_u.id)
    assert str(row_a.id) in await seen(s.sup_a_token, on_mine.id)
    assert str(row_u.id) in await seen(s.admin_token, only_u.id)


# --- M3 ------------------------------------------------------------------------------------


async def test_only_visible_alerts_can_be_resolved_and_resolves_are_audited(ctx) -> None:
    client, s = ctx
    async with async_session_factory() as session:
        admin_alert = Alert(
            alert_type="JOB_FAILURE",
            title="Admin only",
            message="test",
            ref_type="TEST",
            ref_id=uuid4(),
            target_role="ADMIN",
        )
        crew_alert = Alert(
            alert_type="NO_SIGNAL",
            title="Crew worker",
            message="test",
            ref_type="TEST",
            ref_id=uuid4(),
            employee_id=s.wa.id,
        )
        session.add_all([admin_alert, crew_alert])
        await session.commit()
    refused = await client.post(
        f"/api/v1/alerts/{admin_alert.id}/resolve", headers=_h(s.sup_a_token)
    )
    assert refused.status_code == 404
    mine = await client.post(
        f"/api/v1/alerts/{crew_alert.id}/resolve",
        headers=_h(s.sup_a_token),
        json={"note": "Phone charged"},
    )
    assert mine.status_code == 200, mine.text
    assert mine.json()["status"] == "RESOLVED"
    by_admin = await client.post(
        f"/api/v1/alerts/{admin_alert.id}/resolve", headers=_h(s.admin_token)
    )
    assert by_admin.status_code == 200
    async with async_session_factory() as session:
        logs = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "ALERT_RESOLVED",
                        AuditLog.entity_id.in_([str(admin_alert.id), str(crew_alert.id)]),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert {log.entity_id for log in logs} == {str(admin_alert.id), str(crew_alert.id)}
        assert any(log.reason == "Phone charged" for log in logs)


# --- M4 ------------------------------------------------------------------------------------


async def test_failing_draft_reports_leave_the_payroll_transaction_usable(monkeypatch) -> None:
    async def broken(session, **_kw) -> None:
        await session.execute(text("SELECT 1 / 0"))  # aborts the (sub)transaction

    monkeypatch.setattr(ReportService, "generate_month_end_reports", staticmethod(broken))
    run_id = uuid4()
    async with async_session_factory() as session:
        await report_listeners.handle_payroll_run_created(
            SimpleNamespace(payroll_run_id=run_id),  # type: ignore[arg-type]
            session,
        )
        # Before the fix the transaction was aborted here and every statement failed.
        assert (await session.execute(text("SELECT 1"))).scalar() == 1
        alert = (
            await session.execute(
                select(Alert).where(
                    Alert.alert_type == "MONTH_END_REPORTS_FAILED", Alert.ref_id == run_id
                )
            )
        ).scalar_one()
        assert alert.target_role == "ADMIN"
        await session.rollback()


# --- H6 ------------------------------------------------------------------------------------


async def test_dashboard_reminds_admin_until_last_month_has_a_draft(ctx) -> None:
    client, s = ctx
    first = site_today("AE").replace(day=1)
    prev_end = first - timedelta(days=1)
    prev_start = prev_end.replace(day=1)
    created: PayrollRun | None = None
    async with async_session_factory() as session:
        missing = await PayrollService.missing_previous_month_drafts(session)
        if ("AE", prev_start, prev_end) in missing:
            resp = await client.get("/api/v1/dashboard/summary", headers=_h(s.admin_token))
            assert resp.status_code == 200, resp.text
            assert {
                "country": "AE",
                "period_start": str(prev_start),
                "period_end": str(prev_end),
            } in resp.json()["payroll_draft_reminders"]
            created = PayrollRun(
                period_start=prev_start, period_end=prev_end, country="AE", status="DRAFT"
            )
            session.add(created)
            await session.commit()
    try:
        async with async_session_factory() as session:
            missing = await PayrollService.missing_previous_month_drafts(session)
            assert ("AE", prev_start, prev_end) not in missing
        sup = await client.get("/api/v1/dashboard/summary", headers=_h(s.sup_a_token))
        assert sup.status_code == 200
        assert sup.json()["payroll_draft_reminders"] is None
    finally:
        if created is not None:
            async with async_session_factory() as session:
                await session.execute(delete(PayrollRun).where(PayrollRun.id == created.id))
                await session.commit()


# --- F1 ------------------------------------------------------------------------------------


def _job_number(kind: str) -> str:
    return f"27{kind}{random.randint(10000, 99999)}"


async def _worksites_rule(site_ids: list, name: str) -> TimeRule:
    async with async_session_factory() as session:
        rule = TimeRule(
            name=name,
            country="AE",
            scope_type="WORKSITES",
            start_date=site_today("AE") - timedelta(days=10),
            break_minutes=60,
            is_active=True,
        )
        rule.set_worksites(site_ids)
        session.add(rule)
        await session.commit()
        return rule


async def test_new_worksite_offered_and_added_to_same_kind_rules(ctx) -> None:
    client, s = ctx  # the scenario's sites are kind A (26A...)
    sfx = uuid4().hex[:6]
    same = await _worksites_rule([s.site_a.id], f"F1 same {sfx}")
    async with async_session_factory() as session:
        b_site = Worksite(
            job_number=_job_number("B"),
            job_name="F1 indoor",
            group_id=s.site_a.group_id,
            zone_id=s.site_a.zone_id,
            country="AE",
            is_active=True,
        )
        session.add(b_site)
        await session.commit()
    other = await _worksites_rule([b_site.id], f"F1 other {sfx}")
    job = _job_number("A")
    try:
        opts = await client.get(
            f"/api/v1/worksites/time-rule-options?job_number={job}&country=AE",
            headers=_h(s.admin_token),
        )
        assert opts.status_code == 200, opts.text
        by_id = {o["id"]: o for o in opts.json()}
        assert by_id[str(same.id)]["same_kind"] is True
        assert by_id[str(other.id)]["same_kind"] is False
        assert by_id[str(same.id)]["kinds"] == ["A"]
        # Same kind first.
        order = [o["id"] for o in opts.json()]
        assert order.index(str(same.id)) < order.index(str(other.id))

        assert (
            await client.get(
                f"/api/v1/worksites/time-rule-options?job_number={job}&country=AE",
                headers=_h(s.sup_a_token),
            )
        ).status_code == 403

        payload = {
            "job_number": job,
            "job_name": "F1 new site",
            "group_id": str(s.site_a.group_id),
            "zone_id": str(s.site_a.zone_id),
            "country": "AE",
        }
        bad = await client.post(
            "/api/v1/worksites",
            headers=_h(s.admin_token),
            json={**payload, "time_rule_ids": [str(uuid4())]},
        )
        assert bad.status_code == 422, bad.text
        created = await client.post(
            "/api/v1/worksites",
            headers=_h(s.admin_token),
            json={**payload, "time_rule_ids": [str(same.id)]},
        )
        assert created.status_code == 201, created.text
        new_id = created.json()["id"]
        async with async_session_factory() as session:
            rule = (
                await session.execute(select(TimeRule).where(TimeRule.id == same.id))
            ).scalar_one()
            assert new_id in {str(w) for w in rule.worksite_ids}
            untouched = (
                await session.execute(select(TimeRule).where(TimeRule.id == other.id))
            ).scalar_one()
            assert new_id not in {str(w) for w in untouched.worksite_ids}
            audit = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "UPDATE_TIME_RULE",
                        AuditLog.entity_id == str(same.id),
                    )
                )
            ).scalar_one()
            assert audit.diff["worksite_added"]["job_number"] == job
    finally:
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE time_rules SET is_active = false WHERE id = ANY(:ids)"),
                {"ids": [same.id, other.id]},
            )
            await session.commit()


async def test_import_warns_new_site_about_same_kind_rules(ctx) -> None:
    _client, s = ctx
    sfx = uuid4().hex[:6]
    rule_a = await _worksites_rule([s.site_a.id], f"F1 import A {sfx}")
    rule_b = await _worksites_rule([s.site_b.id], f"F1 import B {sfx}")  # also kind A
    try:
        new_job, covered_job = _job_number("A"), _job_number("A")
        rows = [
            ImportRow(
                sheet="Worksites",
                row_number=5,
                natural_key=new_job,
                action="NEW",
                status="OK",
                codes=[],
                messages=[],
                normalized={"job_number": new_job, "country": "AE"},
            ),
            ImportRow(
                sheet="Worksites",
                row_number=6,
                natural_key=covered_job,
                action="NEW",
                status="OK",
                codes=[],
                messages=[],
                normalized={"job_number": covered_job, "country": "AE"},
            ),
            # The same file puts the second site in rule B.
            ImportRow(
                sheet="Time_Rules",
                row_number=5,
                natural_key=f"{rule_b.name}",
                action="UPDATED",
                status="OK",
                codes=[],
                messages=[],
                normalized={"rule_name": rule_b.name, "worksites": covered_job},
            ),
        ]
        async with async_session_factory() as session:
            added = await ImportService._warn_new_sites_outside_time_rules(session, rows)
        assert added == 2
        first, second = rows[0], rows[1]
        assert first.status == "WARNING" and "TIME_RULES_NOT_JOINED" in first.codes
        msg = first.messages[-1]["message"]
        assert rule_a.name in msg and rule_b.name in msg
        second_msg = second.messages[-1]["message"]
        assert rule_a.name in second_msg and rule_b.name not in second_msg
    finally:
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE time_rules SET is_active = false WHERE id = ANY(:ids)"),
                {"ids": [rule_a.id, rule_b.id]},
            )
            await session.commit()
