"""Grade codes filtered by designation (client feedback, 22 Dec 2026).

"Automatically filter the available grade codes based on the selected Trade/Designation, displaying
only the assigned grade and its adjacent grades. For example, if Team Leader is mapped to G3, the
dropdown should display only G2, G3 and G4."
"""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.lookups.models import LookupValue
from fw.rules.grades import adjacent_levels, grade_level, grades_for_level
from fw.rules.lookups import GRADE_CODE, STAFF_GRADE_DESCRIPTION, value_key
from tests.test_batch6_features import create_user_with_token, db_required, get_admin_user_and_token

CODES = [
    "G1A",
    "G1B",
    "G2A",
    "G2B",
    "G3A",
    "G3B",
    "G3C",
    "G4A",
    "G5A",
    "G7A",
    "G11A",
    "G14A",
    "G16A",
]


def test_the_level_of_a_grade_code() -> None:
    assert grade_level("G3C") == "G3"
    assert grade_level("G16A") == "G16"
    assert grade_level("G25") == "G25"
    assert grade_level("nonsense") is None


def test_the_clients_example_team_leader_at_g3_offers_g2_g3_and_g4() -> None:
    assert adjacent_levels("G3", {"G1", "G2", "G3", "G4", "G5"}) == ["G2", "G3", "G4"]
    assert grades_for_level("G3", CODES) == ["G2A", "G2B", "G3A", "G3B", "G3C", "G4A"]


def test_adjacent_means_the_next_existing_level() -> None:
    # No G12/G13 or G15: G14's neighbours are G11 and G16.
    assert grades_for_level("G14", CODES) == ["G11A", "G14A", "G16A"]
    # The ends: only one neighbour.
    assert grades_for_level("G1", CODES) == ["G1A", "G1B", "G2A", "G2B"]
    assert grades_for_level("G16", CODES) == ["G14A", "G16A"]


def test_no_level_offers_every_grade() -> None:
    assert grades_for_level(None, CODES) == CODES


@db_required
@pytest.mark.asyncio
async def test_admin_maps_a_designation_and_its_dropdown_is_filtered() -> None:
    designation = f"Lead Test {uuid4().hex[:6]}"
    async with async_session_factory() as session:
        _, admin = await get_admin_user_and_token(session)
        _, engineer = await create_user_with_token(session, "ENGINEER")
        grades = (
            (
                await session.execute(
                    select(LookupValue.value).where(
                        LookupValue.list_key == GRADE_CODE, LookupValue.is_active.is_(True)
                    )
                )
            )
            .scalars()
            .all()
        )
        found = {lv for lv in (grade_level(g) for g in grades) if lv is not None}
        levels: list[str] = sorted(found, key=lambda x: int(x[1:]))
        row = LookupValue(
            list_key=STAFF_GRADE_DESCRIPTION,
            value=designation,
            value_key=value_key(designation),
            source="SCREEN",
        )
        session.add(row)
        await session.commit()
        row_id, version = row.id, row.version
    assert levels, "the test database has active grade codes"
    level = levels[len(levels) // 2]
    h = {"Authorization": f"Bearer {admin}"}
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        before = (
            await c.get(
                "/api/v1/lookups/grade_code/for-designation",
                params={"designation": designation},
                headers=h,
            )
        ).json()
        assert before["filtered"] is False and before["grade_level"] is None
        assert set(before["grade_codes"]) == set(grades)

        url = f"/api/v1/lookups/staff_grade_description/{row_id}/grade-level"
        denied = await c.put(
            url,
            headers={"Authorization": f"Bearer {engineer}"},
            json={"grade_level": level, "version": version},
        )
        assert denied.status_code == 403
        bad = await c.put(url, headers=h, json={"grade_level": "G99", "version": version})
        assert bad.status_code == 422 and bad.json()["code"] == "UNKNOWN_GRADE_LEVEL"

        ok = await c.put(url, headers=h, json={"grade_level": level.lower(), "version": version})
        assert ok.status_code == 200, ok.text
        assert ok.json()["grade_level"] == level

        after = (
            await c.get(
                "/api/v1/lookups/grade_code/for-designation",
                params={"designation": designation.upper()},
                headers=h,
            )
        ).json()
        assert after["filtered"] is True and after["grade_level"] == level
        assert set(after["grade_codes"]) == set(grades_for_level(level, list(grades)))
        assert set(after["grade_codes"]) < set(grades)

        listed = (await c.get("/api/v1/lookups/staff_grade_description", headers=h)).json()
        assert next(v for v in listed if v["value"] == designation)["grade_level"] == level

        cleared = await c.put(
            url, headers=h, json={"grade_level": None, "version": ok.json()["version"]}
        )
        assert cleared.status_code == 200 and cleared.json()["grade_level"] is None


def test_the_confirmed_levels_cover_seed_designations_and_match_the_migration() -> None:
    """Owner confirmation, 2 Jan 2027: the seed designations' levels, kept in two places."""
    import importlib.util
    from pathlib import Path

    from fw.rules.lookups import SEED_GRADE_LEVELS, SEED_STAFF_TYPES

    assert set(SEED_GRADE_LEVELS) <= set(SEED_STAFF_TYPES)
    assert SEED_GRADE_LEVELS["Team Leader"] == "G3"
    path = (
        Path(__file__).resolve().parents[1] / "migrations/versions/0042_designation_grade_level.py"
    )
    spec = importlib.util.spec_from_file_location("m0042", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module._LEVELS == SEED_GRADE_LEVELS
