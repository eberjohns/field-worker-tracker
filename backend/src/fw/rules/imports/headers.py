"""Find each template column by its header name (row 4), not by its position.

A file whose columns were moved, or that has extra columns of its own, still imports. Header
names match ignoring case, surrounding spaces, spaces versus underscores and a trailing ``*``
(``Tally ID *`` matches ``tally_id``). Column A stays the comment/EXAMPLE marker column.

- A missing **required** column is an error on every data row (``HEADER_MISSING``).
- A missing **optional** column reads as blank, and a blank cell keeps the existing value,
  so an older template without a newer optional column still imports.
- A column that appears twice is an error on every data row (``HEADER_DUPLICATE``).
- A header that is not a column of the sheet is ignored, with a warning (``UNKNOWN_COLUMN``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

HEADER_MISSING = "HEADER_MISSING"
HEADER_DUPLICATE = "HEADER_DUPLICATE"
UNKNOWN_COLUMN = "UNKNOWN_COLUMN"


def header_key(value: Any) -> str:
    """Comparable form of a header cell: lower case, spaces and dashes as ``_``, no ``*``."""
    text = str(value or "").strip().rstrip("*").strip().lower()
    return re.sub(r"[\s\-]+", "_", text)


@dataclass
class HeaderMap:
    """Column index (1-based, as in openpyxl) of each template column found in the file."""

    index: dict[str, int] = field(default_factory=dict)
    missing_required: list[str] = field(default_factory=list)
    missing_optional: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    @property
    def blocking(self) -> bool:
        return bool(self.missing_required or self.duplicates)


def map_headers(
    headers: Iterable[tuple[int, Any]],
    columns: Sequence[tuple[str, bool]],
) -> HeaderMap:
    """Match header cells ``(column index, value)`` to template ``(name, required)`` columns."""
    wanted = {header_key(name): name for name, _ in columns}
    result = HeaderMap()
    for idx, raw in headers:
        key = header_key(raw)
        if not key:
            continue
        name = wanted.get(key)
        if name is None:
            result.unknown.append(str(raw).strip())
        elif name in result.index:
            if name not in result.duplicates:
                result.duplicates.append(name)
        else:
            result.index[name] = idx
    for name, required in columns:
        if name not in result.index:
            (result.missing_required if required else result.missing_optional).append(name)
    return result


def header_messages(hm: HeaderMap) -> list[dict[str, Any]]:
    """Row messages for the header problems (``status`` ERROR blocks the commit)."""
    out: list[dict[str, Any]] = []
    for name in hm.missing_required:
        out.append(
            {
                "field": name,
                "code": HEADER_MISSING,
                "status": "ERROR",
                "message": f"Required column '{name}' is missing from the header row (row 4).",
            }
        )
    for name in hm.duplicates:
        out.append(
            {
                "field": name,
                "code": HEADER_DUPLICATE,
                "status": "ERROR",
                "message": f"Column '{name}' appears more than once in the header row (row 4).",
            }
        )
    for raw in hm.unknown:
        out.append(
            {
                "field": None,
                "code": UNKNOWN_COLUMN,
                "status": "WARNING",
                "message": f"Column '{raw}' is not part of this sheet and was ignored.",
            }
        )
    return out
