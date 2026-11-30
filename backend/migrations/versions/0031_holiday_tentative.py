"""Public holidays: "subject to moon sighting" flag (Batch 10 C).

Adds ``public_holidays.is_tentative`` (boolean, not null, default false). Display only: the date
may still move. Existing rows get false. Additive only.

Revision ID: 0031_holiday_tentative
Revises: 0030_pending_profile_changes
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_holiday_tentative"
down_revision: str | None = "0030_pending_profile_changes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "public_holidays",
        sa.Column("is_tentative", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("public_holidays", "is_tentative")
