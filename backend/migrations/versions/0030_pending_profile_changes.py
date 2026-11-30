"""Future-dated profile changes (queue item, owner 25 Nov 2026).

Adds ``pending_profile_changes``: a grade code, staff type or driver change requested with a
future ``effective_from``, applied by the daily job on that date. One PENDING row per employee,
attribute and date (partial unique index). Additive only; no existing data changes.

Revision ID: 0030_pending_profile_changes
Revises: 0029_login_lockout
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_pending_profile_changes"
down_revision: str | None = "0029_login_lockout"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pending_profile_changes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("employee_id", sa.UUID(), nullable=False),
        sa.Column("attribute_name", sa.String(length=50), nullable=False),
        sa.Column("new_value", sa.String(length=255), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("requested_by_user_id", sa.UUID(), nullable=False),
        sa.Column("actor_role", sa.String(length=30), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_user_id", sa.UUID(), nullable=True),
        sa.Column("failure_reason", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "attribute_name IN ('GRADE_CODE', 'STAFF_GRADE_DESCRIPTION', 'IS_DRIVER')",
            name="ck_pending_profile_changes_attribute",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPLIED', 'CANCELLED', 'FAILED')",
            name="ck_pending_profile_changes_status",
        ),
        sa.ForeignKeyConstraint(["cancelled_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_pending_profile_changes_due",
        "pending_profile_changes",
        ["status", "effective_from"],
        unique=False,
    )
    op.create_index(
        "ix_pending_profile_changes_employee",
        "pending_profile_changes",
        ["employee_id"],
        unique=False,
    )
    op.create_index(
        "uq_pending_profile_changes_pending",
        "pending_profile_changes",
        ["employee_id", "attribute_name", "effective_from"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_pending_profile_changes_pending",
        table_name="pending_profile_changes",
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.drop_index("ix_pending_profile_changes_employee", table_name="pending_profile_changes")
    op.drop_index("ix_pending_profile_changes_due", table_name="pending_profile_changes")
    op.drop_table("pending_profile_changes")
