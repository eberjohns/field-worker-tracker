"""Designation grade levels (client feedback, 22 Dec 2026).

``lookup_values.grade_level``: a designation (``staff_grade_description``) can be mapped to a grade
level such as ``G3``; its grade dropdowns then offer that level and the adjacent ones. Nullable,
nothing is backfilled: until the Admin maps a designation, it offers every grade, as before.

Downgrade: drops the column and its check; the mappings are lost.

Revision ID: 0042_designation_grade_level
Revises: 0041_country_moves
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0042_designation_grade_level"
down_revision: str | None = "0041_country_moves"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("lookup_values", sa.Column("grade_level", sa.String(length=10), nullable=True))
    op.create_check_constraint(
        "ck_lookup_values_grade_level",
        "lookup_values",
        "grade_level IS NULL OR (list_key = 'staff_grade_description' "
        "AND grade_level ~ '^G[0-9]{1,2}$')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_lookup_values_grade_level", "lookup_values", type_="check")
    op.drop_column("lookup_values", "grade_level")
