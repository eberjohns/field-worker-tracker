"""Country bounding boxes and the swapped-axis check for boundary polygons.

The same boxes as the web editor (``web/src/features/map/geo.ts``, ``COUNTRY_BOUNDS``). GeoJSON
and WKT are [longitude, latitude]. A UAE polygon typed latitude first (``25.2 55.3``) is still
inside the global ranges (latitude ±90, longitude ±180) but lands near Finland, so the global
check alone can't catch it.
"""

from collections.abc import Iterable, Sequence
from typing import Literal

# (min_lng, min_lat, max_lng, max_lat)
COUNTRY_BOUNDS: dict[str, tuple[float, float, float, float]] = {
    "AE": (51.0, 22.4, 56.6, 26.4),
    "SA": (34.4, 16.2, 55.8, 32.3),
}

BoundaryIssue = Literal["SWAPPED_AXES", "OUTSIDE_COUNTRY"]


def _inside(lng: float, lat: float, box: tuple[float, float, float, float]) -> bool:
    return box[0] <= lng <= box[2] and box[1] <= lat <= box[3]


def _points(polygon: dict) -> list[tuple[float, float]]:
    rings: Iterable[Sequence[Sequence[float]]] = polygon.get("coordinates") or []
    return [(float(p[0]), float(p[1])) for ring in rings for p in ring]


def boundary_country_issue(polygon: dict, country: str | None) -> BoundaryIssue | None:
    """``SWAPPED_AXES`` when the polygon lies outside the country but would lie inside it with
    each pair swapped; ``OUTSIDE_COUNTRY`` when any point lies outside the country box; else
    None. Unknown country: None."""
    box = COUNTRY_BOUNDS.get((country or "").upper())
    pts = _points(polygon)
    if box is None or not pts:
        return None
    if all(_inside(lng, lat, box) for lng, lat in pts):
        return None
    if all(_inside(lat, lng, box) for lng, lat in pts):
        return "SWAPPED_AXES"
    return "OUTSIDE_COUNTRY"


SWAPPED_MESSAGE = (
    "Longitude and latitude look swapped: the points fall outside {country} as written but inside "
    "it when each pair is reversed. Write each point as longitude then latitude "
    "(for Dubai: 55.3 25.2)."
)
OUTSIDE_MESSAGE = "Some points lie outside {country}. Check the coordinates before you commit."
