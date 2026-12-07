"""Supervision cost allocation (DEC-77).

Adds ``job_cost_allocations.kind`` (DIRECT or SUPERVISION; existing rows are DIRECT) and
``job_cost_allocations.staff_type`` (the person's staff type when the draft was made, matched to
budget-only job lines). Additive only.

Revision ID: 0038_supervision_cost_allocation
Revises: 0037_shortfall_settings
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038_supervision_cost_allocation"
down_revision: str | None = "0037_shortfall_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "job_cost_allocations",
        sa.Column("kind", sa.String(length=20), nullable=False, server_default="DIRECT"),
    )
    op.add_column(
        "job_cost_allocations",
        sa.Column("staff_type", sa.String(length=100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("job_cost_allocations", "staff_type")
    op.drop_column("job_cost_allocations", "kind")
