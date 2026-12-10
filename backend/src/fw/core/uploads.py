"""Upload limits for workbooks (audit 2026-12-01 M5, doc 14 "Uploads").

Every upload endpoint reads its body with :func:`read_upload` (refused past ``UPLOAD_MAX_MB``,
by ``Content-Length`` first and while streaming) and checks the file with
:func:`check_workbook` before openpyxl opens it:

- an ``.xlsx`` / ``.xlsm`` is a zip: anything else is refused (CSV only where the endpoint takes
  it);
- macros (``xl/vbaProject.bin``) and links to other workbooks (``xl/externalLinks/``) are refused;
- what the zip unpacks to is capped (a small file can unpack to gigabytes), as are the number of
  sheets and the rows a sheet declares.
"""

import io
import re
import zipfile
from typing import Final

from fastapi import Request

from fw.core.config import get_settings
from fw.core.errors import AppError

MAX_SHEETS: Final[int] = 50
MAX_ROWS_PER_SHEET: Final[int] = 100_000
# What a workbook may unpack to, as a multiple of the upload limit (10 MB -> 100 MB).
UNPACKED_FACTOR: Final[int] = 10
# Room for the multipart envelope (boundaries, part headers) around the file itself.
MULTIPART_OVERHEAD: Final[int] = 64 * 1024

_ZIP_MAGIC = b"PK\x03\x04"
_DIMENSION = re.compile(rb'<dimension ref="[A-Z]{1,3}\d+(?::[A-Z]{1,3}(\d+))?"')


def max_upload_bytes() -> int:
    return max(1, get_settings().UPLOAD_MAX_MB) * 1024 * 1024


def _too_large(limit: int) -> AppError:
    return AppError(
        code="FILE_TOO_LARGE",
        message=f"The file is larger than {limit // (1024 * 1024)} MB.",
        status_code=413,
    )


async def read_upload(request: Request) -> bytes:
    """The request body, refused with 413 FILE_TOO_LARGE once it passes the upload limit (plus
    room for a multipart envelope). Never reads more than that into memory."""
    limit = max_upload_bytes()
    cap = limit + MULTIPART_OVERHEAD
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap:
        raise _too_large(limit)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > cap:
            raise _too_large(limit)
    return bytes(body)


def check_workbook(file_bytes: bytes, *, allow_csv: bool = False) -> None:
    """Refuse a file that isn't a plain workbook within the limits (see the module docstring).
    ``allow_csv`` lets a text file through (the salary-revision preview takes CSV)."""
    limit = max_upload_bytes()
    if len(file_bytes) > limit:
        raise _too_large(limit)
    if not file_bytes.startswith(_ZIP_MAGIC):
        if allow_csv and b"\x00" not in file_bytes[:4096]:
            return
        raise AppError(
            code="FILE_NOT_A_WORKBOOK",
            message="The file is not an Excel workbook (.xlsx)"
            + (" or a CSV file." if allow_csv else "."),
            status_code=422,
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(file_bytes))
        entries = archive.infolist()
    except zipfile.BadZipFile as exc:
        raise AppError(
            code="FILE_NOT_A_WORKBOOK",
            message="The file is damaged or not an Excel workbook (.xlsx).",
            status_code=422,
        ) from exc
    names = [e.filename for e in entries]
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise AppError(
            code="FILE_HAS_MACROS",
            message="Workbooks with macros are not accepted: save it as .xlsx without macros.",
            status_code=422,
        )
    if any(n.startswith("xl/externalLinks/") for n in names):
        raise AppError(
            code="FILE_HAS_EXTERNAL_LINKS",
            message=(
                "The workbook links to other workbooks: break the links (Data > Edit Links) "
                "and save it again."
            ),
            status_code=422,
        )
    if sum(e.file_size for e in entries) > limit * UNPACKED_FACTOR:
        raise AppError(
            code="FILE_TOO_LARGE",
            message=f"The workbook unpacks to more than {limit * UNPACKED_FACTOR // 1048576} MB.",
            status_code=413,
        )
    sheets = [n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml")]
    if len(sheets) > MAX_SHEETS:
        raise AppError(
            code="FILE_TOO_MANY_SHEETS",
            message=f"The workbook has {len(sheets)} sheets; at most {MAX_SHEETS} are accepted.",
            status_code=422,
        )
    for name in sheets:
        with archive.open(name) as sheet:
            match = _DIMENSION.search(sheet.read(4096))
        if match and match.group(1) and int(match.group(1)) > MAX_ROWS_PER_SHEET:
            raise AppError(
                code="FILE_TOO_MANY_ROWS",
                message=(
                    f"A sheet has {int(match.group(1)):,} rows; at most "
                    f"{MAX_ROWS_PER_SHEET:,} per sheet are accepted."
                ),
                status_code=422,
            )
