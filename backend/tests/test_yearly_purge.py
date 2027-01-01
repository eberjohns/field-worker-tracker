"""PERF-1 and PRIV-5 (pre-pilot audit): the yearly purge can finish and never aborts.

- PERF-1: the five foreign keys to ``mobile_event_logs`` have indexes, so each deleted event is
  checked by index lookups instead of table scans.
- PRIV-5: a worker's last known position no longer blocks the purge; events belong to the year
  of their date in the worker's country, the rule visits and gaps use; an event a kept visit
  still points at stays.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from fw.core.db import async_session_factory
from fw.main import app  # noqa: F401  (loads every model)
from fw.modules.archive.service import ArchiveService
from fw.modules.attendance import SiteVisit
from fw.modules.events import EmployeeLastPosition, MobileEventLog
from fw.modules.org import Employee, RegisteredDevice

# Years far past the 13 months kept live, and used by no other test.
YEAR_A = 2018
YEAR_B = 2019

_INDEXES = {
    "ix_site_visits_entry_event_id",
    "ix_site_visits_exit_event_id",
    "ix_tracking_gaps_disabled_event_id",
    "ix_tracking_gaps_enabled_event_id",
    "ix_employee_last_position_last_event_id",
}


async def _worker(session: Any, country: str = "AE") -> tuple[UUID, UUID]:
    emp_id, dev_id = uuid4(), uuid4()
    session.add(
        Employee(
            id=emp_id,
            tally_id=f"YP_{emp_id.hex[:6]}",
            name="Yearly Purge Worker",
            role="WORKER",
            country=country,
            is_active=True,
        )
    )
    await session.flush()
    session.add(
        RegisteredDevice(
            id=dev_id,
            employee_id=emp_id,
            device_identifier=f"yp_{dev_id.hex[:6]}",
            platform="ANDROID",
            device_model="Pixel 7",
            os_version="Android 14",
            app_version="1.0.0",
            is_active=True,
            last_seen_at=datetime.now(UTC),
        )
    )
    await session.flush()
    return emp_id, dev_id


async def _event(session: Any, emp_id: UUID, dev_id: UUID, at: datetime) -> UUID:
    ev_id = uuid4()
    session.add(
        MobileEventLog(
            event_id=ev_id,
            employee_id=emp_id,
            device_id=dev_id,
            event_type="ENTRY",
            event_timestamp_utc=at,
            latitude=Decimal("25.100000"),
            longitude=Decimal("55.200000"),
            accuracy_meters=5.0,
            is_mock_location=False,
            sequence_number=1,
            device_clock_utc=at,
            server_received_at=at,
            raw_payload={},
            processing_status="PROCESSED",
        )
    )
    await session.flush()
    return ev_id


def _visit(emp_id: UUID, ev_id: UUID, work_date: date, at: datetime) -> SiteVisit:
    return SiteVisit(
        id=uuid4(),
        employee_id=emp_id,
        work_date=work_date,
        place_type="SITE",
        entry_event_id=ev_id,
        entry_at=at,
        last_inside_at=at + timedelta(hours=1),
    )


async def _purge(session: Any, year: int) -> dict[str, int]:
    record = await ArchiveService.create_yearly_archive(
        session=session, year=year, purge_live_events=True, purge_confirmation=f"PURGE {year}"
    )
    return record.details["purged_details"]


async def _exists(session: Any, model: Any, key: Any) -> bool:
    session.expunge_all()
    return await session.get(model, key) is not None


@pytest.mark.asyncio
async def test_the_five_foreign_keys_to_events_have_valid_indexes():
    async with async_session_factory() as session:
        rows = await session.execute(
            text(
                "SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = ANY(:names) AND i.indisvalid"
            ),
            {"names": list(_INDEXES)},
        )
        assert {r[0] for r in rows} == _INDEXES


@pytest.mark.asyncio
async def test_a_last_known_position_no_longer_blocks_the_purge():
    async with async_session_factory() as session:
        emp_id, dev_id = await _worker(session)
        at = datetime(YEAR_A, 6, 15, 6, 0, tzinfo=UTC)
        ev_id = await _event(session, emp_id, dev_id, at)
        session.add(_visit(emp_id, ev_id, date(YEAR_A, 6, 15), at))
        session.add(
            EmployeeLastPosition(
                employee_id=emp_id,
                last_event_id=ev_id,
                event_type="ENTRY",
                latitude=Decimal("25.100000"),
                longitude=Decimal("55.200000"),
                event_timestamp_utc=at,
                received_at_utc=at,
                last_contact_at=at,
            )
        )
        await session.commit()

        purged = await _purge(session, YEAR_A)

        assert purged["last_positions_cleared"] >= 1
        assert not await _exists(session, MobileEventLog, ev_id)
        assert not await _exists(session, EmployeeLastPosition, emp_id)


@pytest.mark.asyncio
async def test_events_belong_to_the_year_of_their_country_date():
    """21:00 UTC on 31 Dec is 01:00 on 1 Jan in Dubai: the event goes with the next year's visit."""
    async with async_session_factory() as session:
        emp_id, dev_id = await _worker(session, "AE")
        at = datetime(YEAR_A, 12, 31, 21, 0, tzinfo=UTC)
        ev_id = await _event(session, emp_id, dev_id, at)
        visit = _visit(emp_id, ev_id, date(YEAR_B, 1, 1), at)
        session.add(visit)
        await session.commit()
        visit_id = visit.id

        await _purge(session, YEAR_A)  # used to abort on the visit's RESTRICT foreign key
        assert await _exists(session, MobileEventLog, ev_id)
        assert await _exists(session, SiteVisit, visit_id)

        await _purge(session, YEAR_B)
        assert not await _exists(session, MobileEventLog, ev_id)
        assert not await _exists(session, SiteVisit, visit_id)


@pytest.mark.asyncio
async def test_an_event_a_kept_visit_points_at_stays():
    """An overnight visit dated the next year keeps its entry event from the purged year."""
    async with async_session_factory() as session:
        emp_id, dev_id = await _worker(session, "SA")
        at = datetime(YEAR_A, 12, 31, 12, 0, tzinfo=UTC)  # 15:00 on 31 Dec in Riyadh
        ev_id = await _event(session, emp_id, dev_id, at)
        visit = _visit(emp_id, ev_id, date(YEAR_B, 1, 1), at)
        session.add(visit)
        await session.commit()

        await _purge(session, YEAR_A)

        assert await _exists(session, MobileEventLog, ev_id)
        assert await _exists(session, SiteVisit, visit.id)
