"""Repository for archive records and retention data pruning."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Date, Select, and_, cast, delete, func, not_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from fw.modules.archive.models import ArchiveRecord
from fw.modules.attendance import SiteVisit, TrackingGap
from fw.modules.events import EmployeeLastPosition, MobileEventLog, StreamTicket
from fw.modules.notifications import Alert
from fw.modules.org import Employee, EmployeeDocument
from fw.modules.settings import Country
from fw.modules.sync import SyncChange

# The geometry is derived from latitude and longitude, which the archive keeps.
_DERIVED_EVENT_COLUMNS = frozenset({"geom"})


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    return str(value)


# Rows fetched per round trip by the yearly archive (PERF-2): a few MB of JSON at a time.
ARCHIVE_CHUNK_ROWS = 5000


def json_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows made JSON-safe, every column kept, so the archive loses no field (DOC-1)."""
    return [{key: _json_value(value) for key, value in row.items()} for row in rows]


async def _stream_rows(
    session: AsyncSession, stmt: Select[Any], chunk: int
) -> AsyncIterator[list[dict[str, Any]]]:
    """A query's rows in chunks through a server-side cursor: plain column values, no ORM
    objects, so nothing builds up in the session (PERF-2)."""
    result = await session.stream(stmt.execution_options(yield_per=chunk))
    async for part in result.mappings().partitions(chunk):
        yield [dict(row) for row in part]


def _year_work_date_filter(column: Any, year: int) -> tuple[Any, ...]:
    return (column >= date(year, 1, 1), column <= date(year, 12, 31))


def _year_event_ids(year: int) -> Select[Any]:
    """The ids of the year's events: the rows the archive holds and the purge deletes (PRIV-5).

    An event belongs to the year of its date in the worker's country, the rule visits and gaps
    use (``work_date``), not the UTC year: an event at 01:00 on 1 January in Dubai is 21:00 on
    31 December in UTC. An event that a visit or gap of another year still points at stays, so
    the purge never breaks a kept row (an overnight visit whose work date is the next year).
    """
    ev = aliased(MobileEventLog)
    local_date = cast(func.timezone(Country.time_zone, ev.event_timestamp_utc), Date)
    outside_year = not_(and_(*_year_work_date_filter(SiteVisit.work_date, year)))
    kept_visit = (
        select(SiteVisit.id)
        .where(
            or_(SiteVisit.entry_event_id == ev.event_id, SiteVisit.exit_event_id == ev.event_id),
            outside_year,
        )
        .exists()
    )
    kept_gap = (
        select(TrackingGap.id)
        .where(
            or_(
                TrackingGap.disabled_event_id == ev.event_id,
                TrackingGap.enabled_event_id == ev.event_id,
            ),
            not_(and_(*_year_work_date_filter(TrackingGap.work_date, year))),
        )
        .exists()
    )
    return (
        select(ev.event_id)
        .join(Employee, Employee.id == ev.employee_id)
        .join(Country, Country.code == Employee.country)
        .where(
            # a day either side of the UTC year covers every country's offset
            ev.event_timestamp_utc >= datetime(year, 1, 1, tzinfo=UTC) - timedelta(days=1),
            ev.event_timestamp_utc < datetime(year + 1, 1, 1, tzinfo=UTC) + timedelta(days=1),
            local_date >= date(year, 1, 1),
            local_date <= date(year, 12, 31),
            not_(kept_visit),
            not_(kept_gap),
        )
    )


class ArchiveRepository:
    """Database repository for archive records, retention purges, and anonymisation."""

    @staticmethod
    async def create(session: AsyncSession, record: ArchiveRecord) -> ArchiveRecord:
        session.add(record)
        await session.flush()
        return record

    @staticmethod
    async def get_by_id(session: AsyncSession, archive_id: UUID) -> ArchiveRecord | None:
        stmt = select(ArchiveRecord).where(ArchiveRecord.id == archive_id)
        res = await session.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    async def get_by_year(session: AsyncSession, year: int) -> ArchiveRecord | None:
        stmt = (
            select(ArchiveRecord)
            .where(ArchiveRecord.year == year)
            .order_by(ArchiveRecord.created_at.desc())
        )
        res = await session.execute(stmt)
        return res.scalars().first()

    @staticmethod
    async def list_archives(
        session: AsyncSession, limit: int = 50, offset: int = 0
    ) -> list[ArchiveRecord]:
        stmt = (
            select(ArchiveRecord)
            .order_by(ArchiveRecord.year.desc(), ArchiveRecord.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        res = await session.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    def stream_year_events(
        session: AsyncSession, year: int, chunk: int = ARCHIVE_CHUNK_ROWS
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """The year's events (see `_year_event_ids`), every column but `geom`, in chunks (PERF-2).

        The rows the purge deletes, oldest first.
        """
        columns = [c for c in MobileEventLog.__table__.c if c.name not in _DERIVED_EVENT_COLUMNS]
        stmt = (
            select(*columns)
            .where(MobileEventLog.event_id.in_(_year_event_ids(year)))
            .order_by(MobileEventLog.event_timestamp_utc.asc(), MobileEventLog.event_id.asc())
        )
        return _stream_rows(session, stmt, chunk)

    @staticmethod
    def stream_year_visits(
        session: AsyncSession, year: int, chunk: int = ARCHIVE_CHUNK_ROWS
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Every column of the year's site visits (local work date), in chunks, as purged."""
        stmt = (
            select(*SiteVisit.__table__.c)
            .where(*_year_work_date_filter(SiteVisit.work_date, year))
            .order_by(SiteVisit.work_date.asc(), SiteVisit.id.asc())
        )
        return _stream_rows(session, stmt, chunk)

    @staticmethod
    def stream_year_gaps(
        session: AsyncSession, year: int, chunk: int = ARCHIVE_CHUNK_ROWS
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Every column of the year's tracking gaps (local work date), in chunks, as purged."""
        stmt = (
            select(*TrackingGap.__table__.c)
            .where(*_year_work_date_filter(TrackingGap.work_date, year))
            .order_by(TrackingGap.work_date.asc(), TrackingGap.id.asc())
        )
        return _stream_rows(session, stmt, chunk)

    @staticmethod
    async def purge_year_records(session: AsyncSession, year: int) -> dict[str, int]:
        """Purge the year's tracking gaps, site visits and events: the rows the archive holds.

        A worker's last known position pointing at a purged event is deleted with it (PRIV-5):
        it is a copy of that event, the live map then shows no position, and a new event from
        the phone writes a new one. Its foreign key used to abort the whole purge.
        """
        # Set administrative bypass for append-only trigger on mobile_event_logs
        await session.execute(text("SET LOCAL fwt.bypass_immutability = 'on'"))

        # 1. Purge tracking gaps for the year
        del_gaps = await session.execute(
            delete(TrackingGap).where(*_year_work_date_filter(TrackingGap.work_date, year))
        )
        gaps_count = int(getattr(del_gaps, "rowcount", 0) or 0)

        # 2. Purge site visits for the year (which reference mobile_event_logs)
        del_visits = await session.execute(
            delete(SiteVisit).where(*_year_work_date_filter(SiteVisit.work_date, year))
        )
        visits_count = int(getattr(del_visits, "rowcount", 0) or 0)

        # 3. Last known positions copied from the year's events
        del_positions = await session.execute(
            delete(EmployeeLastPosition).where(
                EmployeeLastPosition.last_event_id.in_(_year_event_ids(year))
            )
        )
        positions_count = int(getattr(del_positions, "rowcount", 0) or 0)

        # 4. Purge mobile_event_logs for the year
        del_events = await session.execute(
            delete(MobileEventLog).where(MobileEventLog.event_id.in_(_year_event_ids(year)))
        )
        events_count = int(getattr(del_events, "rowcount", 0) or 0)

        await session.flush()
        return {
            "events_purged": events_count,
            "visits_purged": visits_count,
            "gaps_purged": gaps_count,
            "last_positions_cleared": positions_count,
        }

    @staticmethod
    async def last_sync_change_id_before(session: AsyncSession, cutoff_datetime: datetime) -> int:
        """The highest sync change id older than the cutoff (0 when none): the purge's floor."""
        value = await session.scalar(
            select(func.max(SyncChange.id)).where(SyncChange.created_at < cutoff_datetime)
        )
        return int(value or 0)

    @staticmethod
    async def purge_expired_sync_changes(session: AsyncSession, cutoff_datetime: datetime) -> int:
        stmt = delete(SyncChange).where(SyncChange.created_at < cutoff_datetime)
        res = await session.execute(stmt)
        await session.flush()
        return int(getattr(res, "rowcount", 0) or 0)

    @staticmethod
    async def purge_expired_alerts(session: AsyncSession, cutoff_datetime: datetime) -> int:
        stmt = delete(Alert).where(
            Alert.status == "RESOLVED",
            Alert.created_at < cutoff_datetime,
        )
        res = await session.execute(stmt)
        await session.flush()
        return int(getattr(res, "rowcount", 0) or 0)

    @staticmethod
    async def purge_expired_stream_tickets(session: AsyncSession, cutoff_datetime: datetime) -> int:
        stmt = delete(StreamTicket).where(StreamTicket.expires_at < cutoff_datetime)
        res = await session.execute(stmt)
        await session.flush()
        return int(getattr(res, "rowcount", 0) or 0)

    @staticmethod
    async def get_terminations_for_anonymisation(
        session: AsyncSession, cutoff_date: date
    ) -> list[Employee]:
        stmt = select(Employee).where(
            Employee.employment_end_date.is_not(None),
            Employee.employment_end_date <= cutoff_date,
            Employee.anonymised_at.is_(None),
        )
        res = await session.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def anonymise_employee(session: AsyncSession, employee: Employee) -> None:
        short_id = str(employee.id)[:8]
        employee.name = f"Anonymised Worker {short_id}"
        employee.phone = None
        employee.email = None
        employee.anonymised_at = datetime.now(UTC)

        # Deactivate any employee documents
        del_docs_stmt = delete(EmployeeDocument).where(EmployeeDocument.employee_id == employee.id)
        await session.execute(del_docs_stmt)
        await session.flush()
