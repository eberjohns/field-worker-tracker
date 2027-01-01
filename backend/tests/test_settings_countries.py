"""Settings › Countries (owner brief, release 2; DEC-96).

"Admin can add/edit/deactivate a country (name, code, currency code and symbol, time zone,
weekly off). A new country copies all settings from a chosen existing one."
"""

from collections.abc import AsyncGenerator
from datetime import date
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import get_country_timezone, site_countries
from fw.main import app
from fw.modules.org.models import Employee
from fw.modules.settings import load_countries
from fw.modules.settings.models import CompanySettingValue, Country, TimeRule
from fw.modules.settings.service import SettingsService
from fw.rules.countries import country_codes, currency_symbol_for, validate_country_code
from fw.rules.geo_bounds import boundary_country_issue
from tests.test_batch6_features import create_user_with_token, get_admin_user_and_token
from tests.test_payroll_api import _create_test_employee

pytestmark = pytest.mark.asyncio

NEW = "QZ"  # not an assigned ISO code: never a real country in the test database
QZ = {
    "code": "qz",
    "name": "Test Land",
    "short_name": "Testland",
    "currency_code": "tst",
    "currency_symbol": "T$",
    "time_zone": "Asia/Qatar",
    "weekly_off_day": "friday",
    "map_bounds": [50.7, 24.4, 51.7, 26.2],
    "copy_settings_from": "AE",
}


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _drop_new(session: AsyncSession) -> None:
    await session.execute(delete(Employee).where(Employee.country == NEW))
    await session.execute(delete(TimeRule).where(TimeRule.country == NEW))
    await session.execute(delete(CompanySettingValue).where(CompanySettingValue.country == NEW))
    await session.execute(delete(Country).where(Country.code == NEW))
    await session.commit()
    await load_countries(session)


@pytest_asyncio.fixture
async def clean(db_session: AsyncSession) -> AsyncGenerator[AsyncSession, None]:
    await _drop_new(db_session)
    yield db_session
    await db_session.rollback()
    await _drop_new(db_session)


async def test_everyone_signed_in_reads_the_list(clean: AsyncSession) -> None:
    _, sup = await create_user_with_token(clean, "SUPERVISOR")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        rows = (await c.get("/api/v1/countries", headers=_h(sup))).json()
    by_code = {r["code"]: r for r in rows}
    assert by_code["AE"]["currency_symbol"] == "AED" and by_code["AE"]["is_active"]
    assert by_code["SA"]["time_zone"] == "Asia/Riyadh"


async def test_a_new_country_copies_the_settings_and_is_used_at_once(clean: AsyncSession) -> None:
    _, admin = await get_admin_user_and_token(clean)
    _, sup = await create_user_with_token(clean, "SUPERVISOR")
    ae_settings = (
        await clean.execute(select(func.count()).where(CompanySettingValue.country == "AE"))
    ).scalar_one()
    ae_rules = (
        await clean.execute(
            select(func.count()).where(
                TimeRule.country == "AE",
                TimeRule.is_active.is_(True),
                TimeRule.scope_type.in_(("COMPANY", "DRIVERS")),
            )
        )
    ).scalar_one()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.post("/api/v1/countries", headers=_h(sup), json=QZ)).status_code == 403
        res = await c.post("/api/v1/countries", headers=_h(admin), json=QZ)
        assert res.status_code == 201, res.text
        body = res.json()
        assert (body["code"], body["currency_code"], body["weekly_off_day"]) == (
            NEW,
            "TST",
            "FRIDAY",
        )
        again = await c.post("/api/v1/countries", headers=_h(admin), json=QZ)
        assert again.status_code == 409 and again.json()["code"] == "COUNTRY_EXISTS"

    # This process uses it at once: validation, time zone, daily jobs, symbol, map area.
    assert validate_country_code("qz") == NEW and NEW in country_codes()
    assert NEW in site_countries() and str(get_country_timezone(NEW)) == "Asia/Qatar"
    assert currency_symbol_for(NEW) == "T$"
    square = {
        "type": "Polygon",
        "coordinates": [[[50.8, 25], [50.9, 25], [50.9, 25.1], [50.8, 25]]],
    }
    assert boundary_country_issue(square, NEW) is None
    assert boundary_country_issue(square, "AE") == "OUTSIDE_COUNTRY"

    # Every AE setting was copied; its own currency and weekly off replace AE's.
    copied = (
        await clean.execute(select(func.count()).where(CompanySettingValue.country == NEW))
    ).scalar_one()
    assert copied >= ae_settings > 0
    today = date(2027, 1, 3)
    assert await SettingsService.get_setting(clean, "currency", NEW, today) == "TST"
    assert (
        await SettingsService.get_setting(clean, "default_weekly_off_day", NEW, today) == "FRIDAY"
    )
    assert await SettingsService.get_setting(
        clean, "hr_overhead_rate", NEW, today
    ) == await SettingsService.get_setting(clean, "hr_overhead_rate", "AE", today)
    rules = (await clean.execute(select(func.count()).where(TimeRule.country == NEW))).scalar_one()
    assert rules == ae_rules


async def test_edit_locks_the_currency_and_time_zone_once_in_use(clean: AsyncSession) -> None:
    _, admin = await get_admin_user_and_token(clean)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.post("/api/v1/countries", headers=_h(admin), json=QZ)).status_code == 201
        url = f"/api/v1/countries/{NEW}"
        # Unused: anything may change.
        res = await c.patch(url, headers=_h(admin), json={"time_zone": "Asia/Bahrain"})
        assert res.status_code == 200 and res.json()["time_zone"] == "Asia/Bahrain"
        bad = await c.patch(url, headers=_h(admin), json={"time_zone": "Mars/Base"})
        assert bad.status_code == 422 and bad.json()["code"] == "INVALID_COUNTRY"
        bad = await c.patch(url, headers=_h(admin), json={"map_bounds": [51, 25, 50, 26]})
        assert bad.status_code == 422

        emp = await _create_test_employee(
            clean, f"CZ{uuid4().hex[:6]}", "Country Test", country=NEW
        )
        await clean.commit()
        locked = await c.patch(url, headers=_h(admin), json={"currency_code": "XTS"})
        assert locked.status_code == 409 and locked.json()["code"] == "COUNTRY_IN_USE"
        # The symbol, name and weekly off still change.
        res = await c.patch(
            url,
            headers=_h(admin),
            json={"currency_symbol": "TT", "name": "Test Land 2", "weekly_off_day": "SATURDAY"},
        )
        assert res.status_code == 200 and res.json()["currency_symbol"] == "TT"
        assert currency_symbol_for(NEW) == "TT"

        # Deactivation waits for the active employees.
        off = await c.patch(url, headers=_h(admin), json={"is_active": False})
        assert off.status_code == 409 and off.json()["employees"] == 1
        await clean.execute(update(Employee).where(Employee.id == emp.id).values(is_active=False))
        await clean.commit()
        off = await c.patch(url, headers=_h(admin), json={"is_active": False})
        assert off.status_code == 200 and off.json()["is_active"] is False
        assert NEW not in country_codes()
        with pytest.raises(ValueError):
            validate_country_code(NEW)
        # Its old records keep their time zone.
        assert str(get_country_timezone(NEW)) == "Asia/Bahrain"

        on = await c.patch(url, headers=_h(admin), json={"is_active": True})
        assert on.status_code == 200 and NEW in country_codes()

        # The default country never goes.
        ae = await c.patch("/api/v1/countries/AE", headers=_h(admin), json={"is_active": False})
        assert ae.status_code == 409


async def test_a_new_country_needs_a_valid_source_and_fields(clean: AsyncSession) -> None:
    _, admin = await get_admin_user_and_token(clean)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(
            "/api/v1/countries", headers=_h(admin), json={**QZ, "copy_settings_from": "ZZ"}
        )
        assert r.status_code == 404
        r = await c.post("/api/v1/countries", headers=_h(admin), json={**QZ, "code": "Q1"})
        assert r.status_code == 422
        r = await c.post(
            "/api/v1/countries", headers=_h(admin), json={**QZ, "weekly_off_day": "FUNDAY"}
        )
        assert r.status_code == 422
    assert NEW not in country_codes()
