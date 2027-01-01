"""Explanation limits (owner, 2 Jan 2027; client feedback 22 Dec 2026).

The client: "Require supervisors to provide explanations whenever planned and actual working
hours, start time, end time or break duration vary beyond permitted limits." Seeds four global
company settings, 15 minutes each, effective 1 Jan 2026: ``explanation_limit_worked_minutes``,
``explanation_limit_start_minutes``, ``explanation_limit_end_minutes`` and
``explanation_limit_break_minutes``. A country gets its own limit by adding a value for it in
Settings. Additive only; a key that already has a global value is left alone.

Revision ID: 0044_explanation_limits
Revises: 0043_designation_roles
Create Date: 2027-01-03
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0044_explanation_limits"
down_revision: str | None = "0043_designation_roles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KEYS = (
    "explanation_limit_worked_minutes",
    "explanation_limit_start_minutes",
    "explanation_limit_end_minutes",
    "explanation_limit_break_minutes",
)


def upgrade() -> None:
    conn = op.get_bind()
    for key in _KEYS:
        exists = conn.execute(
            sa.text(
                "SELECT 1 FROM company_setting_values WHERE setting_key = :k AND country IS NULL"
            ),
            {"k": key},
        ).first()
        if exists:
            continue
        conn.execute(
            sa.text(
                "INSERT INTO company_setting_values "
                "(id, setting_key, country, value, unit, effective_from, created_at) "
                "VALUES (:id, :k, NULL, CAST(:v AS JSONB), 'min', :f, :c)"
            ),
            {
                "id": uuid.uuid4(),
                "k": key,
                "v": json.dumps(15),
                "f": date(2026, 1, 1),
                "c": datetime.now(UTC),
            },
        )


def downgrade() -> None:
    conn = op.get_bind()
    for key in _KEYS:
        conn.execute(
            sa.text("DELETE FROM company_setting_values WHERE setting_key = :k"), {"k": key}
        )
