"""Indexes for the yearly purge (PERF-1, pre-pilot audit).

Five foreign keys point at ``mobile_event_logs.event_id`` with no index on the referencing side:
``site_visits`` entry and exit, ``tracking_gaps`` disabled and enabled, and
``employee_last_position.last_event_id``. Every event the purge deletes made Postgres scan the
three tables five times, so a year could never be deleted at real size (measured: 2 days,
61 k events, 702 s). With these indexes each check is an index lookup.

Built ``CONCURRENTLY`` outside the migration's transaction, so the tables stay writable while
the phones keep sending events. ``IF NOT EXISTS`` makes a re-run after an interrupted build safe
only if the index is valid; an interrupted concurrent build leaves an INVALID index, which
``downgrade`` (or ``DROP INDEX``) removes before running the upgrade again.

Downgrade: drops the five indexes, concurrently.

Revision ID: 0047_purge_indexes
Revises: 0046_testing_locations
Create Date: 2027-01-02
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0047_purge_indexes"
down_revision: str | None = "0046_testing_locations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_site_visits_entry_event_id", "site_visits", "entry_event_id"),
    ("ix_site_visits_exit_event_id", "site_visits", "exit_event_id"),
    ("ix_tracking_gaps_disabled_event_id", "tracking_gaps", "disabled_event_id"),
    ("ix_tracking_gaps_enabled_event_id", "tracking_gaps", "enabled_event_id"),
    ("ix_employee_last_position_last_event_id", "employee_last_position", "last_event_id"),
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for name, table, column in _INDEXES:
            op.create_index(
                name,
                table,
                [column],
                postgresql_concurrently=True,
                if_not_exists=True,
            )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name, table, _column in _INDEXES:
            op.drop_index(name, table_name=table, postgresql_concurrently=True, if_exists=True)
