"""Who may read which company setting (audit 2026-12-01, C1 and H2; owner 2 Dec 2026).

- The company default password was retired on 2 Dec 2026 (per-account temporary passwords,
  migration 0035). Its keys can't be set any more; any copy left in old audit entries or import
  rows is still shown masked.
- Pay and cost settings (doc 16 §2.1: overtime rates and divisors, HR overhead, provisions,
  gratuity and leave-salary bases) are Admin-only to read as well as to write.
"""

from typing import Any, Final

MASK: Final[str] = "********"

# Retired settings: refused by the settings API, skipped by imports (owner, 2 Dec 2026).
RETIRED_SETTING_KEYS: Final[frozenset[str]] = frozenset(
    {"default_password", "mobile_default_password"}
)

# Kept as setting rows by the server itself, never shown or set in Settings: the sync
# compaction floor, raised by the retention purge (audit 2026-12-01 H4).
INTERNAL_SETTING_KEYS: Final[frozenset[str]] = frozenset({"sync_cursor_floor"})

# Never shown in plain text (old audit entries, import rows).
SECRET_SETTING_KEYS: Final[frozenset[str]] = RETIRED_SETTING_KEYS

PAY_SETTING_KEYS: Final[frozenset[str]] = frozenset(
    {
        "standard_ot_divisor_hours",
        "ot1_multiplier",
        "ot2_multiplier",
        "hr_overhead_rate",
        "provision_visa",
        "provision_air_ticket",
        "provision_uniform",
        "provision_accommodation",
        "provision_medical",
        "gratuity_days_per_year",
        "leave_salary_divisor",
        "paid_leave_types",  # DEC-78
    }
)


def is_admin_only_setting(key: str) -> bool:
    return key in SECRET_SETTING_KEYS or key in PAY_SETTING_KEYS


def can_read_setting(key: str, role: str | None) -> bool:
    return (role or "").upper() == "ADMIN" or not is_admin_only_setting(key)


def shown_setting_value(key: str, value: Any) -> Any:
    """The value an API may return for ``key``: secrets are always masked."""
    return MASK if key in SECRET_SETTING_KEYS else value


def mask_setting_diff(diff: dict[str, Any] | None) -> dict[str, Any] | None:
    """An audit diff or import diff with any secret setting value masked.

    Handles the shapes the code writes: ``{"key": k, "value": v}`` (UPDATE_SETTING) and
    ``{"value": {"old": .., "new": ..}}`` with the key given separately (import rows).
    """
    if not diff or diff.get("key") not in SECRET_SETTING_KEYS:
        return diff
    return mask_value_fields(diff)


def mask_value_fields(diff: dict[str, Any]) -> dict[str, Any]:
    out = dict(diff)
    if "value" in out:
        v = out["value"]
        out["value"] = {k: MASK for k in v} if isinstance(v, dict) else MASK
    return out


def is_secret_import_row(sheet: str, natural_key: str, normalized: dict[str, Any]) -> bool:
    """A Company_Settings import row that carries a (retired) default password."""
    if sheet != "Company_Settings":
        return False
    raw = normalized.get("setting_key")
    key = raw.get("value") if isinstance(raw, dict) else raw
    return key in SECRET_SETTING_KEYS or natural_key.split(":", 1)[0] in SECRET_SETTING_KEYS


def masked_import_payload(
    normalized: dict[str, Any], raw_row: dict[str, Any], diff: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The stored parts of a secret Company_Settings import row with the value masked."""
    norm = dict(normalized)
    if isinstance(norm.get("value"), dict):
        norm["value"] = {**norm["value"], "value": MASK}
    elif "value" in norm:
        norm["value"] = MASK
    raw = {k: (MASK if str(k).strip().lower() == "value" else v) for k, v in raw_row.items()}
    return norm, raw, mask_value_fields(diff)
