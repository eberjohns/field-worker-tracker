"""Country bounding boxes and the swapped-axis check for boundary polygons.

The boxes are each country's ``map_bounds`` in ``fw.rules.countries`` (the web editor reads the
same values through ``countries.generated.ts``). GeoJSON
and WKT are [longitude, latitude]. A UAE polygon typed latitude first (``25.2 55.3``) is still
inside the global ranges (latitude ±90, longitude ±180) but lands near Finland, so the global
check alone can't catch it.
"""

from collections.abc import Iterable, Sequence
from typing import Literal

from fw.rules.countries import active_countries, get_country


def country_bounds(country: str | None) -> tuple[float, float, float, float] | None:
    """(min_lng, min_lat, max_lng, max_lat) of the country's map area; None when it has none."""
    c = get_country(country)
    return c.map_bounds if c else None


def _all_bounds() -> list[tuple[float, float, float, float]]:
    return [c.map_bounds for c in active_countries() if c.map_bounds]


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
    box = country_bounds(country)
    pts = _points(polygon)
    if box is None or not pts:
        return None
    if all(_inside(lng, lat, box) for lng, lat in pts):
        return None
    if all(_inside(lat, lng, box) for lng, lat in pts):
        return "SWAPPED_AXES"
    return "OUTSIDE_COUNTRY"


def boundary_issue_any_country(polygon: dict) -> BoundaryIssue | None:
    """The same check for a record with no country (accommodations; one server for every
    country, owner 7 Dec 2026): fine when the polygon lies inside any one country's box."""
    pts = _points(polygon)
    if not pts:
        return None
    boxes = _all_bounds()
    if not boxes:
        return None
    if any(all(_inside(lng, lat, b) for lng, lat in pts) for b in boxes):
        return None
    if any(all(_inside(lat, lng, b) for lng, lat in pts) for b in boxes):
        return "SWAPPED_AXES"
    return "OUTSIDE_COUNTRY"


def any_country_label() -> str:
    """How the any-country check names the area in its messages: "UAE or Saudi Arabia"."""
    return " or ".join(c.short_name for c in active_countries())


SWAPPED_MESSAGE = (
    "Longitude and latitude look swapped: the points fall outside {country} as written but inside "
    "it when each pair is reversed. Write each point as longitude then latitude "
    "(for Dubai: 55.3 25.2)."
)
OUTSIDE_MESSAGE = "Some points lie outside {country}. Check the coordinates before you commit."
