"""Per-account temporary passwords replace the company default password (owner, 2 Dec 2026).

- ``users.awaiting_first_password``: an account made in bulk (import, crew) that has no usable
  password until an Admin downloads the first-password hand-out. Existing accounts: false.
- The retired settings ``default_password`` and ``mobile_default_password`` are deleted, every
  version. Nothing reads them any more: resets and new accounts get their own temporary password.
  Accounts that still have the old default as their password keep it until they change it or it
  expires (``default_password_max_days``); the migration doesn't touch any password.

Audits only the number of setting rows removed, never a value.
Downgrade drops the column; the deleted setting values can't be restored.

Revision ID: 0035_temporary_passwords
Revises: 0034_scrub_default_password
Create Date: 2026-12-02
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035_temporary_passwords"
down_revision: str | None = "0034_scrub_default_password"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RETIRED_KEYS = ("default_password", "mobile_default_password")


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "awaiting_first_password",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    conn = op.get_bind()
    removed = conn.execute(
        sa.text("DELETE FROM company_setting_values WHERE setting_key = ANY(:keys)"),
        {"keys": list(RETIRED_KEYS)},
    ).rowcount
    print(f"0035 temporary passwords: {removed} retired setting row(s) removed")
    if removed:
        conn.execute(
            sa.text(
                "INSERT INTO audit_logs (actor_role, action, entity_type, entity_id, diff, reason, "
                "created_at) VALUES ('SYSTEM', 'SETTING_RETIRED', 'company_setting', "
                "'default_password', CAST(:diff AS jsonb), "
                "'Company default password retired: per-account temporary passwords', now())"
            ),
            {"diff": json.dumps({"keys": list(RETIRED_KEYS), "rows_removed": removed})},
        )


def downgrade() -> None:
    op.drop_column("users", "awaiting_first_password")
