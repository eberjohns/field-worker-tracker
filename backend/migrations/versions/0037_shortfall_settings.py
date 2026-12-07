"""Shortfall deduction settings (DEC-75, pending client confirmation).

Seeds two global company settings, effective 1 Jan 2026, so payroll drafts read them:
``shortfall_grace_applies`` (true: a day's shortfall within the grace is not deducted) and
``shortfall_rounding_minutes`` (15: only whole blocks count, rounded down). Additive only.

Revision ID: 0037_shortfall_settings
Revises: 0036_company_default_password
Create Date: 2026-12-07
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0037_shortfall_settings"
down_revision: str | None = "0036_company_default_password"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SETTINGS = [
    ("shortfall_grace_applies", True, None),
    ("shortfall_rounding_minutes", 15, "min"),
]


def upgrade() -> None:
    conn = op.get_bind()
    for key, value, unit in SETTINGS:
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
                "VALUES (:id, :k, NULL, CAST(:v AS JSONB), :u, :f, :c)"
            ),
            {
                "id": uuid.uuid4(),
                "k": key,
                "v": json.dumps(value),
                "u": unit,
                "f": date(2026, 1, 1),
                "c": datetime.now(UTC),
            },
        )


def downgrade() -> None:
    op.execute(
        "DELETE FROM company_setting_values WHERE setting_key IN "
        "('shortfall_grace_applies', 'shortfall_rounding_minutes')"
    )
