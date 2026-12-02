"""A very small PDF writer: A4 pages, text in the standard fonts, lines and dashed lines.

Enough for printable hand-outs (the first-password slips) without a PDF library. Coordinates are
in points from the **top-left** corner. Text uses the PDF standard fonts with WinAnsi
(Windows-1252) encoding, so nothing is embedded; characters outside it print as ``?``.
"""

from __future__ import annotations

from typing import Final

A4_WIDTH: Final[float] = 595.28
A4_HEIGHT: Final[float] = 841.89

FONTS: Final[dict[str, str]] = {
    "regular": "Helvetica",
    "bold": "Helvetica-Bold",
    "mono": "Courier-Bold",
}
_FONT_IDS: Final[dict[str, str]] = {"regular": "F1", "bold": "F2", "mono": "F3"}


def _pdf_string(text: str) -> bytes:
    raw = text.encode("cp1252", errors="replace")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


def _num(v: float) -> bytes:
    return f"{v:.2f}".rstrip("0").rstrip(".").encode()


class SimplePdf:
    def __init__(self) -> None:
        self._pages: list[list[bytes]] = []

    @property
    def page_count(self) -> int:
        return len(self._pages)

    def new_page(self) -> None:
        self._pages.append([])

    def _ops(self) -> list[bytes]:
        if not self._pages:
            self.new_page()
        return self._pages[-1]

    def text(
        self, x: float, y: float, text: str, *, size: float = 11, font: str = "regular"
    ) -> None:
        """Text with its baseline at ``y`` points from the top."""
        self._ops().append(
            b"BT /"
            + _FONT_IDS[font].encode()
            + b" "
            + _num(size)
            + b" Tf "
            + _num(x)
            + b" "
            + _num(A4_HEIGHT - y)
            + b" Td "
            + _pdf_string(text)
            + b" Tj ET"
        )

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        width: float = 0.6,
        dash: tuple[float, float] | None = None,
        gray: float = 0.0,
    ) -> None:
        pattern = b"[" + _num(dash[0]) + b" " + _num(dash[1]) + b"] 0 d" if dash else b"[] 0 d"
        self._ops().append(
            b"q "
            + _num(gray)
            + b" G "
            + _num(width)
            + b" w "
            + pattern
            + b" "
            + _num(x1)
            + b" "
            + _num(A4_HEIGHT - y1)
            + b" m "
            + _num(x2)
            + b" "
            + _num(A4_HEIGHT - y2)
            + b" l S Q"
        )

    def output(self) -> bytes:
        if not self._pages:
            self.new_page()
        objects: list[bytes] = []
        font_base = 3  # objects 3.. are the fonts
        page_base = font_base + len(FONTS)
        page_ids = [page_base + 2 * i for i in range(len(self._pages))]
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        kids = b" ".join(str(pid).encode() + b" 0 R" for pid in page_ids)
        objects.append(
            b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_ids)).encode() + b" >>"
        )
        for name in FONTS.values():
            objects.append(
                b"<< /Type /Font /Subtype /Type1 /BaseFont /"
                + name.encode()
                + b" /Encoding /WinAnsiEncoding >>"
            )
        font_refs = b" ".join(
            b"/" + fid.encode() + b" " + str(font_base + i).encode() + b" 0 R"
            for i, fid in enumerate(_FONT_IDS.values())
        )
        for i, ops in enumerate(self._pages):
            content_id = page_ids[i] + 1
            objects.append(
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 "
                + _num(A4_WIDTH)
                + b" "
                + _num(A4_HEIGHT)
                + b"] /Resources << /Font << "
                + font_refs
                + b" >> >> /Contents "
                + str(content_id).encode()
                + b" 0 R >>"
            )
            stream = b"\n".join(ops)
            objects.append(
                b"<< /Length "
                + str(len(stream)).encode()
                + b" >>\nstream\n"
                + stream
                + b"\nendstream"
            )

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: list[int] = []
        for n, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += str(n).encode() + b" 0 obj\n" + body + b"\nendobj\n"
        xref_at = len(out)
        out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n0000000000 65535 f \n"
        for off in offsets:
            out += f"{off:010d} 00000 n \n".encode()
        out += (
            b"trailer\n<< /Size "
            + str(len(objects) + 1).encode()
            + b" /Root 1 0 R >>\nstartxref\n"
            + str(xref_at).encode()
            + b"\n%%EOF\n"
        )
        return bytes(out)
