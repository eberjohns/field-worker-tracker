from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Integer, event, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from fw.core.config import get_settings

settings = get_settings()

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=(settings.APP_ENV == "local" and settings.LOG_LEVEL == "DEBUG"),
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
)

# The longest one statement may run (audit 2026-12-01 M7, doc 14: 30 s for the app role), set
# on every new connection of this engine (API, worker, tools). A session-level SET, not a
# startup parameter, so it also works through a connection pooler.
STATEMENT_TIMEOUT_MS = max(0, settings.DB_STATEMENT_TIMEOUT_SECONDS) * 1000
LONG_STATEMENT_TIMEOUT = "15min"


if STATEMENT_TIMEOUT_MS:

    @event.listens_for(engine.sync_engine, "connect")
    def _set_statement_timeout(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.run_async(
            lambda conn: conn.execute(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}")
        )


async def allow_long_statements(session: AsyncSession) -> None:
    """Lift the statement timeout to 15 minutes for the rest of this transaction: the yearly
    archive and the retention purge delete in bulk."""
    if STATEMENT_TIMEOUT_MS:
        await session.execute(text(f"SET LOCAL statement_timeout = '{LONG_STATEMENT_TIMEOUT}'"))


async_session_factory = async_sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """The request's session: committed when the endpoint returns, rolled back on an error.

    Always use it as ``Depends(get_db, scope="function")``. FastAPI's default scope for a
    dependency with ``yield`` ends it *after* the response is sent, so the client was told 200
    before the commit: a request straight after a save could still read the old data (the
    E2E run of 22 Dec: a sign-in a second after an import), and a failed commit couldn't reach
    the client, which had already been told it worked. ``test_db_session_scope.py`` checks
    every route.
    """
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


class Base(DeclarativeBase):
    pass


class ModelBase(Base):
    """Abstract base model with standard UUID PK, timestamps, active flag, and version."""

    __abstract__ = True

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )
