"""Which roles fit a driver flag and a designation (owner, 2 Jan 2027; client feedback 22 Dec).

The client: "Restrict incompatible role and designation combinations by automatically disabling
irrelevant options. For example, when creating an Engineer or Admin profile, the 'Designated
Driver' option should be disabled." The owner's rules:

- **Designated Driver:** Workers, Supervisors and Superintendents only (never an Engineer; the
  Admin has no employee record).
- **Designations:** each designation lists the roles it fits (Settings > Managed Lists); a
  designation with no roles listed fits every role. The seed defaults are below.

Pure: no I/O.
"""

from collections.abc import Iterable, Mapping
from typing import Any

ROLES: tuple[str, ...] = ("WORKER", "SUPERVISOR", "SUPERINTENDENT", "ENGINEER")
DRIVER_ROLES: frozenset[str] = frozenset({"WORKER", "SUPERVISOR", "SUPERINTENDENT"})

DRIVER_NOT_FOR_ROLE = "DRIVER_NOT_FOR_ROLE"
DESIGNATION_NOT_FOR_ROLE = "DESIGNATION_NOT_FOR_ROLE"
INVALID_ROLE = "INVALID_ROLE"

_WORKER = ("WORKER",)
# Seed designations' roles (owner, 2 Jan 2027). Migration 0043 keeps its own copy.
SEED_DESIGNATION_ROLES: dict[str, tuple[str, ...]] = {
    "Gardener Helper": _WORKER,
    "Gardener Expert": _WORKER,
    "Gardener - Hand Watering": _WORKER,
    "Team Leader": _WORKER,
    "Irrigation Technician": _WORKER,
    "Palm Tree Technician": _WORKER,
    "Foreman With DL": ("WORKER", "SUPERVISOR"),
    "Foreman Without DL": ("WORKER", "SUPERVISOR"),
    "Supervisor": ("SUPERVISOR",),
    "Superintendent": ("SUPERINTENDENT",),
    "Irrigation Engineer": ("ENGINEER",),
    "Landscaping Engineer": ("ENGINEER",),
    "HSE Engineer": ("ENGINEER",),
    "Commercial - QS": ("ENGINEER",),
    "Project Manager": ("ENGINEER",),
    "Admin": ("ENGINEER",),
}


def _norm(role: str | None) -> str:
    return (role or "").strip().upper()


def can_be_driver(role: str | None) -> bool:
    return _norm(role) in DRIVER_ROLES


def clean_roles(roles: Iterable[str] | None) -> list[str]:
    """Roles in the fixed order, upper case, no repeats; raises ValueError for an unknown one."""
    wanted = {_norm(r) for r in roles or [] if _norm(r)}
    unknown = wanted - set(ROLES)
    if unknown:
        raise ValueError(", ".join(sorted(unknown)))
    return [r for r in ROLES if r in wanted]


def designation_fits(role: str | None, designation_roles: Iterable[str] | None) -> bool:
    """A designation fits a role when it lists it, or lists no roles at all."""
    listed = [_norm(r) for r in designation_roles or []]
    return not listed or _norm(role) in listed


def resulting_value(cell: Mapping[str, Any], current: Any, is_new: bool) -> tuple[Any, bool]:
    """An import cell's resulting value and whether it changes (a new row: always "changed").

    ``cell`` is the normalizer's ``{"action", "value"}``: only SET changes the value.
    """
    if cell.get("action") != "SET":
        return current, is_new
    return cell.get("value"), is_new or cell.get("value") != current


def role_label(role: str | None) -> str:
    return _norm(role).title() or "this role"
