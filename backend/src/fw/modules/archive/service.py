"""Service layer for yearly archiving, verification, retention cleanup, and anonymisation."""

import asyncio
import gzip
import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import site_today
from fw.core.config import get_settings
from fw.core.db import allow_long_statements
from fw.core.errors import AppError
from fw.modules.archive.crypto import (
    compute_sha256,
    decrypt_payload,
    decrypt_with_any,
    encrypt_payload,
)
from fw.modules.archive.models import ArchiveRecord
from fw.modules.archive.repository import ArchiveRepository
from fw.modules.archive.schemas import (
    AnonymisationResult,
    ArchiveVerificationResult,
    RetentionPurgeResult,
)
from fw.modules.audit import AuditService
from fw.modules.org import Employee
from fw.modules.sync import SyncService

logger = structlog.get_logger(__name__)


def _write_archive_file(storage_dir_str: str, file_name: str, data: bytes) -> tuple[str, int]:
    storage_dir = Path(storage_dir_str)
    storage_dir.mkdir(parents=True, exist_ok=True)
    target = storage_dir / file_name
    with open(target, "wb") as f:
        f.write(data)
    return str(target), len(data)


def _read_archive_file(file_path_str: str) -> bytes:
    if not os.path.exists(file_path_str):
        raise FileNotFoundError(file_path_str)
    with open(file_path_str, "rb") as f:
        return f.read()


def _remove_archive_file(file_path_str: str) -> None:
    if os.path.exists(file_path_str):
        os.remove(file_path_str)


# DEC-38: raw location data stays live for 13 months after the end of its year's last day.
LIVE_MONTHS_AFTER_YEAR_END = 13


def purge_allowed_from(year: int) -> date:
    """The first day a year's raw location data may be purged: 13 months after 31 Dec (DEC-38)."""
    month_index = 12 + LIVE_MONTHS_AFTER_YEAR_END  # months after 1 Jan of `year`
    return date(year + month_index // 12, month_index % 12 + 1, 1)


def purge_confirmation_text(year: int) -> str:
    return f"PURGE {year}"


def check_purge_allowed(year: int, confirmation: str | None, today: date) -> None:
    """Refuse a purge without the typed confirmation, or inside the live window (DOC-1)."""
    expected = purge_confirmation_text(year)
    if (confirmation or "").strip() != expected:
        raise AppError(
            code="PURGE_CONFIRMATION_REQUIRED",
            message=f'Purging deletes live data for good. Type "{expected}" to confirm.',
            status_code=400,
        )
    allowed_from = purge_allowed_from(year)
    if today < allowed_from:
        raise AppError(
            code="PURGE_TOO_RECENT",
            message=(
                f"Location data for {year} stays live for 13 months (DEC-38). "
                f"It can be purged from {allowed_from.isoformat()}."
            ),
            status_code=409,
        )


class ArchiveService:
    """Orchestrates creation, cryptographic verification, retention purge, and anonymisation."""

    @staticmethod
    async def create_yearly_archive(
        session: AsyncSession,
        year: int,
        purge_live_events: bool = False,
        actor_id: UUID | None = None,
        purge_confirmation: str | None = None,
        today: date | None = None,
    ) -> ArchiveRecord:
        """Export a year's events, visits and tracking gaps, encrypt, verify, and optionally purge.

        The purge (DOC-1) is never the default. It needs the typed confirmation
        ``PURGE <year>``, is refused while the year is inside the 13 months kept live (DEC-38),
        and deletes only what the archive holds: the same rows, counted, in the same
        transaction; any difference or failure deletes nothing.
        """
        settings = get_settings()
        current_year = datetime.now(UTC).year
        if year > current_year:
            raise AppError(
                code="INVALID_ARCHIVE_YEAR",
                message=f"Cannot archive future year {year}.",
                status_code=400,
            )
        if purge_live_events:
            check_purge_allowed(year, purge_confirmation, today or datetime.now(UTC).date())

        logger.info("Starting yearly archive", year=year, purge_live=purge_live_events)
        await allow_long_statements(session)  # a year of events: past the 30 s timeout (M7)

        # 1. Query records: the same filters the purge uses
        events = await ArchiveRepository.query_year_events(session, year)
        visits = await ArchiveRepository.query_year_visits(session, year)
        gaps = await ArchiveRepository.query_year_gaps(session, year)

        payload_obj: dict[str, Any] = {
            "metadata": {
                "year": year,
                "event_count": len(events),
                "visit_count": len(visits),
                "gap_count": len(gaps),
                "generated_at": datetime.now(UTC).isoformat(),
            },
            "events": events,
            "visits": visits,
            "tracking_gaps": gaps,
        }
        json_bytes = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
        compressed_bytes = gzip.compress(json_bytes)

        # 2. Encrypt package with AES-256-GCM
        encrypted_package, checksum = encrypt_payload(
            compressed_bytes, settings.ARCHIVE_ENCRYPTION_KEY
        )

        # 3. Save to disk storage
        ts_str = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        file_name = f"fwt_archive_{year}_{ts_str}.enc"
        file_path_str, file_size = await asyncio.to_thread(
            _write_archive_file, settings.ARCHIVE_STORAGE_PATH, file_name, encrypted_package
        )
        file_path = Path(file_path_str)

        # 4. Immediate restore verification drill on the package
        try:
            sample_decrypted = decrypt_payload(encrypted_package, settings.ARCHIVE_ENCRYPTION_KEY)
            sample_json = json.loads(gzip.decompress(sample_decrypted).decode("utf-8"))
            if sample_json.get("metadata", {}).get("year") != year:
                raise ValueError("Restored payload metadata mismatch.")
        except Exception as err:
            logger.error("Archive self-verification failed", year=year, error=str(err))
            await asyncio.to_thread(_remove_archive_file, file_path_str)
            raise AppError(
                code="ARCHIVE_VERIFICATION_FAILED",
                message=f"Archive verification failed after encryption: {err}",
                status_code=500,
            ) from err

        # 5. Purge from live database if requested: only exactly what the archive holds
        purged_counts: dict[str, int] = {}
        purged_at: datetime | None = None
        if purge_live_events:
            archived = {
                "events_purged": len(events),
                "visits_purged": len(visits),
                "gaps_purged": len(gaps),
            }
            try:
                purged_counts = await ArchiveRepository.purge_year_records(session, year)
            except Exception as err:
                await session.rollback()
                await asyncio.to_thread(_remove_archive_file, file_path_str)
                logger.error("Archive purge failed", year=year, error_type=type(err).__name__)
                raise AppError(
                    code="ARCHIVE_PURGE_FAILED",
                    message=(
                        f"The purge for {year} failed, so nothing was archived or deleted. "
                        "Run the archive without purging, and report the problem."
                    ),
                    status_code=409,
                ) from err
            if {key: purged_counts.get(key) for key in archived} != archived:
                await session.rollback()
                await asyncio.to_thread(_remove_archive_file, file_path_str)
                raise AppError(
                    code="ARCHIVE_PURGE_MISMATCH",
                    message=(
                        f"The purge for {year} would delete rows that are not in the archive "
                        f"(archived {archived}, would delete {purged_counts}), so nothing was "
                        "deleted. Run it again."
                    ),
                    status_code=409,
                )
            purged_at = datetime.now(UTC)

        # 6. Save ArchiveRecord
        now = datetime.now(UTC)
        record = ArchiveRecord(
            year=year,
            file_name=file_name,
            file_path=str(file_path),
            file_size_bytes=file_size,
            sha256_checksum=checksum,
            encryption_algo="AES-256-GCM",
            record_count=len(events),
            status="COMPLETED",
            archived_at=now,
            verified_at=now,
            purged_at=purged_at,
            purged_record_count=purged_counts.get("events_purged", 0),
            details={
                "event_count": len(events),
                "visit_count": len(visits),
                "gap_count": len(gaps),
                "purged_details": purged_counts,
            },
        )
        await ArchiveRepository.create(session, record)

        # 7. Audit log
        if actor_id:
            await AuditService.log_action(
                session=session,
                action="YEARLY_ARCHIVE_CREATED",
                entity_type="ArchiveRecord",
                entity_id=str(record.id),
                diff={
                    "year": year,
                    "file_name": file_name,
                    "sha256": checksum,
                    "records_archived": len(events),
                    "purged": purge_live_events,
                },
                actor_user_id=actor_id,
                reason=f"Executed yearly archive for {year}",
            )

        await session.commit()
        return record

    @staticmethod
    async def verify_archive(
        session: AsyncSession,
        archive_id: UUID,
        actor_id: UUID | None = None,
    ) -> ArchiveVerificationResult:
        """Verify archive checksum and decrypt sample records to ensure integrity."""
        settings = get_settings()
        record = await ArchiveRepository.get_by_id(session, archive_id)
        if not record:
            raise AppError(
                code="ARCHIVE_NOT_FOUND", message="Archive record not found.", status_code=404
            )

        try:
            encrypted_data = await asyncio.to_thread(_read_archive_file, record.file_path)
        except FileNotFoundError as err:
            raise AppError(
                code="ARCHIVE_FILE_MISSING",
                message=f"Archive file {record.file_name} not found on storage.",
                status_code=404,
            ) from err

        # Checksum check
        actual_checksum = compute_sha256(encrypted_data)
        if actual_checksum != record.sha256_checksum:
            raise AppError(
                code="CHECKSUM_MISMATCH",
                message=f"SHA-256 checksum mismatch for archive {record.id}. Corrupted file.",
                status_code=409,
            )

        # Decrypt check
        try:
            decrypted = decrypt_with_any(
                encrypted_data,
                [settings.ARCHIVE_ENCRYPTION_KEY, *settings.ARCHIVE_ENCRYPTION_PREVIOUS_KEYS],
            )
            payload = json.loads(gzip.decompress(decrypted).decode("utf-8"))
            event_count = payload.get("metadata", {}).get("event_count", 0)
        except Exception as err:
            raise AppError(
                code="DECRYPTION_FAILED",
                message=f"Archive decryption failed: {err}",
                status_code=422,
            ) from err

        now_utc = datetime.now(UTC)
        record.verified_at = now_utc
        record.status = "VERIFIED"

        if actor_id:
            await AuditService.log_action(
                session=session,
                action="ARCHIVE_VERIFIED",
                entity_type="ArchiveRecord",
                entity_id=str(record.id),
                diff={
                    "verified_at": now_utc.isoformat(),
                    "status": "VERIFIED",
                },
                actor_user_id=actor_id,
                reason="Archive integrity and checksum verification passed",
            )

        await session.commit()
        return ArchiveVerificationResult(
            archive_id=record.id,
            verified=True,
            record_count=event_count,
            sha256_checksum=actual_checksum,
            message="Archive integrity verified successfully.",
        )

    @staticmethod
    async def run_retention_purge(
        session: AsyncSession,
        sync_days: int = 60,
        notif_months: int = 6,
        actor_id: UUID | None = None,
    ) -> RetentionPurgeResult:
        """Purge sync changes (>60 days default) and resolved notifications (>6 months default)."""
        now = datetime.now(UTC)
        sync_cutoff = now - timedelta(days=sync_days)
        notif_cutoff = now - timedelta(days=notif_months * 30)
        tickets_cutoff = now - timedelta(days=1)

        # Long deletes: this transaction may run past the app's statement timeout (M7).
        await allow_long_statements(session)
        # H4: phones whose cursor points into the purged changes must re-sync, so the floor is
        # raised in the same transaction as the delete.
        last_purged_id = await ArchiveRepository.last_sync_change_id_before(session, sync_cutoff)
        sync_purged = await ArchiveRepository.purge_expired_sync_changes(session, sync_cutoff)
        sync_floor = await SyncService.raise_sync_cursor_floor(session, last_purged_id)
        notif_purged = await ArchiveRepository.purge_expired_alerts(session, notif_cutoff)
        tickets_purged = await ArchiveRepository.purge_expired_stream_tickets(
            session, tickets_cutoff
        )

        if actor_id:
            await AuditService.log_action(
                session=session,
                action="RETENTION_PURGE_EXECUTED",
                entity_type="RetentionSchedule",
                entity_id="retention",
                diff={
                    "sync_changes_purged": sync_purged,
                    "sync_cursor_floor": sync_floor,
                    "notifications_purged": notif_purged,
                    "stream_tickets_purged": tickets_purged,
                    "sync_cutoff": sync_cutoff.isoformat(),
                    "notif_cutoff": notif_cutoff.isoformat(),
                    "tickets_cutoff": tickets_cutoff.isoformat(),
                },
                actor_user_id=actor_id,
                reason="Routine retention policy schedule execution",
            )

        await session.commit()
        return RetentionPurgeResult(
            sync_changes_purged=sync_purged,
            notification_logs_purged=notif_purged,
            stream_tickets_purged=tickets_purged,
            completed_at=datetime.now(UTC),
        )

    @staticmethod
    async def anonymise_expired_employees(
        session: AsyncSession,
        older_than_years: int = 2,
        employee_ids: list[UUID] | None = None,
        actor_id: UUID | None = None,
    ) -> AnonymisationResult:
        """Anonymise workers whose employment terminated > 2 years ago (UAE labour claim expiry)."""
        cutoff_date = site_today() - timedelta(days=older_than_years * 365)

        if employee_ids:
            stmt = select(Employee).where(
                Employee.id.in_(employee_ids),
                Employee.anonymised_at.is_(None),
            )
            res = await session.execute(stmt)
            employees = list(res.scalars().all())
        else:
            employees = await ArchiveRepository.get_terminations_for_anonymisation(
                session, cutoff_date
            )

        anonymised_ids: list[UUID] = []
        for emp in employees:
            await ArchiveRepository.anonymise_employee(session, emp)
            anonymised_ids.append(emp.id)

        if actor_id and anonymised_ids:
            await AuditService.log_action(
                session=session,
                action="EMPLOYEES_ANONYMISED",
                entity_type="Employee",
                entity_id="bulk",
                diff={
                    "count": len(anonymised_ids),
                    "anonymised_ids": [str(i) for i in anonymised_ids],
                },
                actor_user_id=actor_id,
                reason=f"Anonymised terminated employees older than {older_than_years} years per retention policy",
            )

        await session.commit()
        return AnonymisationResult(
            anonymised_employees_count=len(anonymised_ids),
            anonymised_employee_ids=anonymised_ids,
            completed_at=datetime.now(UTC),
        )
