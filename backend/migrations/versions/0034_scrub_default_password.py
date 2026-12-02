"""Scrub stored copies of the company default password (audit 2026-12-01 C1; owner, 2 Dec 2026).

Replaces the default password with ``********`` wherever a copy was kept outside the setting
that is in force:

- ``audit_logs``: setting-change entries for ``default_password`` / ``mobile_default_password``,
  and any other entry whose diff holds one of the default passwords as a JSON string;
- ``import_rows``: Company_Settings rows for those keys (normalized value, raw cell, diff) in
  every batch. A preview not yet committed then can't be committed (``IMPORT_PREVIEW_EXPIRED``:
  upload the workbook again);
- ``company_setting_values``: earlier versions of those keys that a later version has replaced
  (on or before today). The version in force, and any future-dated one, keep their value: new
  accounts and resets need it.

The defaults compared are every stored version of those keys plus the built-in ``ChangeMe123!``.
Idempotent (a second run changes nothing). Prints and audits only counts, never a value.
Downgrade does nothing: the scrubbed values can't be restored.

Revision ID: 0034_scrub_default_password
Revises: 0033_time_rule_levels
Create Date: 2026-12-02
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0034_scrub_default_password"
down_revision: str | None = "0033_time_rule_levels"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MASK = "********"
KEYS = ("default_password", "mobile_default_password")
BUILT_IN_DEFAULT = "ChangeMe123!"


def _text(value: Any) -> str | None:
    v = value.get("value") if isinstance(value, dict) else value
    text = str(v).strip() if v is not None else ""
    return text or None


def _mask_value_fields(diff: dict[str, Any]) -> dict[str, Any]:
    out = dict(diff)
    if "value" in out:
        v = out["value"]
        out["value"] = {k: MASK for k in v} if isinstance(v, dict) else MASK
    return out


def _like_escape(text: str) -> str:
    """Escape LIKE wildcards (the default escape character is a backslash)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _replace_tokens(doc: Any, secrets: set[str]) -> Any:
    """``doc`` with every string equal to a secret replaced by the mask (recursively)."""
    if isinstance(doc, str):
        return MASK if doc in secrets or doc.strip() in secrets else doc
    if isinstance(doc, list):
        return [_replace_tokens(v, secrets) for v in doc]
    if isinstance(doc, dict):
        return {k: _replace_tokens(v, secrets) for k, v in doc.items()}
    return doc


def _key_of(normalized: dict[str, Any], natural_key: str) -> str | None:
    raw = normalized.get("setting_key")
    key = raw.get("value") if isinstance(raw, dict) else raw
    if key in KEYS:
        return str(key)
    head = natural_key.split(":", 1)[0]
    return head if head in KEYS else None


def upgrade() -> None:
    conn = op.get_bind()
    keys = list(KEYS)

    # Every default password ever stored (kept in memory only), plus the built-in one.
    secrets = {BUILT_IN_DEFAULT}
    for (value,) in conn.execute(
        sa.text("SELECT value FROM company_setting_values WHERE setting_key = ANY(:keys)"),
        {"keys": keys},
    ):
        if (t := _text(value)) and t != MASK:
            secrets.add(t)

    # 1. Audit entries.
    audit_count = 0
    # Only entries that can hold one: setting changes, or a diff containing a secret string.
    patterns = [f"%{_like_escape(json.dumps(t, ensure_ascii=False))}%" for t in secrets]
    rows = conn.execute(
        sa.text(
            "SELECT id, entity_type, entity_id, diff FROM audit_logs WHERE diff IS NOT NULL "
            "AND (entity_type = 'company_setting' OR CAST(diff AS text) LIKE ANY(:patterns))"
        ),
        {"patterns": patterns},
    ).all()
    for row_id, entity_type, entity_id, diff in rows:
        if not isinstance(diff, dict):
            continue
        new = diff
        if entity_type == "company_setting" and (
            new.get("key") in KEYS or str(entity_id or "").split(":", 1)[0] in KEYS
        ):
            new = _mask_value_fields(new)
        new = _replace_tokens(new, secrets)
        if new != diff:
            conn.execute(
                sa.text("UPDATE audit_logs SET diff = CAST(:diff AS jsonb) WHERE id = :id"),
                {"id": row_id, "diff": json.dumps(new)},
            )
            audit_count += 1

    # 2. Import rows (Company_Settings rows for the password keys).
    import_count = 0
    rows = conn.execute(
        sa.text(
            "SELECT id, natural_key, normalized, raw_row, diff FROM import_rows "
            "WHERE sheet = 'Company_Settings'"
        )
    ).all()
    for row_id, natural_key, normalized, raw_row, diff in rows:
        normalized, raw_row, diff = normalized or {}, raw_row or {}, diff or {}
        if not _key_of(normalized, natural_key or ""):
            continue
        norm = dict(normalized)
        if isinstance(norm.get("value"), dict):
            norm["value"] = {**norm["value"], "value": MASK}
        elif "value" in norm:
            norm["value"] = MASK
        raw = {k: (MASK if str(k).strip().lower() == "value" else v) for k, v in raw_row.items()}
        new_diff = _mask_value_fields(diff)
        if (norm, raw, new_diff) != (normalized, raw_row, diff):
            conn.execute(
                sa.text(
                    "UPDATE import_rows SET normalized = CAST(:n AS jsonb), "
                    "raw_row = CAST(:r AS jsonb), diff = CAST(:d AS jsonb) WHERE id = :id"
                ),
                {
                    "id": row_id,
                    "n": json.dumps(norm, default=str),
                    "r": json.dumps(raw, default=str),
                    "d": json.dumps(new_diff, default=str),
                },
            )
            import_count += 1

    # 3. Earlier setting versions replaced by a later one in force (or past).
    setting_count = conn.execute(
        sa.text(
            "UPDATE company_setting_values AS old SET value = CAST(:mask AS jsonb) "
            "WHERE old.setting_key = ANY(:keys) AND old.value <> CAST(:mask AS jsonb) "
            "AND EXISTS (SELECT 1 FROM company_setting_values AS newer "
            "  WHERE newer.setting_key = old.setting_key "
            "  AND newer.country IS NOT DISTINCT FROM old.country "
            "  AND newer.effective_from > old.effective_from "
            "  AND newer.effective_from <= CURRENT_DATE)"
        ),
        {"keys": keys, "mask": json.dumps(MASK)},
    ).rowcount

    counts = {
        "audit_logs": audit_count,
        "import_rows": import_count,
        "company_setting_values": setting_count,
    }
    print(f"0034 scrub default password: {counts}")
    if any(counts.values()):
        conn.execute(
            sa.text(
                "INSERT INTO audit_logs (actor_role, action, entity_type, entity_id, diff, reason, "
                "created_at) VALUES ('SYSTEM', 'SECRET_SCRUBBED', 'company_setting', "
                "'default_password', CAST(:diff AS jsonb), "
                "'Stored copies of the default password masked (audit 2026-12-01 C1)', now())"
            ),
            {"diff": json.dumps(counts)},
        )


def downgrade() -> None:
    """Nothing to undo: the scrubbed values are gone by design."""
