"""Who may read which company setting (audit 2026-12-01, C1 and H2; owner 2 Dec 2026).

- The company default password is never returned by any API: Admin sees it masked (and can
  change it), every other role doesn't see the row at all.
- Pay and cost settings (doc 16 §2.1: overtime rates and divisors, HR overhead, provisions,
  gratuity and leave-salary bases) are Admin-only to read as well as to write.
"""

from typing import Any, Final

MASK: Final[str] = "********"

SECRET_SETTING_KEYS: Final[frozenset[str]] = frozenset({"default_password"})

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
