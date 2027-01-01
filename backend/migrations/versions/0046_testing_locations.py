"""Testing outside the countries (client feedback 22 Dec 2026; owner 3 Jan 2027).

The client asked for "a testing option for locations outside the UAE and Saudi Arabia". Seeds
the global company setting ``allow_outside_locations_for_testing`` = false, effective
1 Jan 2026. Turned on in Settings, My Location on the boundary editor works anywhere and a
boundary outside the country gets no warning. Additive only; an existing value is left alone.

Revision ID: 0046_testing_locations
Revises: 0045_countries
Create Date: 2027-01-03
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0046_testing_locations"
down_revision: str | None = "0045_countries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KEY = "allow_outside_locations_for_testing"


def upgrade() -> None:
    conn = op.get_bind()
    exists = conn.execute(
        sa.text("SELECT 1 FROM company_setting_values WHERE setting_key = :k AND country IS NULL"),
        {"k": _KEY},
    ).first()
    if exists:
        return
    conn.execute(
        sa.text(
            "INSERT INTO company_setting_values "
            "(id, setting_key, country, value, unit, effective_from, created_at) "
            "VALUES (:id, :k, NULL, CAST(:v AS JSONB), NULL, :f, :c)"
        ),
        {
            "id": uuid.uuid4(),
            "k": _KEY,
            "v": json.dumps(False),
            "f": date(2026, 1, 1),
            "c": datetime.now(UTC),
        },
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text("DELETE FROM company_setting_values WHERE setting_key = :k"), {"k": _KEY}
    )
