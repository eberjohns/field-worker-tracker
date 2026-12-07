"""Pure business logic for Leave Management (Doc 04 Section 9, D2, BR-SC-05, DEC-46).

Pure functions without database or HTTP dependencies:
- Leave date and notice validation
- Overlap detection
- Working days vs calendar days leave calculation
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from fw.rules.scheduling.markers import normalize_day_name


class LeaveType(StrEnum):
    """Supported leave types."""

    ANNUAL = "ANNUAL"
    SICK = "SICK"
    UNPAID = "UNPAID"
    EMERGENCY = "EMERGENCY"
    OTHER = "OTHER"


class LeaveStatus(StrEnum):
    """Lifecycle status of a leave request."""

    REQUESTED = "REQUESTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class LeaveRecord:
    """Read-only view of a leave request for rule calculations."""

    id: uuid.UUID
    employee_id: uuid.UUID
    leave_type: str
    from_date: date
    to_date: date
    status: str


URGENT_LEAVE_TYPES = frozenset({LeaveType.EMERGENCY.value, LeaveType.SICK.value})

# Which leave types payroll pays (DEC-78, pending client confirmation, C6): the company setting
# ``paid_leave_types`` (a list); these are its defaults. Any type not in the list is unpaid: its
# hours are deducted as missed hours.
DEFAULT_PAID_LEAVE_TYPES: tuple[str, ...] = (LeaveType.ANNUAL.value, LeaveType.SICK.value)


def normalize_paid_leave_types(value: object) -> list[str]:
    """The ``paid_leave_types`` setting as a clean list: upper case, known types only, each once,
    in the order of ``LeaveType``. Takes a list, a JSON list or comma-separated text (an import
    cell). Raises ValueError for anything else, naming the unknown types."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("[") and text.endswith("]"):
            text = text[1:-1]
        value = [x.strip().strip("'\"") for x in text.split(",") if x.strip()]
    if not isinstance(value, list):
        raise ValueError("paid_leave_types must be a list of leave types.")
    wanted = {str(v).strip().upper() for v in value if str(v).strip()}
    known = {lt.value for lt in LeaveType}
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(
            f"Unknown leave type(s): {', '.join(unknown)}. Use {', '.join(sorted(known))}."
        )
    return [lt.value for lt in LeaveType if lt.value in wanted]


def paid_leave_types_or_default(value: object) -> frozenset[str]:
    """The paid leave types from a stored setting value, ignoring entries that aren't leave types;
    the defaults when there is no setting."""
    if value is None:
        return frozenset(DEFAULT_PAID_LEAVE_TYPES)
    if not isinstance(value, list):
        return frozenset()
    known = {lt.value for lt in LeaveType}
    return frozenset(v for v in (str(x).strip().upper() for x in value) if v in known)


def validate_leave_dates(
    from_date: date,
    to_date: date,
    today_work_date: date,
    is_admin: bool = False,
    min_notice_days: int = 3,
    bypass_notice: bool = False,
    leave_type: str | None = None,
) -> tuple[bool, str | None]:
    """Validate leave request date boundaries and notice requirements.

    - to_date must be on or after from_date.
    - EMERGENCY and SICK leave types are exempt from the advance notice period for all roles.
    - All other leave types require at least `min_notice_days` advance notice (for all roles).
    - Admin users can bypass the notice check only when explicitly confirmed (bypass_notice=True).
    """
    if to_date < from_date:
        return False, f"End date ({to_date}) cannot be before start date ({from_date})."

    if leave_type and leave_type.strip().upper() in URGENT_LEAVE_TYPES:
        return True, None

    notice_days = (from_date - today_work_date).days
    if notice_days < min_notice_days:
        if is_admin and bypass_notice:
            return True, None
        return (
            False,
            f"Leave request requires at least {min_notice_days} days notice. "
            f"Earliest allowed start date is {today_work_date + timedelta(days=min_notice_days)}.",
        )

    return True, None


def check_overlapping_leaves(
    employee_id: uuid.UUID,
    from_date: date,
    to_date: date,
    existing_leaves: Sequence[LeaveRecord],
    exclude_leave_id: uuid.UUID | None = None,
) -> tuple[bool, str | None]:
    """Check whether the proposed leave overlaps with any existing REQUESTED or APPROVED leave.

    Returns:
        (True, None) if clean.
        (False, reason) if overlapping.
    """
    for req in existing_leaves:
        if exclude_leave_id and req.id == exclude_leave_id:
            continue
        if req.employee_id != employee_id:
            continue
        if req.status not in (LeaveStatus.REQUESTED, LeaveStatus.APPROVED):
            continue

        # Check interval overlap: [from_date, to_date] vs [req.from_date, req.to_date]
        if not (to_date < req.from_date or from_date > req.to_date):
            return (
                False,
                f"Leave overlaps with existing {req.status} leave "
                f"({req.leave_type}: {req.from_date} to {req.to_date}).",
            )

    return True, None


def calculate_leave_taken(
    approved_leaves: Sequence[LeaveRecord],
    year: int,
    weekly_off_day: str | None,
    public_holidays: set[date],
) -> dict[str, dict[str, int]]:
    """Calculate leave taken in a calendar year grouped by leave type.

    Counts:
    - working_days: days excluding public holidays and weekly-off days (exclusive leave).
    - calendar_days: total calendar days falling in the year.

    Returns:
        Mapping of leave_type -> {"working_days": int, "calendar_days": int}
    """
    normalized_off = normalize_day_name(weekly_off_day) or "SUN"
    dow_names = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

    summary: dict[str, dict[str, int]] = {
        lt.value: {"working_days": 0, "calendar_days": 0} for lt in LeaveType
    }

    year_start = date(year, 1, 1)
    year_end = date(year, 12, 31)

    for leave in approved_leaves:
        if leave.status != LeaveStatus.APPROVED:
            continue

        # Clamp interval to target calendar year
        start = max(leave.from_date, year_start)
        end = min(leave.to_date, year_end)

        if start > end:
            continue

        lt = leave.leave_type.upper()
        if lt not in summary:
            summary[lt] = {"working_days": 0, "calendar_days": 0}

        cur = start
        while cur <= end:
            summary[lt]["calendar_days"] += 1

            dow = dow_names[cur.weekday()]
            is_off_day = dow == normalized_off
            is_holiday = cur in public_holidays

            if not is_off_day and not is_holiday:
                summary[lt]["working_days"] += 1

            cur += timedelta(days=1)

    return summary


_DOW = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


def cover_weekly_off_affected(
    from_date: date,
    to_date: date,
    employee_off_day: str | None,
    cover_off_day: str | None,
) -> bool:
    """True when the cover worker's weekly off falls on a leave day the original worker works.

    A differing weekly off only matters on such a day: the cover would work their own day off
    (rest-day overtime). Otherwise no warning is shown (19 Nov meeting item 5).
    """
    cover = normalize_day_name(cover_off_day)
    emp = normalize_day_name(employee_off_day)
    if cover is None or cover == emp or to_date < from_date:
        return False
    span = min((to_date - from_date).days + 1, 7)
    return any(_DOW[(from_date + timedelta(days=i)).weekday()] == cover for i in range(span))
