"""Repository for archive records and retention data pruning."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, inspect, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.archive.models import ArchiveRecord
from fw.modules.attendance import SiteVisit, TrackingGap
from fw.modules.events import MobileEventLog, StreamTicket
from fw.modules.notifications import Alert
from fw.modules.org import Employee, EmployeeDocument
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


def _row_to_dict(row: Any, skip: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Every mapped column of a row, JSON-safe, so the archive loses no field (DOC-1)."""
    mapper = inspect(row).mapper
    return {
        attr.columns[0].name: _json_value(getattr(row, attr.key))
        for attr in mapper.column_attrs
        if attr.columns[0].name not in skip
    }


def _year_events_filter(year: int) -> tuple[Any, ...]:
    start_dt = datetime(year, 1, 1, tzinfo=UTC)
    end_dt = datetime(year + 1, 1, 1, tzinfo=UTC)
    return (
        MobileEventLog.event_timestamp_utc >= start_dt,
        MobileEventLog.event_timestamp_utc < end_dt,
    )


def _year_work_date_filter(column: Any, year: int) -> tuple[Any, ...]:
    return (column >= date(year, 1, 1), column <= date(year, 12, 31))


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
    async def query_year_events(
        session: AsyncSession, year: int, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Every column of the year's events (UTC year), the same rows the purge deletes."""
        stmt = (
            select(MobileEventLog)
            .where(*_year_events_filter(year))
            .order_by(MobileEventLog.event_timestamp_utc.asc())
        )
        if limit:
            stmt = stmt.limit(limit)
        res = await session.execute(stmt)
        return [_row_to_dict(ev, skip=_DERIVED_EVENT_COLUMNS) for ev in res.scalars().all()]

    @staticmethod
    async def query_year_visits(
        session: AsyncSession, year: int, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Every column of the year's site visits (local work date), as the purge deletes them."""
        stmt = select(SiteVisit).where(*_year_work_date_filter(SiteVisit.work_date, year))
        if limit:
            stmt = stmt.limit(limit)
        res = await session.execute(stmt)
        return [_row_to_dict(v) for v in res.scalars().all()]

    @staticmethod
    async def query_year_gaps(
        session: AsyncSession, year: int, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Every column of the year's tracking gaps (local work date), as the purge deletes them."""
        stmt = select(TrackingGap).where(*_year_work_date_filter(TrackingGap.work_date, year))
        if limit:
            stmt = stmt.limit(limit)
        res = await session.execute(stmt)
        return [_row_to_dict(g) for g in res.scalars().all()]

    @staticmethod
    async def purge_year_records(session: AsyncSession, year: int) -> dict[str, int]:
        """Purge the year's tracking gaps, site visits and events: the rows the archive holds."""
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

        # 3. Purge mobile_event_logs for the year
        del_events = await session.execute(delete(MobileEventLog).where(*_year_events_filter(year)))
        events_count = int(getattr(del_events, "rowcount", 0) or 0)

        await session.flush()
        return {
            "events_purged": events_count,
            "visits_purged": visits_count,
            "gaps_purged": gaps_count,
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
