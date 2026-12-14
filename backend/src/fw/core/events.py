from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import structlog

logger = structlog.get_logger(__name__)


@dataclass
class DomainEvent:
    event_id: UUID = field(default_factory=uuid4)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def event_name(self) -> str:
        return self.__class__.__name__


@dataclass
class ScheduledWorkChanged(DomainEvent):
    employee_ids: list[UUID] = field(default_factory=list)
    work_date: Any = None
    # When set, only these rows are synced to the phones (the roster materialiser adds one day a
    # night; re-sending every worker's whole window each time would flood sync_changes).
    scheduled_work_ids: list[UUID] | None = None


@dataclass
class ScheduledWorkRemoved(DomainEvent):
    """Scheduled work rows deleted outright (untouched template rows the plan no longer has).

    Each item is (employee_id, scheduled_work_id, version). Deleted rows cannot be read back, so
    the phones are told with a DELETE change instead of the usual CANCELLED status.
    """

    items: list[tuple[UUID, UUID, int]] = field(default_factory=list)


@dataclass
class HolidayChanged(DomainEvent):
    """Public holiday dates added, moved or removed (``dates``: every date whose holiday status
    changed). ``holiday_date`` is the older single-date form."""

    country: str = "AE"
    holiday_date: Any = None
    dates: list[Any] = field(default_factory=list)


@dataclass
class TimeRuleChanged(DomainEvent):
    """A time rule was created, edited, deactivated or imported. The fields are the rule's
    footprint: who it can apply to and when. An edit publishes the old footprint and the new one,
    so days the rule leaves are re-sent as well as days it now covers."""

    country: str | None = None  # None: every country
    scope_type: str = "COMPANY"
    scope_employee_id: UUID | None = None
    worksite_ids: list[UUID] | None = None  # WORKSITES rules
    start_date: Any = None
    end_date: Any = None  # None: open-ended


@dataclass
class ConsentPolicyPublished(DomainEvent):
    """A location notice version was published (MOB-3): phones get the new
    ``SETTINGS.location_policy_version`` and ask the worker to accept it."""

    version: int = 1
    language: str = "en"


@dataclass
class EmployeeProfileChanged(DomainEvent):
    employee_id: UUID | None = None


@dataclass
class EmployeeCountryChanged(DomainEvent):
    """A worker moved to another country (DEC-86): their day plans follow the new country."""

    employee_id: UUID | None = None


@dataclass
class WorksiteBoundaryChanged(DomainEvent):
    worksite_id: UUID | None = None


@dataclass
class AccommodationBoundaryChanged(DomainEvent):
    accommodation_id: UUID | None = None


@dataclass
class SyncChangesCommitted(DomainEvent):
    employee_id: UUID | None = None
    latest_cursor: int = 0
    priority: int = 0


@dataclass
class EventsIngested(DomainEvent):
    employee_id: UUID | None = None
    event_ids: list[UUID] = field(default_factory=list)
    affected_work_dates: list[Any] = field(default_factory=list)


@dataclass
class LocationDisabledRecorded(DomainEvent):
    employee_id: UUID | None = None
    captured_at: Any = None


@dataclass
class LocationEnabledRecorded(DomainEvent):
    employee_id: UUID | None = None
    captured_at: Any = None


@dataclass
class PayrollRunCreated(DomainEvent):
    payroll_run_id: UUID | None = None
    country: str = "AE"
    is_draft: bool = True
    actor_user_id: UUID | None = None


@dataclass
class PayrollRunApproved(DomainEvent):
    payroll_run_id: UUID | None = None
    country: str = "AE"
    actor_user_id: UUID | None = None


@dataclass
class WorkerConsentWithdrawn(DomainEvent):
    employee_id: UUID | None = None
    reason: str | None = None


@dataclass
class DeviceMismatchAttempted(DomainEvent):
    """A mobile login was refused because the account is bound to another phone (Batch 7)."""

    employee_id: UUID | None = None
    tally_id: str = ""
    employee_name: str = ""
    device_model: str | None = None
    platform: str | None = None
    app_version: str | None = None


SyncHandler = Callable[[Any, Any], Awaitable[None]]
PostCommitHandler = Callable[[Any], Awaitable[None]]


class EventBus:
    """In-process domain event bus.

    Supports synchronous handlers (executed within the caller's transaction/session)
    and asynchronous post-commit handlers (for debounced jobs, notifications, etc.).
    """

    def __init__(self) -> None:
        self._sync_handlers: dict[type[DomainEvent], list[SyncHandler]] = defaultdict(list)
        self._post_commit_handlers: dict[type[DomainEvent], list[PostCommitHandler]] = defaultdict(
            list
        )

    def subscribe_sync(self, event_type: type[DomainEvent], handler: SyncHandler) -> None:
        if handler not in self._sync_handlers[event_type]:
            self._sync_handlers[event_type].append(handler)

    def subscribe_post_commit(
        self, event_type: type[DomainEvent], handler: PostCommitHandler
    ) -> None:
        if handler not in self._post_commit_handlers[event_type]:
            self._post_commit_handlers[event_type].append(handler)

    async def publish(self, event: DomainEvent, session: Any = None) -> None:
        """Publish an event to all synchronous handlers."""
        handlers = self._sync_handlers.get(type(event), [])
        for handler in handlers:
            try:
                await handler(event, session)
            except Exception as e:
                logger.error(
                    "sync_event_handler_failed",
                    domain_event=event.event_name,
                    handler=handler.__name__,
                    error=str(e),
                )
                raise

    async def publish_post_commit(self, event: DomainEvent) -> None:
        """Publish an event to all post-commit handlers."""
        handlers = self._post_commit_handlers.get(type(event), [])
        for handler in handlers:
            try:
                await handler(event)
            except Exception as e:
                logger.error(
                    "post_commit_event_handler_failed",
                    domain_event=event.event_name,
                    handler=handler.__name__,
                    error=str(e),
                )


# Global singleton event bus
event_bus = EventBus()
