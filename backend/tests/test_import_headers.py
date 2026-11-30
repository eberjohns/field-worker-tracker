"""Imports find each column by its header name (row 4), not by its position."""

import io
from uuid import uuid4

import openpyxl
import pytest
from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.modules.imports import ImportRow, ImportService, generate_import_template_bytes
from fw.rules.imports import (
    HEADER_DUPLICATE,
    HEADER_MISSING,
    UNKNOWN_COLUMN,
    header_key,
    map_headers,
)
from tests.test_batch6_features import db_required, get_admin_user_and_token

# --- Pure rule --------------------------------------------------------------------------------

COLUMNS = [("tally_id", True), ("name", True), ("notes", False)]


def test_header_key_ignores_case_spaces_and_required_star() -> None:
    assert header_key(" Tally ID * ") == "tally_id"
    assert header_key("tally-id") == "tally_id"
    assert header_key(None) == ""


def test_columns_found_in_any_order_with_extra_columns() -> None:
    hm = map_headers([(2, "Name"), (3, "My own column"), (4, "TALLY_ID"), (5, None)], COLUMNS)
    assert hm.index == {"name": 2, "tally_id": 4}
    assert hm.missing_optional == ["notes"] and hm.missing_required == []
    assert hm.unknown == ["My own column"]
    assert not hm.blocking


def test_missing_required_and_duplicates_block() -> None:
    hm = map_headers([(2, "name"), (3, "notes"), (4, "Notes")], COLUMNS)
    assert hm.missing_required == ["tally_id"]
    assert hm.duplicates == ["notes"]
    assert hm.index["notes"] == 3  # the first one is kept
    assert hm.blocking


# --- Through the importer ---------------------------------------------------------------------


def _groups_workbook(headers: list[str | None], rows: list[list[str | None]]) -> bytes:
    """The template's Groups sheet with its own header row 4 and data rows from row 5."""
    wb = openpyxl.load_workbook(io.BytesIO(generate_import_template_bytes()))
    ws = wb["Groups"]
    for r in range(4, max(ws.max_row, 4 + len(rows)) + 1):
        for c in range(1, max(ws.max_column, len(headers) + 1) + 1):
            ws.cell(r, c).value = None
    ws.cell(4, 1, value="#")
    for c, h in enumerate(headers, start=2):
        ws.cell(4, c, value=h)
    for i, values in enumerate(rows):
        for c, v in enumerate(values, start=2):
            ws.cell(5 + i, c, value=v)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


async def _preview(content: bytes) -> list[ImportRow]:
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        prev = await ImportService.parse_and_preview(
            session, content, "headers.xlsx", admin.id, selected_sheets=["Groups"]
        )
        await session.commit()
        return list(
            (await session.execute(select(ImportRow).where(ImportRow.batch_id == prev.batch_id)))
            .scalars()
            .all()
        )


def _free_codes(n: int) -> list[str]:
    # Random 3-digit codes from the high range; a clash with an existing group just updates it.
    base = 900 + int(uuid4().hex[:2], 16) % 90
    return [str(base + i) for i in range(n)]


@db_required
@pytest.mark.asyncio
async def test_reordered_and_extra_columns_import() -> None:
    code_a, code_b = _free_codes(2)
    name_a, name_b = f"Header A {uuid4().hex[:6]}", f"Header B {uuid4().hex[:6]}"
    content = _groups_workbook(
        ["Group Name *", "Our notes", "group_code"],
        [[name_a, "ignore me", code_a], [name_b, None, code_b]],
    )
    rows = sorted(await _preview(content), key=lambda r: r.row_number)
    assert [r.normalized.get("group_code") for r in rows] == [code_a, code_b]
    assert [r.normalized.get("group_name") for r in rows] == [name_a, name_b]
    assert all(r.status != "ERROR" for r in rows), [r.messages for r in rows]
    # The unknown column is reported once, as a warning.
    assert UNKNOWN_COLUMN in rows[0].codes and rows[0].status == "WARNING"
    assert UNKNOWN_COLUMN not in rows[1].codes


@db_required
@pytest.mark.asyncio
async def test_missing_required_or_duplicate_column_is_an_error() -> None:
    (code,) = _free_codes(1)
    rows = await _preview(_groups_workbook(["group_code"], [[code]]))
    assert rows and all(r.status == "ERROR" and HEADER_MISSING in r.codes for r in rows)
    assert any("group_name" in m["message"] for m in rows[0].messages)

    rows = await _preview(
        _groups_workbook(["group_code", "group_name", "Group Name"], [[code, "X", "Y"]])
    )
    assert rows and all(r.status == "ERROR" and HEADER_DUPLICATE in r.codes for r in rows)
