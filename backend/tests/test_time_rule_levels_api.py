"""Time rule levels through the API and the database (DEC-71, owner 2 Dec 2026).

- Permissions per role and scope: Company default, season and Drivers rules are Admin only;
  Worksites rules Admin, Engineer and Superintendent for worksites in their scope; Employee rules
  the same roles for employees in their scope. Everyone sees the rules for their scope.
- A change can't take effect inside an approved payroll period.
- An edit can clear a time or the end date; ``effective_from`` splits the rule.
- The phone's DAY_PLAN carries the same planned times as the attendance calculation (one
  resolver), on a mixed day with the crew break.
- Migration 0033: TEAM rules become Employee rules; outdoor-only Company rules become Worksites
  rules over the A and C sites, indoor-only over the B sites.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, text, update

from fw.core.clock import site_today
from fw.core.db import async_session_factory
from fw.modules.attendance import AttendanceService
from fw.modules.jobs import Worksite, WorksiteSupervisor
from fw.modules.org import EmployeeReportingLine
from fw.modules.payroll.models import EmployeeSalary, PayrollRun
from fw.modules.scheduling import ScheduledWork
from fw.modules.settings.models import TimeRule
from fw.modules.sync import SyncService
from tests.ids import unique_job_number
from tests.test_batch6_features import db_required, get_admin_user_and_token
from tests.test_day_close_absent import _calcs, _not_on
from tests.test_dec57_scope import _person, _site
from tests.test_holiday_sync import _client

pytestmark = [pytest.mark.asyncio, db_required]

FAR = date(2031, 2, 1)  # clear of other tests' payroll and day plans


@dataclass
class Scope:
    admin: dict[str, str]
    supt: dict[str, str]  # superintendent over the supervisor below
    eng: dict[str, str]  # engineer with no one in scope
    sup: dict[str, str]  # supervisor: view only
    site_in: UUID  # assigned to the supervisor
    site_out: UUID
    worker_in: UUID  # reports to the supervisor
    worker_out: UUID


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _scope() -> Scope:
    async with async_session_factory() as session:
        _, admin_token = await get_admin_user_and_token(session)
        supt, supt_token = await _person(session, "SUPERINTENDENT", "Supt")
        _eng, eng_token = await _person(session, "ENGINEER", "Eng")
        sup, sup_token = await _person(session, "SUPERVISOR", "Sup")
        w_in, _ = await _person(session, "WORKER", "In")
        w_out, _ = await _person(session, "WORKER", "Out")
        ws_in, _ = await _site(session, "TR in scope")
        ws_out, _ = await _site(session, "TR out of scope")
        session.add_all(
            [
                EmployeeReportingLine(
                    employee_id=sup.id, manager_id=supt.id, relationship="SUPERINTENDENT"
                ),
                EmployeeReportingLine(
                    employee_id=w_in.id, manager_id=sup.id, relationship="SUPERVISOR"
                ),
                WorksiteSupervisor(worksite_id=ws_in.id, supervisor_id=sup.id, is_active=True),
            ]
        )
        await session.commit()
        return Scope(
            _h(admin_token),
            _h(supt_token),
            _h(eng_token),
            _h(sup_token),
            ws_in.id,
            ws_out.id,
            w_in.id,
            w_out.id,
        )


def _body(level: str, **kw) -> dict:
    body: dict[str, object] = {
        "name": f"{level.title()} {uuid4().hex[:5]}",
        "country": "AE",
        "level": level,
        "start_date": str(FAR),
        "first_site_start": "06:40:00",
    }
    if level == "COMPANY_SEASON":
        body["end_date"] = str(FAR + timedelta(days=30))
    if level == "COMPANY_DEFAULT":
        body.update(
            accommodation_start="05:00:00",
            break_minutes=30,
            last_site_end="15:30:00",
            accommodation_end="17:00:00",
        )
    body.update({k: (str(v) if isinstance(v, UUID | date) else v) for k, v in kw.items()})
    return body


async def test_permissions_per_role_and_scope() -> None:
    s = await _scope()
    async with _client() as c:

        async def post(headers, body) -> int:
            r = await c.post("/api/v1/time-rules", headers=headers, json=body)
            return r.status_code

        # Company default, season and Drivers: Admin only.
        for level in ("COMPANY_DEFAULT", "COMPANY_SEASON", "DRIVERS"):
            assert await post(s.supt, _body(level)) == 403, level
            assert await post(s.eng, _body(level)) == 403, level
        assert await post(s.admin, _body("COMPANY_SEASON", country="SA")) == 201

        # Worksites: in-scope sites only.
        assert await post(s.supt, _body("WORKSITES", worksite_ids=[str(s.site_in)])) == 201
        both = [str(s.site_in), str(s.site_out)]
        assert await post(s.supt, _body("WORKSITES", worksite_ids=both)) == 403
        assert await post(s.eng, _body("WORKSITES", worksite_ids=[str(s.site_in)])) == 403
        assert await post(s.sup, _body("WORKSITES", worksite_ids=[str(s.site_in)])) == 403
        r = await c.post(
            "/api/v1/time-rules",
            headers=s.admin,
            json=_body("WORKSITES", worksite_ids=[str(s.site_out)]),
        )
        assert r.status_code == 201
        out_rule = r.json()

        # Employee: in-scope people only.
        assert await post(s.supt, _body("EMPLOYEE", scope_employee_id=s.worker_in)) == 201
        assert await post(s.supt, _body("EMPLOYEE", scope_employee_id=s.worker_out)) == 403
        assert await post(s.admin, _body("EMPLOYEE", scope_employee_id=s.worker_out)) == 201

        # Editing or ending a rule outside scope is refused too.
        r = await c.patch(
            f"/api/v1/time-rules/{out_rule['id']}",
            headers=s.supt,
            json={"version": out_rule["version"], "break_minutes": 20},
        )
        assert r.status_code == 403
        r = await c.delete(f"/api/v1/time-rules/{out_rule['id']}", headers=s.supt)
        assert r.status_code == 403

        # View: everyone, for their scope. The supervisor sees the in-scope site and person.
        r = await c.get("/api/v1/time-rules", headers=s.sup, params={"worksite_id": str(s.site_in)})
        assert r.status_code == 200 and len(r.json()) == 1
        r = await c.get(
            "/api/v1/time-rules", headers=s.sup, params={"worksite_id": str(s.site_out)}
        )
        assert r.json() == []
        r = await c.get(
            "/api/v1/time-rules", headers=s.sup, params={"employee_id": str(s.worker_in)}
        )
        assert len(r.json()) == 1
        r = await c.get(
            "/api/v1/time-rules", headers=s.sup, params={"employee_id": str(s.worker_out)}
        )
        assert r.json() == []
        r = await c.get("/api/v1/time-rules", headers=s.sup, params={"level": "COMPANY_SEASON"})
        assert r.status_code == 200 and all(x["level"] == "COMPANY_SEASON" for x in r.json())
        assert r.json()  # company rules are visible to everyone


async def test_payroll_approved_month_refuses_changes_from_inside_it() -> None:
    s = await _scope()
    p_start, p_end = date(2031, 3, 1), date(2031, 3, 31)
    async with _client() as c:
        # A rule from February, made before March's payroll was approved.
        r = await c.post(
            "/api/v1/time-rules",
            headers=s.admin,
            json=_body("EMPLOYEE", scope_employee_id=s.worker_in, start_date=FAR),
        )
        rule = r.json()
    async with async_session_factory() as session:
        await session.execute(
            delete(PayrollRun).where(PayrollRun.period_start == p_start, PayrollRun.country == "AE")
        )
        run = PayrollRun(period_start=p_start, period_end=p_end, country="AE", status="APPROVED")
        session.add(run)
        await session.commit()
        run_id = run.id
    try:
        async with _client() as c:

            async def post(**kw) -> tuple[int, str]:
                body = _body("EMPLOYEE", scope_employee_id=s.worker_in, **kw)
                r = await c.post("/api/v1/time-rules", headers=s.admin, json=body)
                return r.status_code, r.json().get("code", "")

            assert await post(start_date=date(2031, 3, 10)) == (409, "PAYROLL_APPROVED")
            # Open-ended from February would change March too.
            assert (await post(start_date=date(2031, 2, 10)))[0] == 409
            assert (await post(start_date=date(2031, 2, 10), end_date=date(2031, 2, 28)))[0] == 201
            assert (await post(start_date=date(2031, 4, 1)))[0] == 201

            async def patch(body) -> int:
                r = await c.patch(
                    f"/api/v1/time-rules/{rule['id']}",
                    headers=s.admin,
                    json={"version": rule["version"], **body},
                )
                if r.status_code == 409:
                    assert r.json()["code"] == "PAYROLL_APPROVED", r.text
                return r.status_code

            assert await patch({"effective_from": "2031-03-05", "break_minutes": 15}) == 409
            assert await patch({"break_minutes": 15}) == 409  # the whole rule, March included
            # Deactivating the whole rule would change March too: refused.
            r = await c.delete(f"/api/v1/time-rules/{rule['id']}", headers=s.admin)
            assert r.status_code == 409
            assert await patch({"effective_from": "2031-04-01", "break_minutes": 15}) == 200
    finally:
        async with async_session_factory() as session:
            await session.execute(delete(PayrollRun).where(PayrollRun.id == run_id))
            await session.commit()


async def test_edit_clears_a_time_and_the_end_date_and_effective_from_splits() -> None:
    s = await _scope()
    async with _client() as c:
        r = await c.post(
            "/api/v1/time-rules",
            headers=s.admin,
            json=_body(
                "EMPLOYEE",
                scope_employee_id=s.worker_in,
                last_site_end="14:00:00",
                end_date=FAR + timedelta(days=60),
            ),
        )
        rule = r.json()
        r = await c.patch(
            f"/api/v1/time-rules/{rule['id']}",
            headers=s.admin,
            json={"version": rule["version"], "last_site_end": None, "end_date": None},
        )
        assert r.status_code == 200, r.text
        (edited,) = r.json()
        assert edited["last_site_end"] is None and edited["end_date"] is None
        assert edited["first_site_start"] == "06:40:00"  # not sent: kept

        split_on = FAR + timedelta(days=10)
        r = await c.patch(
            f"/api/v1/time-rules/{rule['id']}",
            headers=s.admin,
            json={
                "version": edited["version"],
                "effective_from": str(split_on),
                "first_site_start": "07:05:00",
            },
        )
        assert r.status_code == 200, r.text
        old, new = r.json()
        assert old["end_date"] == str(split_on - timedelta(days=1))
        assert old["first_site_start"] == "06:40:00"
        assert new["start_date"] == str(split_on) and new["end_date"] is None
        assert new["first_site_start"] == "07:05:00" and new["last_site_end"] is None
        assert new["scope_employee_id"] == str(s.worker_in)


async def test_phone_day_plan_matches_attendance_on_a_mixed_day() -> None:
    today = site_today("AE")
    async with async_session_factory() as session:
        worker, _ = await _person(session, "WORKER", "Mixed")
        worker.weekly_off_day = _not_on(today)
        first, item_1 = await _site(session, "Mixed first")
        last, item_2 = await _site(session, "Mixed last")
        for seq, (ws, item) in enumerate(((first, item_1), (last, item_2)), start=1):
            session.add(
                ScheduledWork(
                    employee_id=worker.id,
                    job_item_id=item.id,
                    worksite_id=ws.id,
                    work_date=today,
                    assigned_hours=Decimal("4"),
                    sequence=seq,
                    status="ACTIVE",
                    source="DIRECT",
                )
            )
        session.add(
            EmployeeSalary(
                employee_id=worker.id,
                effective_from=today - timedelta(days=30),
                standard_hours=8,
                basic_salary=1000,
                break_minutes=45,
            )
        )
        rules = []
        for name, ws, fields in (
            ("First site", first, {"first_site_start": time(6, 10), "last_site_end": time(13, 0)}),
            ("Last site", last, {"first_site_start": time(8, 0), "last_site_end": time(17, 20)}),
        ):
            rule = TimeRule(
                name=f"{name} {uuid4().hex[:4]}",
                country="AE",
                scope_type="WORKSITES",
                start_date=today - timedelta(days=1),
                end_date=today + timedelta(days=1),
                break_minutes=100 if name == "Last site" else 50,
                **fields,
            )
            rule.worksite_links = []
            rule.set_worksites([ws.id])
            session.add(rule)
            rules.append(rule)
        await session.commit()
        worker_id = worker.id
        last_label = f"{last.job_number} {last.job_name}"

    async with async_session_factory() as session:
        record = await AttendanceService.recalculate_day(session, worker_id, today)
        await session.commit()
        assert record is not None
        calc = (await _calcs(session, record))[-1]
        snap = await SyncService.build_snapshot(session, worker_id)
    (plan,) = [
        e.payload
        for e in snap.entities
        if e.entity_type == "DAY_PLAN" and e.entity_id == today.isoformat()
    ]
    assert plan is not None and plan["status"] == "WORKING"
    # Start from the first site, end from the last, the longest site break beats the crew 45.
    assert calc.planned_first_site_start == time(6, 10)
    assert calc.planned_last_site_end == time(17, 20)
    assert calc.planned_break_minutes == 100
    assert plan["planned"]["first_site_start"] == "06:10"
    assert plan["planned"]["last_site_end"] == "17:20"
    assert plan["planned"]["break_minutes"] == 100
    sources = calc.inputs_snapshot["planned_sources"]
    assert sources["last_site_end"]["site"] == last_label
    assert sources["break_minutes"]["level_label"] == "Worksites"

    async with async_session_factory() as session:
        await session.execute(
            update(TimeRule).where(TimeRule.id.in_([r.id for r in rules])).values(is_active=False)
        )
        await session.commit()


# --- migration 0033 -----------------------------------------------------------------------------

_BACKEND = Path(__file__).resolve().parents[1]


def _alembic(*args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=_BACKEND,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


async def test_migration_turns_team_and_outdoor_rules_into_levels() -> None:
    async with async_session_factory() as session:
        mgr, _ = await _person(session, "SUPERVISOR", "Mgr")
        crew = [(await _person(session, "WORKER", f"Crew {i}"))[0] for i in range(2)]
        gone, _ = await _person(session, "WORKER", "Left")
        session.add_all(
            [
                EmployeeReportingLine(
                    employee_id=e.id, manager_id=mgr.id, relationship="SUPERVISOR"
                )
                for e in crew
            ]
            + [
                EmployeeReportingLine(
                    employee_id=gone.id,
                    manager_id=mgr.id,
                    relationship="SUPERVISOR",
                    is_active=False,
                )
            ]
        )
        ws_any, _item = await _site(session, "Kind template")
        sites = {}
        for kind in ("A", "B", "C"):
            ws = Worksite(
                job_number=unique_job_number(f"27{kind}"),
                job_name=f"Mig {kind}",
                group_id=ws_any.group_id,
                zone_id=ws_any.zone_id,
                country="SA",
                is_active=True,
            )
            session.add(ws)
            sites[kind] = ws
        # Active Worksites rules of other tests would come back as all-site rules after the
        # downgrade and upgrade: end them first (scratch database).
        await session.execute(
            update(TimeRule).where(TimeRule.scope_type == "WORKSITES").values(is_active=False)
        )
        await session.commit()
        mgr_id, crew_ids = mgr.id, sorted(e.id for e in crew)
        site_ids = {k: v.id for k, v in sites.items()}
    sfx = uuid4().hex[:6]

    _alembic("downgrade", "0032_scheduled_job_runs")
    try:
        async with async_session_factory() as session:
            ins = (
                "INSERT INTO time_rules (id, name, country, scope_type, scope_employee_id, "
                "applies_to, start_date, end_date, first_site_start, break_minutes, is_active, "
                "version, created_at, updated_at) VALUES (gen_random_uuid(), :n, :c, :s, :e, "
                ":a, :d, :end, '06:00', 120, true, 1, now(), now())"
            )
            for name, scope, emp, applies in (
                (f"Team {sfx}", "TEAM", mgr_id, "ALL"),
                (f"Outdoor {sfx}", "COMPANY", None, "OUTDOOR_ONLY"),
                (f"Indoor {sfx}", "COMPANY", None, "INDOOR_ONLY"),
            ):
                await session.execute(
                    text(ins),
                    {
                        "n": name,
                        "c": "SA",
                        "s": scope,
                        "e": emp,
                        "a": applies,
                        "d": date(2026, 6, 1),
                        "end": date(2026, 9, 1),
                    },
                )
            await session.commit()
    finally:
        _alembic("upgrade", "head")

    async with async_session_factory() as session:
        rows = (
            (await session.execute(select(TimeRule).where(TimeRule.name.like(f"% {sfx}"))))
            .scalars()
            .all()
        )
        by = {(r.name.split()[0], r.scope_type, r.is_active): r for r in rows}
        assert not by[("Team", "TEAM", False)].is_active  # kept as history
        people = sorted(
            r.scope_employee_id
            for r in rows
            if r.scope_type == "EMPLOYEE" and r.is_active and r.scope_employee_id is not None
        )
        assert people == crew_ids  # the active crew only
        for r in rows:
            if r.scope_type == "EMPLOYEE":
                assert (r.start_date, r.end_date, r.break_minutes) == (
                    date(2026, 6, 1),
                    date(2026, 9, 1),
                    120,
                )
        outdoor = by[("Outdoor", "WORKSITES", True)]
        indoor = by[("Indoor", "WORKSITES", True)]
        # Every SA site of kind A or C (other tests' too), and only those; B for indoor.
        assert {site_ids["A"], site_ids["C"]} <= set(outdoor.worksite_ids)
        assert site_ids["B"] in set(indoor.worksite_ids)
        kinds = dict(
            (await session.execute(select(Worksite.id, Worksite.job_number))).tuples().all()
        )
        assert {kinds[w][2] for w in outdoor.worksite_ids} == {"A", "C"}
        assert {kinds[w][2] for w in indoor.worksite_ids} == {"B"}
        audit = (
            await session.execute(
                text(
                    "SELECT count(*) FROM audit_logs WHERE action = 'TIME_RULE_MIGRATED' "
                    "AND entity_id = ANY(:ids)"
                ),
                {"ids": [str(r.id) for r in rows if r.scope_type != "EMPLOYEE"]},
            )
        ).scalar_one()
        assert audit == 3
        for r in rows:
            r.is_active = False
        await session.commit()


# --- import -------------------------------------------------------------------------------------


async def test_import_levels_worksites_and_employee_columns() -> None:
    import io

    import openpyxl

    from fw.modules.imports import generate_import_template_bytes
    from fw.modules.org import Employee

    s = await _scope()
    async with async_session_factory() as session:
        site = (
            await session.execute(select(Worksite).where(Worksite.id == s.site_in))
        ).scalar_one()
        worker = (
            await session.execute(select(Employee).where(Employee.id == s.worker_in))
        ).scalar_one()
        job, tally = site.job_number, worker.tally_id
    sfx = uuid4().hex[:6]
    wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
    ws = wb["Time_Rules"]
    header_row = next(r for r in range(1, 10) if any(c.value == "rule_name" for c in ws[r]))
    col = {str(c.value): int(c.column or 0) for c in ws[header_row] if c.value}
    assert list(col)[-3:] == ["level", "worksites", "employee"]  # new columns at the end
    for r in range(header_row + 1, ws.max_row + 1):
        for c in ws[r]:
            c.value = None
    rows = [
        {"rule_name": f"Site {sfx}", "level": "WORKSITES", "worksites": f"{job}, {job}"},
        {"rule_name": f"Person {sfx}", "level": "EMPLOYEE", "employee": tally},
        {"rule_name": f"Season {sfx}", "level": "COMPANY_SEASON", "end_date": "2031-03-01"},
        {"rule_name": f"Old drivers {sfx}", "scope_type": "DRIVERS", "applies_to": "ALL"},
        {"rule_name": f"Team {sfx}", "scope_type": "TEAM", "scope_id": tally},
        {"rule_name": f"Outdoor {sfx}", "scope_type": "COMPANY", "applies_to": "OUTDOOR_ONLY"},
        {"rule_name": f"No sites {sfx}", "level": "WORKSITES"},
        {"rule_name": f"Bad site {sfx}", "level": "WORKSITES", "worksites": "98B00001"},
        {"rule_name": f"No end {sfx}", "level": "COMPANY_SEASON"},
    ]
    for i, extra in enumerate(rows):
        values = {
            "country": "AE",
            "start_date": "2031-02-01",
            "first_site_start": "06:20",
            "break_minutes": 40,
            **extra,
        }
        for key, value in values.items():
            ws.cell(row=header_row + 1 + i, column=col[key], value=value)
    buf = io.BytesIO()
    wb.save(buf)

    async with _client() as c:
        resp = await c.post(
            "/api/v1/imports?sheets=Time_Rules",
            headers=s.admin,
            files={"file": ("tr.xlsx", buf.getvalue(), "application/octet-stream")},
        )
        assert resp.status_code == 201, resp.text
        batch = resp.json()["batch_id"]
        prev = await c.get(f"/api/v1/imports/{batch}/preview?sheet=Time_Rules", headers=s.admin)

        def _name(row: dict) -> str:
            v = row["normalized"].get("rule_name")
            return v["value"] if isinstance(v, dict) else v

        codes = {_name(r): (r["status"], r["codes"]) for r in prev.json()["rows"]}
        expect_error = {
            f"Team {sfx}": "TEAM_RULES_REMOVED",
            f"Outdoor {sfx}": "APPLIES_TO_REMOVED",
            f"No sites {sfx}": "REQUIRED_VALUE_MISSING",
            f"Bad site {sfx}": "REFERENCE_NOT_FOUND",
            f"No end {sfx}": "SEASON_NEEDS_END_DATE",
        }
        for name, code in expect_error.items():
            assert codes[name][0] == "ERROR" and code in codes[name][1], (name, codes[name])
        for name in (f"Site {sfx}", f"Person {sfx}", f"Season {sfx}", f"Old drivers {sfx}"):
            assert codes[name][0] != "ERROR", (name, codes[name])

    # The valid rows alone commit.
    for i in range(len(rows)):
        if rows[i]["rule_name"] in expect_error:
            for c_ in ws[header_row + 1 + i]:
                c_.value = None
    buf = io.BytesIO()
    wb.save(buf)
    async with _client() as c:
        resp = await c.post(
            "/api/v1/imports?sheets=Time_Rules",
            headers=s.admin,
            files={"file": ("tr.xlsx", buf.getvalue(), "application/octet-stream")},
        )
        assert resp.json()["can_commit"] is True, resp.text
        commit = await c.post(f"/api/v1/imports/{resp.json()['batch_id']}/commit", headers=s.admin)
        assert commit.status_code == 200, commit.text
    async with async_session_factory() as session:
        made = {
            r.name.split()[0]: r
            for r in (await session.execute(select(TimeRule).where(TimeRule.name.like(f"% {sfx}"))))
            .scalars()
            .all()
        }
        assert set(made) == {"Site", "Person", "Season", "Old"}
        assert made["Site"].scope_type == "WORKSITES" and made["Site"].worksite_ids == [s.site_in]
        assert made["Person"].scope_type == "EMPLOYEE"
        assert made["Person"].scope_employee_id == s.worker_in
        assert (made["Season"].scope_type, made["Season"].end_date) == ("COMPANY", date(2031, 3, 1))
        assert made["Old"].scope_type == "DRIVERS"
        for r in made.values():
            r.is_active = False
        await session.commit()
