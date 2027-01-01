"""The central country list, country-mismatch warnings and New accommodation (owner, 7 Dec 2026;
DEC-73)."""

import importlib.util
import io
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import text

from fw.core.clock import get_country_timezone, site_countries
from fw.core.config import Settings
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.imports import generate_import_template_bytes
from fw.modules.imports.registry import SHEET_REGISTRY
from fw.modules.imports.service import ImportService
from fw.modules.jobs.models import JobItem, Worksite
from fw.modules.org.models import Employee, Group, Zone
from fw.modules.payroll.breakdown import default_currency
from fw.modules.settings.defaults import DEFAULT_COMPANY_SETTINGS
from fw.rules.countries import (
    SEED_COUNTRIES,
    active_countries,
    countries_differ,
    country_codes,
    currency_for,
    validate_country_code,
)
from fw.rules.geo_bounds import country_bounds
from fw.rules.scheduling.suggestions import CandidateWorker, TargetJobItem, rank_candidates_for_job
from tests.test_batch6_features import create_user_with_token, db_required, get_admin_user_and_token

REPO = Path(__file__).resolve().parents[2]


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- The list itself (no database) -----------------------------------------------------------


def test_everything_reads_the_one_list() -> None:
    assert country_codes() == ("AE", "SA")
    assert site_countries() == country_codes()
    assert active_countries() == SEED_COUNTRIES
    for c in active_countries():
        assert str(get_country_timezone(c.code)) == c.time_zone
        assert default_currency(c.code) == c.currency == currency_for(c.code)
        assert country_bounds(c.code) == c.map_bounds
        assert ("currency", c.code, c.currency, None) in DEFAULT_COMPANY_SETTINGS
        assert (
            "default_weekly_off_day",
            c.code,
            c.default_weekly_off_day,
            None,
        ) in DEFAULT_COMPANY_SETTINGS
    assert currency_for("XX") == "AED" and str(get_country_timezone(None)) == "Asia/Dubai"
    # Every import column with a country list offers exactly the central codes.
    lists = [
        col.allowed_values()
        for sheet in SHEET_REGISTRY.values()
        for col in sheet.columns
        if col.name == "country" and col.allowed_values()
    ]
    assert lists and all(v == list(country_codes()) for v in lists)


def test_unknown_countries_are_refused() -> None:
    assert validate_country_code(" sa ") == "SA"
    with pytest.raises(ValueError, match="Allowed: AE, SA"):
        validate_country_code("OM")
    with pytest.raises(ValidationError):
        Settings(DEPLOYMENT_COUNTRY="OM")
    assert not countries_differ("AE", None) and countries_differ("ae", "SA")


def test_the_web_copy_is_up_to_date() -> None:
    spec = importlib.util.spec_from_file_location(
        "export_countries", REPO / "tools/export_countries.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    generated = (REPO / "web/src/features/countries/countries.generated.ts").read_text("utf-8")
    assert generated == mod.render(), (
        "run: uv run --directory backend python ../tools/export_countries.py"
    )


def test_the_recommendation_warns_but_still_offers_a_worker_from_another_country() -> None:
    job = TargetJobItem(
        job_item_id="j",
        worksite_id="w",
        planned_grade_code="G2B",
        staff_grade_description="Gardener",
        deployment_type="REMOTE",
        required_hours=Decimal("4"),
        country="SA",
    )

    def worker(country: str) -> CandidateWorker:
        return CandidateWorker(
            employee_id=country,
            name=f"W {country}",
            tally_id=country,
            is_active=True,
            join_date=None,
            employment_end_date=None,
            grade_code="G2B",
            staff_grade_description="Gardener",
            weekly_off_day=None,
            standard_hours=Decimal("8"),
            is_on_leave=False,
            is_budget_only=False,
            worked_at_site_recently=False,
            shares_supervisor=False,
            weekly_allocated_hours=Decimal("0"),
            today_allocated_hours=Decimal("0"),
            country=country,
        )

    ranked = {
        sc.worker.country: sc
        for sc in rank_candidates_for_job([worker("AE"), worker("SA")], job, date(2026, 12, 8))
    }
    assert set(ranked) == {"AE", "SA"}  # never a block
    assert ranked["AE"].country_mismatch and not ranked["SA"].country_mismatch
    assert any(w.startswith("Country differs: the employee is AE") for w in ranked["AE"].warnings)
    assert ranked["AE"].is_eligible


# --- With the database -----------------------------------------------------------------------


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        yield c


async def _site(country: str) -> tuple[Worksite, JobItem]:
    async with async_session_factory() as session:
        grp = Group(code=f"GC{uuid4().hex[:5].upper()}", name="Country Group")
        zone = Zone(code=f"ZC{uuid4().hex[:5].upper()}", name="Country Zone")
        session.add_all([grp, zone])
        await session.flush()
        site = Worksite(
            job_number=f"CT{uuid4().hex[:6].upper()}",
            job_name=f"Country site {country}",
            group_id=grp.id,
            zone_id=zone.id,
            country=country,
            is_outdoor=True,
            is_active=True,
        )
        session.add(site)
        await session.flush()
        item = JobItem(
            worksite_id=site.id,
            sub_item_code="A",
            staff_grade_description="Gardener Helper",
            planned_grade_code="G2B",
            frequency_unit="WEEK",
            occurrences_per_period=Decimal("6"),
            period_interval=1,
            required_staff_count=1,
            hours_per_occurrence_per_staff=Decimal("8"),
            start_date=date(2026, 1, 1),
            deployment_type="REMOTE",
            is_active=True,
        )
        session.add(item)
        await session.commit()
        return site, item


async def _person(role: str, country: str) -> Employee:
    async with async_session_factory() as session:
        emp = Employee(
            tally_id=f"CN{uuid4().hex[:7].upper()}",
            name=f"Country {role.title()} {country}",
            role=role,
            country=country,
            is_active=True,
            grade_code="G2B",
            staff_grade_description="Gardener Helper",
        )
        session.add(emp)
        await session.commit()
        return emp


@db_required
@pytest.mark.asyncio
async def test_the_database_links_each_country_to_the_countries_table() -> None:
    """Migration 0045 replaced the three ``country IN (...)`` checks with foreign keys."""
    async with async_session_factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conname IN "
                    "('fk_employees_country', 'fk_worksites_country', "
                    "'fk_public_holidays_country', 'check_employees_country_valid', "
                    "'ck_worksites_country_valid', 'ck_public_holidays_country')"
                )
            )
        ).all()
        codes = (await session.execute(text("SELECT code FROM countries ORDER BY code"))).all()
    assert sorted(name for name, _ in rows) == [
        "fk_employees_country",
        "fk_public_holidays_country",
        "fk_worksites_country",
    ]
    for _name, definition in rows:
        assert "REFERENCES countries(code)" in definition
    assert {c for (c,) in codes} >= {"AE", "SA"}


@db_required
@pytest.mark.asyncio
async def test_api_refuses_an_unknown_country(client) -> None:
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
    res = await client.post(
        "/api/v1/public-holidays",
        headers=_h(admin),
        json={"holiday_date": "2027-01-05", "name": "Nowhere Day", "country": "OM"},
    )
    assert res.status_code == 422, res.text
    assert "AE, SA" in res.text


@db_required
@pytest.mark.asyncio
async def test_planner_recommendations_and_reassignment_preview_warn(client) -> None:
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
    _site_sa, item_sa = await _site("SA")
    ae_worker = await _person("WORKER", "AE")
    day = date.today() + timedelta(days=7)

    res = await client.get(
        f"/api/v1/job-items/{item_sa.id}/recommendations?date={day}&all_roles=true",
        headers=_h(admin),
    )
    assert res.status_code == 200, res.text
    mine = next(c for c in res.json() if c["tally_id"] == ae_worker.tally_id)
    assert mine["country"] == "AE" and mine["country_mismatch"] is True
    assert any(w.startswith("Country differs") for w in mine["warnings"])

    preview = await client.post(
        "/api/v1/reassignment-requests/preview",
        headers=_h(admin),
        json={
            "reassignment_type": "ADD",
            "new_employee_id": str(ae_worker.id),
            "target_job_item_id": str(item_sa.id),
            "date_from": str(day),
            "date_to": str(day),
        },
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["can_submit"] is True
    assert any(w.startswith("Country differs") for w in body["warnings"])


def _workbook(sheets: dict[str, list[dict[str, str]]]) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
    for name, rows in sheets.items():
        ws = wb[name]
        headers = {ws.cell(4, c).value: c for c in range(2, ws.max_column + 1)}
        for r in range(5, ws.max_row + 1):
            ws.cell(r, 1, value="#")
        for i, values in enumerate(rows):
            for col in range(1, ws.max_column + 1):
                ws.cell(5 + i, col).value = None
            for key, val in values.items():
                ws.cell(5 + i, headers[key], value=val)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


@db_required
@pytest.mark.asyncio
async def test_import_preview_warns_on_a_supervisor_from_another_country(client) -> None:
    async with async_session_factory() as session:
        admin_user, admin = await get_admin_user_and_token(session)
    site_sa, _ = await _site("SA")
    site_ae, _ = await _site("AE")
    sup = await _person("SUPERVISOR", "AE")
    content = _workbook(
        {
            "Worksite_Supervisors": [
                {"job_number": site_sa.job_number, "supervisor_tally_id": sup.tally_id},
                {"job_number": site_ae.job_number, "supervisor_tally_id": sup.tally_id},
            ]
        }
    )
    async with async_session_factory() as session:
        prev = await ImportService.parse_and_preview(
            session, content, "sups.xlsx", admin_user.id, selected_sheets=["Worksite_Supervisors"]
        )
        await session.commit()
    res = await client.get(f"/api/v1/imports/{prev.batch_id}/preview", headers=_h(admin))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["can_commit"] is True  # a warning, not an error
    rows = [r for r in body["rows"] if r["sheet"] == "Worksite_Supervisors"]

    def job_of(r: dict) -> str:
        v = r["normalized"]["job_number"]
        return str(v.get("value") if isinstance(v, dict) else v)

    by_job = {job_of(r): r for r in rows}
    assert "COUNTRY_MISMATCH" in by_job[site_sa.job_number]["codes"]
    assert by_job[site_sa.job_number]["status"] == "WARNING"
    assert "COUNTRY_MISMATCH" not in by_job[site_ae.job_number]["codes"]


# --- New accommodation -----------------------------------------------------------------------


@db_required
@pytest.mark.asyncio
async def test_engineer_creates_an_accommodation_and_admin_alone_deactivates(client) -> None:
    async with async_session_factory() as session:
        _, engineer = await create_user_with_token(session, "ENGINEER")
        _, supervisor = await create_user_with_token(session, "SUPERVISOR")
    code = f"ACC-{uuid4().hex[:6].upper()}"
    body = {
        "accommodation_code": f"  {code} ",
        "name": "Camp Test",
        "address": "Al Quoz 4, Dubai",
        "rep_latitude": "25.1234",
        "rep_longitude": "55.2345",
    }
    assert (
        await client.post("/api/v1/accommodations", headers=_h(supervisor), json=body)
    ).status_code == 403

    res = await client.post("/api/v1/accommodations", headers=_h(engineer), json=body)
    assert res.status_code == 201, res.text
    acc = res.json()
    assert acc["accommodation_code"] == code and acc["has_boundary"] is False

    dup = await client.post(
        "/api/v1/accommodations",
        headers=_h(engineer),
        json={**body, "accommodation_code": code.lower()},
    )
    assert dup.status_code == 409 and dup.json()["code"] == "DUPLICATE_CODE"

    half = await client.post(
        "/api/v1/accommodations",
        headers=_h(engineer),
        json={**body, "accommodation_code": code + "X", "rep_longitude": None},
    )
    assert half.status_code == 422
    out_of_range = await client.post(
        "/api/v1/accommodations",
        headers=_h(engineer),
        json={**body, "accommodation_code": code + "Y", "rep_latitude": "95"},
    )
    assert out_of_range.status_code == 422

    moved = await client.patch(
        f"/api/v1/accommodations/{acc['id']}",
        headers=_h(engineer),
        json={"rep_latitude": "25.2", "rep_longitude": "55.3", "version": acc["version"]},
    )
    assert moved.status_code == 200, moved.text
    assert Decimal(str(moved.json()["rep_latitude"])) == Decimal("25.2")

    off = await client.patch(
        f"/api/v1/accommodations/{acc['id']}",
        headers=_h(engineer),
        json={"is_active": False, "version": moved.json()["version"]},
    )
    assert off.status_code == 403


# --- One server for every country (owner, 7 Dec 2026) -----------------------------------------


def test_each_country_gets_its_own_day_jobs() -> None:
    from fw.worker import WorkerScheduler, job_names_by_country

    names = job_names_by_country()
    for code in country_codes():
        assert f"day_close_{code}" in names and f"pending_visits_{code}" in names
    # Nothing has run yet: every country's day close and pending visits are due, whatever the
    # server's own country.
    due = WorkerScheduler.due_jobs({}, "AE")
    for code in country_codes():
        assert f"day_close_{code}" in due and f"pending_visits_{code}" in due


def test_accommodation_boundaries_are_checked_against_every_country() -> None:
    from fw.rules.geo_bounds import boundary_issue_any_country

    def square(lng: float, lat: float) -> dict:
        d = 0.01
        ring = [[lng, lat], [lng + d, lat], [lng + d, lat + d], [lng, lat + d], [lng, lat]]
        return {"type": "Polygon", "coordinates": [ring]}

    assert boundary_issue_any_country(square(55.3, 25.2)) is None  # Dubai
    assert boundary_issue_any_country(square(46.7, 24.7)) is None  # Riyadh
    assert boundary_issue_any_country(square(25.2, 55.3)) == "SWAPPED_AXES"
    assert boundary_issue_any_country(square(-0.12, 51.5)) == "OUTSIDE_COUNTRY"  # London


def test_next_code_continues_the_main_series() -> None:
    from fw.rules.codes import next_code

    assert next_code([], default_prefix="ACC-") == "ACC-001"
    assert next_code(["ACC-001", "acc-007", "CAMP2"], default_prefix="ACC-") == "ACC-008"
    assert next_code(["C9", "C10", "X1"], default_prefix="ACC-") == "C11"
    assert next_code(["ACC-099"], default_prefix="ACC-") == "ACC-100"


async def test_accommodation_next_code_sees_inactive_codes() -> None:
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
        _, engineer = await create_user_with_token(session, "ENGINEER")
        _, supervisor = await create_user_with_token(session, "SUPERVISOR")
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        code = (await c.get("/api/v1/accommodations/next-code", headers=_h(engineer))).json()[
            "code"
        ]
        made = await c.post(
            "/api/v1/accommodations",
            headers=_h(admin),
            json={"accommodation_code": code, "name": "Suggested Camp"},
        )
        assert made.status_code == 201, made.text
        off = await c.patch(
            f"/api/v1/accommodations/{made.json()['id']}",
            headers=_h(admin),
            json={"is_active": False, "version": made.json()["version"]},
        )
        assert off.status_code == 200, off.text
        after = (await c.get("/api/v1/accommodations/next-code", headers=_h(engineer))).json()
        assert after["code"] != code  # the inactive one still counts
        denied = await c.get("/api/v1/accommodations/next-code", headers=_h(supervisor))
        assert denied.status_code == 403


@db_required
@pytest.mark.asyncio
async def test_an_accommodation_with_residents_cannot_be_deactivated(client) -> None:
    """Owner, 1 Jan 2027: move the active employees out first; deactivated ones don't count."""
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
    code = f"ACR-{uuid4().hex[:6].upper()}"
    res = await client.post(
        "/api/v1/accommodations",
        headers=_h(admin),
        json={"accommodation_code": code, "name": "Camp Resident"},
    )
    assert res.status_code == 201, res.text
    acc = res.json()

    async with async_session_factory() as session:
        living = Employee(
            tally_id=f"AR{uuid4().hex[:7].upper()}",
            name="Resident One",
            role="WORKER",
            country="AE",
            is_active=True,
            accommodation_id=acc["id"],
        )
        left = Employee(
            tally_id=f"AL{uuid4().hex[:7].upper()}",
            name="Former Resident",
            role="WORKER",
            country="AE",
            is_active=False,
            accommodation_id=acc["id"],
        )
        session.add_all([living, left])
        await session.commit()
        living_id, living_tally = living.id, living.tally_id

    listed = await client.get("/api/v1/accommodations", headers=_h(admin))
    assert next(a for a in listed.json() if a["id"] == acc["id"])["resident_count"] == 1

    refused = await client.patch(
        f"/api/v1/accommodations/{acc['id']}",
        headers=_h(admin),
        json={"is_active": False, "version": acc["version"]},
    )
    assert refused.status_code == 409, refused.text
    body = refused.json()
    assert body["code"] == "ACCOMMODATION_HAS_RESIDENTS"
    assert body["resident_count"] == 1 and body["tally_ids"] == [living_tally]
    assert living_tally in body["detail"] and "Move them" in body["detail"]

    # An edit that doesn't deactivate still works.
    renamed = await client.patch(
        f"/api/v1/accommodations/{acc['id']}",
        headers=_h(admin),
        json={"name": "Camp R", "version": acc["version"]},
    )
    assert renamed.status_code == 200, renamed.text

    async with async_session_factory() as session:
        await session.execute(
            text("UPDATE employees SET accommodation_id = NULL WHERE id = :id"), {"id": living_id}
        )
        await session.commit()
    off = await client.patch(
        f"/api/v1/accommodations/{acc['id']}",
        headers=_h(admin),
        json={"is_active": False, "version": renamed.json()["version"]},
    )
    assert off.status_code == 200, off.text
    assert off.json()["is_active"] is False
