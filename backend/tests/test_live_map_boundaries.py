"""Live map boundaries, trail days and swapped coordinates (owner, 1 Dec 2026).

Cause of "imported boundaries don't show on the Live Map": the map asked ``/boundary-queue``
without a status, and that endpoint defaults to UNSET (worksites *without* a boundary), so the
map never had a polygon to draw; Supervisors and Viewers got 403 there as well. Separately, the
imports only checked latitude ±90 / longitude ±180, so a UAE polygon typed latitude first was
stored near Finland. The map now uses ``GET /live/boundaries`` (scoped, boundaries only) and the
writers refuse swapped axes.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from fw.core.clock import get_country_timezone, site_today
from fw.core.db import async_session_factory
from fw.modules.events import MobileEventLog
from fw.modules.jobs.models import Worksite
from fw.modules.org.models import RegisteredDevice
from fw.rules.geo_bounds import boundary_country_issue
from tests.test_dec57_scope import _h, ctx  # noqa: F401  (fixture)

pytestmark = [pytest.mark.asyncio]

SQUARE = "POLYGON((55.30 25.20, 55.301 25.20, 55.301 25.201, 55.30 25.201, 55.30 25.20))"
SWAPPED = "POLYGON((25.20 55.30, 25.20 55.301, 25.201 55.301, 25.201 55.30, 25.20 55.30))"


def _poly(points: list[tuple[float, float]]) -> dict:
    return {"type": "Polygon", "coordinates": [[list(p) for p in points]]}


def test_country_issue_rule() -> None:
    ok = _poly([(55.3, 25.2), (55.31, 25.2), (55.31, 25.21), (55.3, 25.2)])
    swapped = _poly([(25.2, 55.3), (25.2, 55.31), (25.21, 55.31), (25.2, 55.3)])
    oman = _poly([(57.0, 23.5), (57.01, 23.5), (57.01, 23.51), (57.0, 23.5)])
    assert boundary_country_issue(ok, "AE") is None
    assert boundary_country_issue(swapped, "AE") == "SWAPPED_AXES"
    assert boundary_country_issue(oman, "AE") == "OUTSIDE_COUNTRY"
    assert boundary_country_issue(swapped, "XX") is None


async def _set_boundary(ws: Worksite, wkt: str = SQUARE) -> None:
    async with async_session_factory() as session:
        await session.execute(
            text("UPDATE worksites SET boundary = ST_GeomFromText(:w, 4326) WHERE id = :id"),
            {"w": wkt, "id": ws.id},
        )
        await session.commit()


async def test_live_boundaries_returns_set_boundaries_in_scope(ctx) -> None:  # noqa: F811
    client, s = ctx
    for ws in (s.site_a, s.site_b, s.site_u):
        await _set_boundary(ws)

    r = await client.get("/api/v1/live/boundaries", headers=_h(s.admin_token))
    assert r.status_code == 200, r.text
    admin_ids = {w["id"] for w in r.json()["worksites"]}
    assert {str(s.site_a.id), str(s.site_b.id), str(s.site_u.id)} <= admin_ids
    first = next(w for w in r.json()["worksites"] if w["id"] == str(s.site_a.id))
    assert first["boundary_geojson"]["type"] == "Polygon"
    assert first["boundary_geojson"]["coordinates"][0][0] == [55.3, 25.2]  # [lng, lat]

    # Supervisor A (403 on /boundary-queue) sees site A, where WB works today. Not site B: WA
    # (A's crew) works there today, and that day belongs to site B's supervisor (DEC-57).
    # Not the unassigned site U.
    r = await client.get("/api/v1/boundary-queue", headers=_h(s.sup_a_token))
    assert r.status_code == 403
    r = await client.get("/api/v1/live/boundaries", headers=_h(s.sup_a_token))
    assert r.status_code == 200, r.text
    sup_ids = {w["id"] for w in r.json()["worksites"]}
    assert str(s.site_a.id) in sup_ids
    assert str(s.site_b.id) not in sup_ids and str(s.site_u.id) not in sup_ids
    # The Engineer over Supervisor A sees A's site and the site where crew member WA works.
    r = await client.get("/api/v1/live/boundaries", headers=_h(s.eng_token))
    eng_ids = {w["id"] for w in r.json()["worksites"]}
    assert {str(s.site_a.id), str(s.site_b.id)} <= eng_ids and str(s.site_u.id) not in eng_ids


async def test_boundaries_page_all_statuses_includes_set_ones(ctx) -> None:  # noqa: F811
    client, s = ctx
    await _set_boundary(s.site_a)
    r = await client.get(
        "/api/v1/boundary-queue?status=ALL&limit=500&entity_type=WORKSITE",
        headers=_h(s.admin_token),
    )
    assert r.status_code == 200
    assert any(i["id"] == str(s.site_a.id) and i["boundary_geojson"] for i in r.json()["items"])


async def test_import_refuses_swapped_axes_and_warns_outside_country(ctx) -> None:  # noqa: F811
    client, s = ctx
    oman = "POLYGON((57.0 23.5, 57.001 23.5, 57.001 23.501, 57.0 23.501, 57.0 23.5))"
    r = await client.post(
        "/api/v1/boundaries/import",
        headers=_h(s.admin_token),
        json={
            "items": [
                {"entity_type": "WORKSITE", "code": s.site_a.job_number, "polygon": SWAPPED},
                {"entity_type": "WORKSITE", "code": s.site_b.job_number, "polygon": oman},
                {"entity_type": "WORKSITE", "code": s.site_u.job_number, "polygon": SQUARE},
            ]
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["updated_count"] == 2 and body["skipped_count"] == 1
    (err,) = body["errors"]
    assert err["code"] == s.site_a.job_number and "swapped" in err["reason"]
    (warn,) = body["warnings"]
    assert warn["code"] == s.site_b.job_number and "outside AE" in warn["reason"]

    async with async_session_factory() as session:
        stored = (
            await session.execute(
                text("SELECT boundary IS NULL FROM worksites WHERE id = :id"),
                {"id": s.site_a.id},
            )
        ).scalar_one()
    assert stored is True  # the swapped polygon was not saved

    # The drawn / edited path refuses it too.
    r = await client.put(
        f"/api/v1/worksites/{s.site_a.id}/boundary",
        headers=_h(s.admin_token),
        json={
            "boundary": {
                "type": "Polygon",
                "coordinates": [[[25.2, 55.3], [25.2, 55.301], [25.201, 55.301], [25.2, 55.3]]],
            }
        },
    )
    assert r.status_code == 422 and r.json()["code"] == "SWAPPED_AXES"


async def test_trail_days_lists_dates_with_positions_in_scope(ctx) -> None:  # noqa: F811
    client, s = ctx
    today = site_today("AE")
    tz = get_country_timezone("AE")
    async with async_session_factory() as session:
        device = RegisteredDevice(
            id=uuid4(),
            employee_id=s.wa.id,
            device_identifier=f"dev-{uuid4().hex[:8]}",
            platform="ANDROID",
            is_active=True,
        )
        session.add(device)
        await session.flush()
        # Today 00:30 site time is still "yesterday" in UTC: the date must be site-local.
        local = datetime(today.year, today.month, today.day, 0, 30, tzinfo=tz)
        for ts, lat in ((local, Decimal("25.2")), (local + timedelta(hours=3), None)):
            session.add(
                MobileEventLog(
                    event_id=uuid4(),
                    employee_id=s.wa.id,
                    device_id=device.id,
                    event_type="PING",
                    event_timestamp_utc=ts.astimezone(UTC),
                    latitude=lat,
                    longitude=Decimal("55.3") if lat else None,
                    accuracy_meters=10.0,
                    server_received_at=datetime.now(UTC),
                    processing_status="ENRICHED",
                    server_verdict="INSIDE",
                )
            )
        await session.commit()
    month = today.strftime("%Y-%m")
    url = f"/api/v1/live/trail/{s.wa.id}/days?month={month}"

    r = await client.get(url, headers=_h(s.admin_token))
    assert r.status_code == 200, r.text
    assert r.json() == {"month": month, "dates": [today.isoformat()]}
    # Like the trail (DEC-57): Supervisor B sees the day through site B, where WA works today,
    # and the Engineer through the crew; Supervisor A doesn't (WA was on another site).
    for token in (s.sup_b_token, s.eng_token):
        r = await client.get(url, headers=_h(token))
        assert r.json()["dates"] == [today.isoformat()]
    r = await client.get(url, headers=_h(s.sup_a_token))
    assert r.json()["dates"] == []
    trail = await client.get(
        f"/api/v1/live/trail/{s.wa.id}?date={today}", headers=_h(s.sup_a_token)
    )
    assert trail.status_code == 403  # the same rule as the trail itself
    r = await client.get(
        f"/api/v1/live/trail/{s.wa.id}/days?month=2026-13", headers=_h(s.admin_token)
    )
    assert r.status_code == 422


async def test_trail_days_hidden_outside_scope(ctx) -> None:  # noqa: F811
    client, s = ctx
    # An engineer with no link to WB and no site day for WB sees no dates (nothing leaks).
    async with async_session_factory() as session:
        device = RegisteredDevice(
            id=uuid4(),
            employee_id=s.wb.id,
            device_identifier=f"dev-{uuid4().hex[:8]}",
            platform="ANDROID",
            is_active=True,
        )
        session.add(device)
        await session.flush()
        session.add(
            MobileEventLog(
                event_id=uuid4(),
                employee_id=s.wb.id,
                device_id=device.id,
                event_type="PING",
                event_timestamp_utc=datetime.now(UTC) - timedelta(days=40),
                latitude=Decimal("25.2"),
                longitude=Decimal("55.3"),
                accuracy_meters=10.0,
                server_received_at=datetime.now(UTC),
                processing_status="ENRICHED",
                server_verdict="INSIDE",
            )
        )
        await session.commit()
    month = (datetime.now(get_country_timezone("AE")) - timedelta(days=40)).strftime("%Y-%m")
    url = f"/api/v1/live/trail/{s.wb.id}/days?month={month}"
    r = await client.get(url, headers=_h(s.admin_token))
    assert len(r.json()["dates"]) >= 1
    r = await client.get(url, headers=_h(s.eng_token))
    assert r.status_code == 200 and r.json()["dates"] == []
