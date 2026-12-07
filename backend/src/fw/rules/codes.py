"""Suggest the next free code in a numbered series (owner, 7 Dec 2026: accommodation codes).

Pure: no database or framework imports.
"""

import re
from collections.abc import Iterable

_NUMBERED = re.compile(r"^(.*?)(\d+)$")


def next_code(existing: Iterable[str], *, default_prefix: str, width: int = 3) -> str:
    """The next code after the largest number in the most used prefix.

    ``["ACC-001", "ACC-007", "CAMP2"]`` -> ``"ACC-008"``. Codes are compared ignoring case; the
    result never equals an existing code. With no numbered codes: ``default_prefix`` + ``001``.
    """
    taken = {c.strip().upper() for c in existing if c and c.strip()}
    series: dict[str, list[tuple[int, int]]] = {}
    for code in taken:
        m = _NUMBERED.match(code)
        if m:
            series.setdefault(m.group(1), []).append((int(m.group(2)), len(m.group(2))))
    if series:
        prefix = max(series, key=lambda p: (len(series[p]), max(n for n, _ in series[p]), p))
        number = max(n for n, _ in series[prefix]) + 1
        digits = max(w for _, w in series[prefix])
    else:
        prefix, number, digits = default_prefix.upper(), 1, width
    candidate = f"{prefix}{number:0{digits}d}"
    while candidate.upper() in taken:
        number += 1
        candidate = f"{prefix}{number:0{digits}d}"
    return candidate
