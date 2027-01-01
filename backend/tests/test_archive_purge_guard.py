"""DOC-1 (pre-pilot audit): the yearly archive never purges by default, purging needs a typed
confirmation and a year past the 13 months kept live (DEC-38), and the purge deletes only
what the archive holds."""

import gzip
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from fw.core.config import get_settings
from fw.core.db import async_session_factory
from fw.core.errors import AppError
from fw.main import app
from fw.modules.archive.crypto import decrypt_payload
from fw.modules.archive.models import ArchiveRecord
from fw.modules.archive.repository import ArchiveRepository
from fw.modules.archive.service import ArchiveService
from fw.modules.attendance import SiteVisit, TrackingGap
from fw.modules.events import MobileEventLog
from fw.modules.org import Employee, RegisteredDevice
from tests.system_admin import get_or_create_system_admin

OLD_YEAR = 2021  # far past the live window whatever today is
GAP_YEAR = 2022


async def _seed_year(session: Any, year: int) -> dict[str, UUID]:
    """One worker with an event, a site visit and a tracking gap in `year`."""
    emp_id, dev_id = uuid4(), uuid4()
    session.add(
        Employee(
            id=emp_id,
            tally_id=f"PRG_{emp_id.hex[:6]}",
            name="Purge Guard Worker",
            role="WORKER",
            country="AE",
            is_active=True,
        )
    )
    await session.flush()
    session.add(
        RegisteredDevice(
            id=dev_id,
            employee_id=emp_id,
            device_identifier=f"dev_{dev_id.hex[:6]}",
            platform="ANDROID",
            device_model="Pixel 7",
            os_version="Android 14",
            app_version="1.0.0",
            is_active=True,
            last_seen_at=datetime.now(UTC),
        )
    )
    await session.flush()
    at = datetime(year, 6, 15, 6, 0, tzinfo=UTC)
    ev_id = uuid4()
    session.add(
        MobileEventLog(
            event_id=ev_id,
            employee_id=emp_id,
            device_id=dev_id,
            event_type="ENTRY",
            event_timestamp_utc=at,
            latitude=Decimal("25.123456"),
            longitude=Decimal("55.123456"),
            accuracy_meters=5.0,
            is_mock_location=True,
            sequence_number=42,
            device_clock_utc=at + timedelta(seconds=3),
            server_received_at=at + timedelta(minutes=1),
            raw_payload={"note": "kept in the archive"},
            processing_status="PROCESSED",
        )
    )
    await session.flush()
    visit_id, gap_id = uuid4(), uuid4()
    session.add(
        SiteVisit(
            id=visit_id,
            employee_id=emp_id,
            work_date=date(year, 6, 15),
            place_type="SITE",
            entry_event_id=ev_id,
            entry_at=at,
            last_inside_at=at + timedelta(hours=1),
        )
    )
    session.add(
        TrackingGap(
            id=gap_id,
            employee_id=emp_id,
            work_date=date(year, 6, 15),
            disabled_event_id=ev_id,
            started_at=at,
            ended_at=at + timedelta(minutes=30),
            duration_minutes=30,
        )
    )
    await session.commit()
    return {"event": ev_id, "visit": visit_id, "gap": gap_id}


async def _still_live(session: Any, ids: dict[str, UUID]) -> dict[str, bool]:
    return {
        "event": await session.get(MobileEventLog, ids["event"]) is not None,
        "visit": await session.get(SiteVisit, ids["visit"]) is not None,
        "gap": await session.get(TrackingGap, ids["gap"]) is not None,
    }


async def _archive_count(session: Any, year: int) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(ArchiveRecord).where(ArchiveRecord.year == year)
        )
        or 0
    )


def _read_file(path: str) -> bytes:
    return Path(path).read_bytes()


def _archive_files(year: int) -> set[Path]:
    archive_dir = Path(get_settings().ARCHIVE_STORAGE_PATH)
    return set(archive_dir.glob(f"fwt_archive_{year}_*")) if archive_dir.exists() else set()


async def _admin_headers(session: Any) -> dict[str, str]:
    admin = await get_or_create_system_admin(session)
    await session.commit()
    token = jwt.encode(
        {"sub": str(admin.id), "role": "ADMIN", "exp": datetime.now(UTC) + timedelta(hours=1)},
        get_settings().JWT_SECRET,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


def test_purge_window_is_13_months_after_the_year():
    from fw.modules.archive.service import check_purge_allowed, purge_allowed_from

    assert purge_allowed_from(2025) == date(2027, 2, 1)
    assert purge_allowed_from(2026) == date(2028, 2, 1)
    with pytest.raises(AppError) as too_recent:
        check_purge_allowed(2025, "PURGE 2025", date(2027, 1, 31))
    assert too_recent.value.code == "PURGE_TOO_RECENT"
    check_purge_allowed(2025, "PURGE 2025", date(2027, 2, 1))  # allowed from that day
    with pytest.raises(AppError) as wrong_text:
        check_purge_allowed(2020, "PURGE 2021", date(2027, 2, 1))
    assert wrong_text.value.code == "PURGE_CONFIRMATION_REQUIRED"


@pytest.mark.asyncio
async def test_generate_without_purge_flag_keeps_live_data():
    async with async_session_factory() as session:
        ids = await _seed_year(session, OLD_YEAR)
        headers = await _admin_headers(session)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            res = await c.post(
                "/api/v1/admin/archives/generate", headers=headers, json={"year": OLD_YEAR}
            )
        assert res.status_code == 200, res.text
        assert res.json()["purged_at"] is None
        assert await _still_live(session, ids) == {"event": True, "visit": True, "gap": True}


@pytest.mark.asyncio
async def test_purge_without_typed_confirmation_is_refused():
    async with async_session_factory() as session:
        ids = await _seed_year(session, OLD_YEAR)
        headers = await _admin_headers(session)
        before = await _archive_count(session, OLD_YEAR)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            res = await c.post(
                "/api/v1/admin/archives/generate",
                headers=headers,
                json={"year": OLD_YEAR, "purge_live_events": True},
            )
            wrong = await c.post(
                "/api/v1/admin/archives/generate",
                headers=headers,
                json={"year": OLD_YEAR, "purge_live_events": True, "purge_confirmation": "yes"},
            )
        assert res.status_code == 400, res.text
        assert res.json()["code"] == "PURGE_CONFIRMATION_REQUIRED"
        assert wrong.status_code == 400
        assert await _still_live(session, ids) == {"event": True, "visit": True, "gap": True}
        assert await _archive_count(session, OLD_YEAR) == before


@pytest.mark.asyncio
async def test_purge_inside_the_live_window_is_refused():
    last_year = datetime.now(UTC).year - 1  # always inside the 13 months
    async with async_session_factory() as session:
        headers = await _admin_headers(session)
        before = await _archive_count(session, last_year)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            res = await c.post(
                "/api/v1/admin/archives/generate",
                headers=headers,
                json={
                    "year": last_year,
                    "purge_live_events": True,
                    "purge_confirmation": f"PURGE {last_year}",
                },
            )
        assert res.status_code == 409, res.text
        assert res.json()["code"] == "PURGE_TOO_RECENT"
        assert await _archive_count(session, last_year) == before


@pytest.mark.asyncio
async def test_archive_holds_everything_the_purge_deletes():
    async with async_session_factory() as session:
        ids = await _seed_year(session, OLD_YEAR)
        record = await ArchiveService.create_yearly_archive(
            session=session,
            year=OLD_YEAR,
            purge_live_events=True,
            purge_confirmation=f"PURGE {OLD_YEAR}",
        )
        raw = _read_file(record.file_path)
        payload = json.loads(
            gzip.decompress(decrypt_payload(raw, get_settings().ARCHIVE_ENCRYPTION_KEY))
        )

        event = next(e for e in payload["events"] if e["event_id"] == str(ids["event"]))
        assert event["is_mock_location"] is True
        assert event["sequence_number"] == 42
        assert event["raw_payload"] == {"note": "kept in the archive"}
        assert event["device_clock_utc"] is not None
        assert event["server_received_at"] is not None
        assert any(v["id"] == str(ids["visit"]) for v in payload["visits"])
        gap = next(g for g in payload["tracking_gaps"] if g["id"] == str(ids["gap"]))
        assert gap["duration_minutes"] == 30

        purged = record.details["purged_details"]
        assert purged == {
            "events_purged": len(payload["events"]),
            "visits_purged": len(payload["visits"]),
            "gaps_purged": len(payload["tracking_gaps"]),
            "last_positions_cleared": 0,
        }
        assert await _still_live(session, ids) == {"event": False, "visit": False, "gap": False}


@pytest.mark.asyncio
async def test_purge_that_would_delete_unarchived_rows_deletes_nothing(monkeypatch):
    async def _no_rows() -> Any:
        return
        yield

    def archive_misses_the_gaps(session: Any, year: int, chunk: int = 0) -> Any:
        return _no_rows()

    monkeypatch.setattr(ArchiveRepository, "stream_year_gaps", archive_misses_the_gaps)
    async with async_session_factory() as session:
        ids = await _seed_year(session, GAP_YEAR)
        before = await _archive_count(session, GAP_YEAR)
        files_before = _archive_files(GAP_YEAR)
        with pytest.raises(AppError) as refused:
            await ArchiveService.create_yearly_archive(
                session=session,
                year=GAP_YEAR,
                purge_live_events=True,
                purge_confirmation=f"PURGE {GAP_YEAR}",
            )
        assert refused.value.code == "ARCHIVE_PURGE_MISMATCH"

    async with async_session_factory() as session:
        assert await _still_live(session, ids) == {"event": True, "visit": True, "gap": True}
        assert await _archive_count(session, GAP_YEAR) == before
        files_after = _archive_files(GAP_YEAR)
        assert files_after == files_before
