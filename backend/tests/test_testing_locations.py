"""A testing option for locations outside the UAE and Saudi Arabia (client feedback 22 Dec 2026;
owner 3 Jan 2027: an Admin company setting, off by default).

``allow_outside_locations_for_testing`` on: a boundary outside the country gets no
``OUTSIDE_COUNTRY`` warning (the web's My Location works anywhere too). Swapped longitude and
latitude are still refused.
"""

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app  # noqa: F401  (loads every model)
from fw.modules.jobs.models import Worksite
from fw.modules.jobs.schemas import BoundaryImportItem
from fw.modules.jobs.service import JobsService
from fw.modules.org.models import Group, Zone
from fw.modules.settings import TESTING_LOCATIONS_KEY, outside_locations_allowed
from fw.modules.settings.defaults import DEFAULT_COMPANY_SETTINGS
from fw.modules.settings.models import CompanySettingValue

# A small square in Kochi, India: outside every country's map area, and not inside one swapped.
KOCHI = "POLYGON((76.27 9.93, 76.271 9.93, 76.271 9.931, 76.27 9.931, 76.27 9.93))"


def test_the_setting_is_seeded_off() -> None:
    assert (TESTING_LOCATIONS_KEY, None, False, None) in DEFAULT_COMPANY_SETTINGS


async def _set(session: AsyncSession, value: bool) -> None:
    res = await session.execute(
        update(CompanySettingValue)
        .where(
            CompanySettingValue.setting_key == TESTING_LOCATIONS_KEY,
            CompanySettingValue.country.is_(None),
        )
        .values(value=value)
    )
    if res.rowcount == 0:  # type: ignore[attr-defined]
        session.add(
            CompanySettingValue(
                setting_key=TESTING_LOCATIONS_KEY,
                country=None,
                value=value,
                effective_from=date(2026, 1, 1),
            )
        )
    await session.commit()


@pytest.mark.asyncio
async def test_a_boundary_outside_the_country_warns_unless_testing(
    db_session: AsyncSession,
) -> None:
    grp = Group(code=f"GT{uuid4().hex[:5].upper()}", name="Testing Group")
    zone = Zone(code=f"ZT{uuid4().hex[:5].upper()}", name="Testing Zone")
    db_session.add_all([grp, zone])
    await db_session.flush()
    site = Worksite(
        job_number=f"TL{uuid4().hex[:6].upper()}",
        job_name="Testing site",
        group_id=grp.id,
        zone_id=zone.id,
        country="AE",
        is_outdoor=True,
        is_active=True,
    )
    db_session.add(site)
    await db_session.commit()
    item = [BoundaryImportItem(entity_type="WORKSITE", code=site.job_number, polygon=KOCHI)]
    try:
        await _set(db_session, False)
        assert await outside_locations_allowed(db_session) is False
        res = await JobsService.import_boundaries(db_session, item)
        assert res.updated_count == 1
        assert [w.entity_type for w in res.warnings] == ["WORKSITE"]

        await _set(db_session, True)
        assert await outside_locations_allowed(db_session) is True
        res = await JobsService.import_boundaries(db_session, item)
        assert res.updated_count == 1 and res.warnings == []
    finally:
        await _set(db_session, False)
