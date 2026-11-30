"""Scheduled job runs: the shared state of the timed jobs (scheduler on single-process hosting).

Adds ``scheduled_job_runs`` (one row per job name): when it last started, succeeded or failed,
the last site-local day a day-based job processed, and the last result. The scheduler reads it
to catch up on missed days after a restart or an idle period. Additive only.

Revision ID: 0032_scheduled_job_runs
Revises: 0031_holiday_tentative
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0032_scheduled_job_runs"
down_revision: str | None = "0031_holiday_tentative"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scheduled_job_runs",
        sa.Column("job_name", sa.String(length=100), nullable=False),
        sa.Column("last_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_covered_date", sa.Date(), nullable=True),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("success_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.PrimaryKeyConstraint("job_name"),
    )


def downgrade() -> None:
    op.drop_table("scheduled_job_runs")
