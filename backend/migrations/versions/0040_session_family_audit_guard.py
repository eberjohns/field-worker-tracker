"""Session families and an append-only guard on audit_logs (audit 2026-12-01 M7).

- ``user_sessions`` gets ``family_id``, ``family_started_at`` and ``client`` (``web`` or
  ``mobile``). A sign-in starts a family; every refresh carries it on. A rotated token used again
  revokes the whole family, and a family ends at its absolute limit (``SESSION_MAX_DAYS_WEB`` /
  ``SESSION_MAX_DAYS_MOBILE``). Existing sessions each become their own family, started now, so
  nobody is signed out by this migration. Worker accounts' sessions are ``mobile`` (workers can't
  use the web, audit H1); the rest ``web``.
- ``audit_logs`` refuses UPDATE, DELETE and TRUNCATE in the database, as ``mobile_event_logs``
  already does (migration 0010). The same administrative bypass applies:
  ``SET LOCAL fwt.bypass_immutability = 'on'`` (Clear Database, test clean-up).

Revision ID: 0040_session_family_audit_guard
Revises: 0039_paid_leave_types
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0040_session_family_audit_guard"
down_revision: str | None = "0039_paid_leave_types"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_sessions", sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(
        "user_sessions",
        sa.Column("family_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("user_sessions", sa.Column("client", sa.String(length=10), nullable=True))
    op.execute(
        """
        UPDATE user_sessions s
        SET family_id = s.id,
            family_started_at = now(),
            client = CASE WHEN u.role = 'WORKER' THEN 'mobile' ELSE 'web' END
        FROM users u
        WHERE u.id = s.user_id
        """
    )
    op.execute(
        "UPDATE user_sessions SET family_id = id, family_started_at = now(), client = 'web' "
        "WHERE family_id IS NULL"
    )
    op.alter_column("user_sessions", "family_id", nullable=False)
    op.alter_column("user_sessions", "family_started_at", nullable=False)
    op.alter_column("user_sessions", "client", nullable=False)
    op.create_index("ix_user_sessions_family_id", "user_sessions", ["family_id"])

    op.execute(
        """
        CREATE OR REPLACE FUNCTION trg_audit_logs_append_only()
        RETURNS TRIGGER AS $$
        BEGIN
            IF current_setting('fwt.bypass_immutability', true) = 'on' THEN
                RETURN COALESCE(NEW, OLD);
            END IF;
            RAISE EXCEPTION 'audit_logs is append-only: % is not allowed', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_append_only
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION trg_audit_logs_append_only();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_no_truncate
        BEFORE TRUNCATE ON audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION trg_audit_logs_append_only();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS trg_audit_logs_append_only()")
    op.drop_index("ix_user_sessions_family_id", table_name="user_sessions")
    op.drop_column("user_sessions", "client")
    op.drop_column("user_sessions", "family_started_at")
    op.drop_column("user_sessions", "family_id")
