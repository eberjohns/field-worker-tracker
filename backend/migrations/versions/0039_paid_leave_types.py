"""Paid leave types setting (DEC-78, pending client confirmation, C6).

Seeds the global company setting ``paid_leave_types`` = ["ANNUAL", "SICK"], effective 1 Jan
2026, so payroll drafts read which leave types are paid instead of a fixed list in the code.
The same as before: annual and sick leave paid; emergency, unpaid and other leave deducted.
Additive only.

Revision ID: 0039_paid_leave_types
Revises: 0038_supervision_cost_allocation
Create Date: 2026-12-08
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0039_paid_leave_types"
down_revision: str | None = "0038_supervision_cost_allocation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    exists = conn.execute(
        sa.text(
            "SELECT 1 FROM company_setting_values "
            "WHERE setting_key = 'paid_leave_types' AND country IS NULL"
        )
    ).first()
    if exists:
        return
    conn.execute(
        sa.text(
            "INSERT INTO company_setting_values "
            "(id, setting_key, country, value, unit, effective_from, created_at) "
            "VALUES (:id, 'paid_leave_types', NULL, CAST(:v AS JSONB), 'list', :f, :c)"
        ),
        {
            "id": uuid.uuid4(),
            "v": json.dumps(["ANNUAL", "SICK"]),
            "f": date(2026, 1, 1),
            "c": datetime.now(UTC),
        },
    )


def downgrade() -> None:
    op.execute("DELETE FROM company_setting_values WHERE setting_key = 'paid_leave_types'")
