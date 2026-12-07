"""The company default password is back, stored as a hash only (owner, 7 Dec 2026).

Replaces DEC-72's per-account temporary passwords. ``company_default_password`` holds one row
(id 1): the hash of the password the Admin sets in Settings. Accounts still on it
(``users.awaiting_first_password``) get that hash when it's set. No data changes here: accounts
already waiting keep their unusable hash until the Admin sets the default.

Revision ID: 0036_company_default_password
Revises: 0035_temporary_passwords
Create Date: 2026-12-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0036_company_default_password"
down_revision: str | None = "0035_temporary_passwords"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "company_default_password",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("credential_hash", sa.String(length=255), nullable=False),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("set_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_company_default_password_single"),
        sa.ForeignKeyConstraint(["set_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("company_default_password")
