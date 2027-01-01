"""Countries in the database (Settings › Countries, owner brief; DEC-96).

Until now the countries were a fixed list in code (``fw.rules.countries``) and three check
constraints (``country IN ('AE', 'SA')``) on ``employees``, ``worksites`` and
``public_holidays``. This adds the ``countries`` table with the two countries as they were, and
replaces the three checks with foreign keys to it, so the Admin can add a country without a
release. The currency symbol starts as the currency code, so nothing shown changes.

Downgrade puts the checks back; it fails if a record uses a country added since.

Revision ID: 0045_countries
Revises: 0044_explanation_limits
Create Date: 2027-01-03
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0045_countries"
down_revision: str | None = "0044_explanation_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The list as it was in code (v1.107.0). Copied here so the migration never changes.
_SEED = (
    ("AE", "United Arab Emirates", "UAE", "AED", "Asia/Dubai", "SUNDAY", [51.0, 22.4, 56.6, 26.4]),
    (
        "SA",
        "Saudi Arabia",
        "Saudi Arabia",
        "SAR",
        "Asia/Riyadh",
        "FRIDAY",
        [34.4, 16.2, 55.8, 32.3],
    ),
)

# (table, old check, new foreign key)
_LINKS = (
    ("employees", "check_employees_country_valid", "fk_employees_country"),
    ("worksites", "ck_worksites_country_valid", "fk_worksites_country"),
    ("public_holidays", "ck_public_holidays_country", "fk_public_holidays_country"),
)


def upgrade() -> None:
    countries = op.create_table(
        "countries",
        sa.Column("code", sa.String(2), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("short_name", sa.String(50), nullable=False),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.Column("currency_symbol", sa.String(10), nullable=False),
        sa.Column("time_zone", sa.String(64), nullable=False),
        sa.Column("weekly_off_day", sa.String(15), nullable=False),
        sa.Column("map_bounds", postgresql.JSONB(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("code ~ '^[A-Z]{2}$'", name="ck_countries_code"),
        sa.CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="ck_countries_currency_code"),
        sa.CheckConstraint(
            "weekly_off_day IN ('MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', "
            "'SATURDAY', 'SUNDAY')",
            name="ck_countries_weekly_off_day",
        ),
    )
    now = datetime.now(UTC)
    op.bulk_insert(
        countries,
        [
            {
                "code": code,
                "name": name,
                "short_name": short,
                "currency_code": cur,
                "currency_symbol": cur,
                "time_zone": tz,
                "weekly_off_day": off,
                "map_bounds": bounds,
                "sort_order": i,
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            }
            for i, (code, name, short, cur, tz, off, bounds) in enumerate(_SEED)
        ],
    )
    for table, check, fk in _LINKS:
        op.drop_constraint(check, table, type_="check")
        op.create_foreign_key(fk, table, "countries", ["country"], ["code"], ondelete="RESTRICT")


def downgrade() -> None:
    for table, check, fk in _LINKS:
        op.drop_constraint(fk, table, type_="foreignkey")
        op.create_check_constraint(check, table, "country IN ('AE', 'SA')")
    op.drop_table("countries")
