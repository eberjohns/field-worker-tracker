"""Designation roles (owner, 2 Jan 2027; client feedback 22 Dec 2026).

``lookup_values.roles``: the roles a designation (``staff_grade_description``) fits; the
new-employee Trade / Designation dropdown lists it only for them, and the API and the import refuse
other combinations. Null or empty: every role. The seed designations get the owner's defaults,
matched ignoring case and spaces; any other designation fits every role until the Admin sets it in
Settings > Managed Lists.

Downgrade: drops the column and its check; the roles are lost.

Revision ID: 0043_designation_roles
Revises: 0042_designation_grade_level
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0043_designation_roles"
down_revision: str | None = "0042_designation_grade_level"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Owner, 2 Jan 2027. A copy: migrations don't import application code.
_ROLES: dict[str, list[str]] = {
    "Gardener Helper": ["WORKER"],
    "Gardener Expert": ["WORKER"],
    "Gardener - Hand Watering": ["WORKER"],
    "Team Leader": ["WORKER"],
    "Irrigation Technician": ["WORKER"],
    "Palm Tree Technician": ["WORKER"],
    "Foreman With DL": ["WORKER", "SUPERVISOR"],
    "Foreman Without DL": ["WORKER", "SUPERVISOR"],
    "Supervisor": ["SUPERVISOR"],
    "Superintendent": ["SUPERINTENDENT"],
    "Irrigation Engineer": ["ENGINEER"],
    "Landscaping Engineer": ["ENGINEER"],
    "HSE Engineer": ["ENGINEER"],
    "Commercial - QS": ["ENGINEER"],
    "Project Manager": ["ENGINEER"],
    "Admin": ["ENGINEER"],
}


def upgrade() -> None:
    op.add_column(
        "lookup_values",
        sa.Column("roles", postgresql.ARRAY(sa.String(length=20)), nullable=True),
    )
    op.create_check_constraint(
        "ck_lookup_values_roles",
        "lookup_values",
        "roles IS NULL OR (list_key = 'staff_grade_description' AND roles <@ "
        "ARRAY['WORKER', 'SUPERVISOR', 'SUPERINTENDENT', 'ENGINEER']::varchar[])",
    )
    bind = op.get_bind()
    for value, roles in _ROLES.items():
        bind.execute(
            sa.text(
                "UPDATE lookup_values SET roles = :roles WHERE list_key = "
                "'staff_grade_description' AND value_key = :key AND roles IS NULL"
            ).bindparams(sa.bindparam("roles", type_=postgresql.ARRAY(sa.String(length=20)))),
            {"roles": roles, "key": "".join(value.split()).lower()},
        )


def downgrade() -> None:
    op.drop_constraint("ck_lookup_values_roles", "lookup_values", type_="check")
    op.drop_column("lookup_values", "roles")
