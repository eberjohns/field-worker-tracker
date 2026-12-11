"""Country moves (DEC-86): a worker's country is effective-dated.

- ``pending_profile_changes`` accepts ``COUNTRY``: a move dated the 1st of a later month waits
  there until the daily job applies it, like a grade or driver change (DEC-68).
- ``employee_attribute_history`` gets an index on (employee, attribute, date): every day before a
  move is read with the country the worker had then (``fw.modules.org.country_history``).

Downgrade: nothing is deleted. The old constraint comes back ``NOT VALID``, so COUNTRY rows
already in ``pending_profile_changes`` (applied, cancelled or pending) stay and only new ones are
refused; a COUNTRY change still pending then fails when the older code's daily job reaches it.

Revision ID: 0041_country_moves
Revises: 0040_session_family_audit_guard
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0041_country_moves"
down_revision: str | None = "0040_session_family_audit_guard"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_pending_profile_changes_attribute", "pending_profile_changes", type_="check"
    )
    op.create_check_constraint(
        "ck_pending_profile_changes_attribute",
        "pending_profile_changes",
        "attribute_name IN ('GRADE_CODE', 'STAFF_GRADE_DESCRIPTION', 'IS_DRIVER', 'COUNTRY')",
    )
    op.create_index(
        "ix_employee_attribute_history_lookup",
        "employee_attribute_history",
        ["employee_id", "attribute_name", "effective_from"],
    )


def downgrade() -> None:
    op.drop_index("ix_employee_attribute_history_lookup", table_name="employee_attribute_history")
    op.drop_constraint(
        "ck_pending_profile_changes_attribute", "pending_profile_changes", type_="check"
    )
    op.execute(
        "ALTER TABLE pending_profile_changes ADD CONSTRAINT ck_pending_profile_changes_attribute "
        "CHECK (attribute_name IN ('GRADE_CODE', 'STAFF_GRADE_DESCRIPTION', 'IS_DRIVER')) "
        "NOT VALID"
    )
