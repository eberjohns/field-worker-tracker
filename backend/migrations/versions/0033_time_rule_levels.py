"""Time rule levels (DEC-71, owner 2 Dec 2026): Worksites rules; no TEAM scope, no applies_to.

- Adds ``time_rule_worksites`` (the sites of a WORKSITES rule).
- Each active TEAM rule becomes one EMPLOYEE rule per person with an active reporting line to
  the rule's manager, the people the old resolver applied it to, with the same name, dates and
  fields. The TEAM rule is kept, deactivated, as history.
- Each active Company rule limited to outdoor (or indoor) sites becomes a WORKSITES rule covering
  every worksite of job kind A and C (or B) in the rule's country. An Employee or Drivers rule
  with that limit keeps its scope and loses the limit.
- Drops ``time_rules.applies_to``. Scope types are now COMPANY, WORKSITES, DRIVERS and EMPLOYEE;
  TEAM is allowed only on inactive rows (history).

Every change is written to ``audit_logs`` (action ``TIME_RULE_MIGRATED``) and printed.

Revision ID: 0033_time_rule_levels
Revises: 0032_scheduled_job_runs
Create Date: 2026-12-02
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0033_time_rule_levels"
down_revision: str | None = "0032_scheduled_job_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COPY_COLUMNS = (
    "name, country, start_date, end_date, accommodation_start, first_site_start, break_minutes, "
    "last_site_end, accommodation_end, standard_hours_change_minutes, notes, created_by_user_id"
)


def _audit(conn: sa.engine.Connection, rule_id: object, diff: dict) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO audit_logs (actor_role, action, entity_type, entity_id, diff, reason, "
            "created_at) VALUES ('SYSTEM', 'TIME_RULE_MIGRATED', 'time_rule', :id, "
            "CAST(:diff AS jsonb), 'Time rule levels (DEC-71)', now())"
        ),
        {"id": str(rule_id), "diff": json.dumps(diff, default=str)},
    )


def upgrade() -> None:
    op.create_table(
        "time_rule_worksites",
        sa.Column(
            "time_rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("time_rules.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "worksite_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("worksites.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
    )
    op.create_index("ix_time_rule_worksites_worksite", "time_rule_worksites", ["worksite_id"])
    op.drop_constraint("ck_time_rules_scope_type", "time_rules", type_="check")

    conn = op.get_bind()

    # 1. TEAM rules -> one EMPLOYEE rule per person the rule applied to.
    teams = conn.execute(
        sa.text(
            "SELECT id, name, scope_employee_id FROM time_rules "
            "WHERE scope_type = 'TEAM' AND is_active ORDER BY name"
        )
    ).all()
    for rule_id, name, manager_id in teams:
        people = [
            r[0]
            for r in conn.execute(
                sa.text(
                    "SELECT DISTINCT l.employee_id FROM employee_reporting_lines l "
                    "JOIN employees e ON e.id = l.employee_id "
                    "WHERE l.manager_id = :m AND l.is_active ORDER BY l.employee_id"
                ),
                {"m": manager_id},
            ).all()
        ]
        new_ids = []
        for person in people:
            new_id = uuid.uuid4()
            conn.execute(
                sa.text(
                    f"INSERT INTO time_rules (id, scope_type, scope_employee_id, applies_to, "
                    f"is_active, version, created_at, updated_at, {_COPY_COLUMNS}) "
                    f"SELECT :new_id, 'EMPLOYEE', :person, applies_to, true, 1, now(), now(), "
                    f"{_COPY_COLUMNS} FROM time_rules WHERE id = :id"
                ),
                {"new_id": new_id, "person": person, "id": rule_id},
            )
            new_ids.append(new_id)
        conn.execute(
            sa.text(
                "UPDATE time_rules SET is_active = false, version = version + 1, "
                "updated_at = now() WHERE id = :id"
            ),
            {"id": rule_id},
        )
        _audit(
            conn,
            rule_id,
            {"from": "TEAM", "to": "EMPLOYEE", "manager_id": manager_id, "new_rule_ids": new_ids},
        )
        print(
            f"[0033] TEAM rule '{name}' -> {len(new_ids)} employee rule(s); TEAM rule deactivated"
        )

    # 2. Outdoor-only / indoor-only.
    limited = conn.execute(
        sa.text(
            "SELECT id, name, scope_type, country, applies_to FROM time_rules "
            "WHERE is_active AND applies_to IN ('OUTDOOR_ONLY', 'INDOOR_ONLY') ORDER BY name"
        )
    ).all()
    for rule_id, name, scope, country, applies_to in limited:
        if scope != "COMPANY":
            _audit(conn, rule_id, {"applies_to_removed": applies_to, "scope_type": scope})
            print(f"[0033] {scope} rule '{name}': {applies_to} limit removed")
            continue
        kinds = ["A", "C"] if applies_to == "OUTDOOR_ONLY" else ["B"]
        sites = conn.execute(
            sa.text(
                "SELECT id, job_number FROM worksites WHERE substr(job_number, 3, 1) = ANY(:k) "
                "AND (CAST(:c AS varchar) IS NULL OR country = :c) ORDER BY job_number"
            ),
            {"k": kinds, "c": country},
        ).all()
        for site_id, _job in sites:
            conn.execute(
                sa.text(
                    "INSERT INTO time_rule_worksites (time_rule_id, worksite_id) VALUES (:r, :w)"
                ),
                {"r": rule_id, "w": site_id},
            )
        conn.execute(
            sa.text(
                "UPDATE time_rules SET scope_type = 'WORKSITES', version = version + 1, "
                "updated_at = now() WHERE id = :id"
            ),
            {"id": rule_id},
        )
        _audit(
            conn,
            rule_id,
            {
                "from": f"COMPANY {applies_to}",
                "to": "WORKSITES",
                "job_kinds": kinds,
                "job_numbers": [j for _s, j in sites],
            },
        )
        print(
            f"[0033] Company {applies_to} rule '{name}' -> Worksites rule for {len(sites)} "
            f"site(s) of kind {'/'.join(kinds)}"
        )

    op.drop_constraint("ck_time_rules_applies_to", "time_rules", type_="check")
    op.drop_column("time_rules", "applies_to")
    op.create_check_constraint(
        "ck_time_rules_scope_type",
        "time_rules",
        "scope_type IN ('COMPANY', 'WORKSITES', 'DRIVERS', 'EMPLOYEE') "
        "OR (scope_type = 'TEAM' AND NOT is_active)",
    )


def downgrade() -> None:
    """Best effort: WORKSITES rules become Company rules limited to the kind of their sites; the
    employee rules made from TEAM rules stay (the TEAM rules stay deactivated)."""
    op.drop_constraint("ck_time_rules_scope_type", "time_rules", type_="check")
    op.add_column(
        "time_rules",
        sa.Column("applies_to", sa.String(length=20), nullable=False, server_default="ALL"),
    )
    op.execute(
        "UPDATE time_rules t SET scope_type = 'COMPANY', applies_to = CASE WHEN EXISTS ("
        "SELECT 1 FROM time_rule_worksites l JOIN worksites w ON w.id = l.worksite_id "
        "WHERE l.time_rule_id = t.id AND substr(w.job_number, 3, 1) = 'B') "
        "THEN 'INDOOR_ONLY' ELSE 'OUTDOOR_ONLY' END WHERE scope_type = 'WORKSITES'"
    )
    op.create_check_constraint(
        "ck_time_rules_applies_to",
        "time_rules",
        "applies_to IN ('ALL', 'OUTDOOR_ONLY', 'INDOOR_ONLY')",
    )
    op.create_check_constraint(
        "ck_time_rules_scope_type",
        "time_rules",
        "scope_type IN ('COMPANY', 'TEAM', 'DRIVERS', 'EMPLOYEE')",
    )
    op.drop_index("ix_time_rule_worksites_worksite", table_name="time_rule_worksites")
    op.drop_table("time_rule_worksites")
