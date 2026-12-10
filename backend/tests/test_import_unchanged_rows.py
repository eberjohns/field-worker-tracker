"""Re-importing the same data changes nothing (audit 2026-12-09 M4): numbers compare as numbers,
boundaries as shapes, and an unchanged boundary is not rewritten (so phones aren't sent it)."""

import io
from typing import Any
from uuid import uuid4

import openpyxl
import pytest
from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.modules.imports import ImportRow, ImportService, generate_import_template_bytes
from fw.modules.imports.service import _same_value
from fw.modules.org.models import Group
from fw.modules.sync.models import SyncChange
from fw.rules.groups import next_group_code
from tests.test_batch6_features import db_required, get_admin_user_and_token

pytestmark = [db_required, pytest.mark.asyncio]

SHEETS = ["Groups", "Zones", "Accommodations", "Worksites", "Job_Items"]
SQUARE = [(55.2700, 25.2000), (55.2710, 25.2000), (55.2710, 25.2010), (55.2700, 25.2010)]


def test_same_value_compares_numbers_dates_and_settings() -> None:
    from datetime import date
    from decimal import Decimal

    assert _same_value("8.000", Decimal("8.00"))
    assert _same_value("1.5", Decimal("1.50"))
    assert not _same_value("1.6", Decimal("1.50"))
    assert _same_value("2031-01-01", date(2031, 1, 1))
    assert _same_value("Yes", True) and not _same_value("No", True)
    # Settings values (JSON): numbers by value, lists and objects by content.
    assert _same_value("30", 30) and _same_value(30.0, 30)
    assert _same_value('["ANNUAL", "SICK"]', ["ANNUAL", "SICK"])
    assert _same_value({"a": 1.0}, {"a": 1})
    assert not _same_value('["ANNUAL"]', ["ANNUAL", "SICK"])
    # Text stays text: codes such as 007 and 7 differ.
    assert not _same_value("007", "7")


def _wkt(points: list[tuple[float, float]], start: int = 0) -> str:
    ring = points[start:] + points[:start]
    ring = ring + [ring[0]]
    return "POLYGON((" + ", ".join(f"{x} {y}" for x, y in ring) + "))"


def _workbook(rows: dict[str, dict[str, Any]]) -> bytes:
    """The template with one data row (row 5) per sheet, written by header name."""
    wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
    for sheet, values in rows.items():
        ws = wb[sheet]
        headers = {ws.cell(4, c).value: c for c in range(1, ws.max_column + 1)}
        for r in range(5, ws.max_row + 1):
            for c in range(1, ws.max_column + 1):
                ws.cell(r, c).value = None
        for key, value in values.items():
            ws.cell(5, headers[key], value=value)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


async def _preview(content: bytes) -> tuple[Any, dict[str, ImportRow]]:
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        prev = await ImportService.parse_and_preview(
            session, content, "same.xlsx", admin.id, selected_sheets=SHEETS
        )
        await session.commit()
        rows = (
            (await session.execute(select(ImportRow).where(ImportRow.batch_id == prev.batch_id)))
            .scalars()
            .all()
        )
        return prev.batch_id, {r.sheet: r for r in rows}


async def _commit(batch_id: Any) -> None:
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        await ImportService.commit_batch(session, batch_id, admin.id)
        await session.commit()


async def test_reimporting_the_same_values_is_unchanged() -> None:
    async with async_session_factory() as session:
        g_code = next_group_code((await session.execute(select(Group.code))).scalars()) or "998"
    tag = uuid4().hex[:5].upper()
    job = f"9{uuid4().int % 10}C{uuid4().int % 100000:05d}"

    def rows(budget: Any, occurrences: Any, hours: Any, polygon: str) -> dict[str, dict[str, Any]]:
        return {
            "Groups": {"group_code": g_code, "group_name": f"M4 group {tag}"},
            "Zones": {"zone_code": f"Z{tag}", "zone_name": f"M4 zone {tag}"},
            "Accommodations": {
                "accommodation_code": f"ACC{tag}",
                "name": f"M4 camp {tag}",
                "country": "AE",
                "boundary_polygon": polygon,
            },
            "Worksites": {
                "job_number": job,
                "job_name": f"M4 site {tag}",
                "group_code": g_code,
                "zone_code": f"Z{tag}",
                "country": "AE",
                "is_outdoor": "Yes",
                "contract_start_date": "2031-01-01",
                "labour_budget_amount": budget,
                "boundary_polygon": polygon,
            },
            "Job_Items": {
                "job_number": job,
                "sub_item_code": "A",
                "staff_grade_description": "Gardener Helper",
                "planned_grade_code": "G1C",
                "deployment_type": "PERMANENT",
                "frequency_unit": "WEEK",
                "occurrences_per_period": occurrences,
                "period_interval": 1,
                "required_staff_count": 1,
                "hours_per_occurrence_per_staff": hours,
                "start_date": "2031-01-01",
            },
        }

    first_id, first = await _preview(_workbook(rows("1500.5", "6", "8", _wkt(SQUARE))))
    problems = {s: (r.status, r.messages) for s, r in first.items() if r.status == "ERROR"}
    assert problems == {}
    assert {s: first[s].action for s in SHEETS} == dict.fromkeys(SHEETS, "NEW")
    await _commit(first_id)

    async with async_session_factory() as session:
        sent_before = len((await session.execute(select(SyncChange.id))).scalars().all())

    # The same values written differently, and the same square from another corner.
    _, again = await _preview(_workbook(rows("1500.50", "6.0", "8.000", _wkt(SQUARE, start=2))))
    assert {s: again[s].action for s in SHEETS} == dict.fromkeys(SHEETS, "UNCHANGED")

    # A moved boundary and a new budget are real changes.
    moved = [(x + 0.001, y) for x, y in SQUARE]
    _, changed = await _preview(_workbook(rows("1600", "6", "8", _wkt(moved))))
    assert changed["Worksites"].action == "UPDATED"
    assert set(changed["Worksites"].diff) == {"labour_budget_amount", "boundary_polygon"}
    assert changed["Accommodations"].action == "UPDATED"
    assert set(changed["Accommodations"].diff) == {"boundary_polygon"}
    assert changed["Job_Items"].action == "UNCHANGED"

    # Committing the unchanged preview writes nothing for the phones.
    _, again2 = await _preview(_workbook(rows("1500.50", "6.0", "8.000", _wkt(SQUARE, start=1))))
    await _commit(again2["Groups"].batch_id)
    async with async_session_factory() as session:
        sent_after = len((await session.execute(select(SyncChange.id))).scalars().all())
    assert sent_after == sent_before
