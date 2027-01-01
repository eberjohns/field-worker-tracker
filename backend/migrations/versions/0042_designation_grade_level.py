"""Designation grade levels (client feedback, 22 Dec 2026).

``lookup_values.grade_level``: a designation (``staff_grade_description``) can be mapped to a grade
level such as ``G3``; its grade dropdowns then offer that level and the adjacent ones. Nullable.

The seed designations get the levels the owner confirmed on 2 Jan 2027 (from the grade titles in
the salary revisions), matched ignoring case and spaces; any other designation offers every grade
until the Admin maps it in Settings > Managed Lists, where any level can be changed.

Downgrade: drops the column and its check; the mappings are lost.

Revision ID: 0042_designation_grade_level
Revises: 0041_country_moves
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Owner confirmation, 2 Jan 2027. A copy: migrations don't import application code.
_LEVELS: dict[str, str] = {
    "Gardener Helper": "G1",
    "Gardener - Hand Watering": "G1",
    "Gardener Expert": "G2",
    "Irrigation Technician": "G2",
    "Palm Tree Technician": "G2",
    "Team Leader": "G3",
    "Foreman Without DL": "G5",
    "Supervisor": "G5",
    "Foreman With DL": "G6",
    "Superintendent": "G7",
    "Admin": "G11",
    "Irrigation Engineer": "G16",
    "Landscaping Engineer": "G16",
    "HSE Engineer": "G16",
    "Commercial - QS": "G16",
    "Project Manager": "G20",
}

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
    bind = op.get_bind()
    for value, level in _LEVELS.items():
        bind.execute(
            sa.text(
                "UPDATE lookup_values SET grade_level = :level WHERE list_key = "
                "'staff_grade_description' AND value_key = :key AND grade_level IS NULL"
            ),
            {"level": level, "key": "".join(value.split()).lower()},
        )


def downgrade() -> None:
    op.drop_constraint("ck_lookup_values_grade_level", "lookup_values", type_="check")
    op.drop_column("lookup_values", "grade_level")
