"""Report filter checks: a clear 4xx for a bad date, never a 500 (client feedback, 22 Dec 2026).

The client's Daily Attendance Excel download answered "An unexpected error occurred". The export
read its filters inside the job, so a date it couldn't parse failed as a 500. Now every report
run and export goes through ``parse_report_filters`` and ``check_report_dates`` first.
"""

from datetime import date
from typing import Any

from pydantic import ValidationError

from fw.core.clock import site_today
from fw.core.errors import AppError
from fw.modules.reports.registry import FUTURE_DATE_REPORT_KEYS
from fw.modules.reports.schemas import ReportDefinition, ReportFilterParams
from fw.rules.countries import country_codes

# The longest range one report run or file covers (about a year).
MAX_REPORT_DAYS = 366

_LABELS = {"date_from": "From date", "date_to": "To date", "week_start": "Week start"}


def _show(d: date) -> str:
    return d.strftime("%d %b %Y")


def _invalid(message: str, field: str | None = None, reason: str | None = None) -> AppError:
    extra: dict[str, Any] = {}
    if field:
        extra["invalid_params"] = [{"field": field, "reason": reason or message}]
    return AppError(
        code="INVALID_REPORT_FILTERS",
        message=message,
        status_code=422,
        title="Invalid report filters",
        extra=extra,
    )


def parse_report_filters(params: dict[str, Any]) -> ReportFilterParams:
    """The export's ``params`` as filters, or a 422 that names the field."""
    try:
        return ReportFilterParams.model_validate(params)
    except ValidationError as exc:
        err = exc.errors()[0]
        field = str(err["loc"][0]) if err.get("loc") else "params"
        label = _LABELS.get(field, field.replace("_", " ").capitalize())
        if field in _LABELS:
            message = f"{label}: enter a valid date (for example 25/11/2026)."
        else:
            message = f"{label}: {err.get('msg', 'invalid value')}."
        raise _invalid(message, field, message) from exc


def report_today(country: str | None) -> date:
    """Today for a report: the country's date, or the latest one when it covers every country."""
    if country:
        return site_today(country)
    return max(site_today(c) for c in country_codes())


def check_report_dates(spec: ReportDefinition, filters: ReportFilterParams) -> None:
    """From before To, at most a year, and not starting in the future for attendance history.

    Only reports with a date range are checked: a monthly report ignores the page's dates.
    """
    if "date_from" not in spec.filter_schema:
        return
    d_from, d_to = filters.date_from, filters.date_to
    if d_from and d_to and d_from > d_to:
        raise _invalid(
            f"The From date ({_show(d_from)}) is after the To date ({_show(d_to)}). "
            "Choose a From date on or before the To date.",
            "date_from",
        )
    if d_from and d_to and (d_to - d_from).days + 1 > MAX_REPORT_DAYS:
        raise _invalid(
            f"Choose at most {MAX_REPORT_DAYS} days ({_show(d_from)} to {_show(d_to)} is "
            f"{(d_to - d_from).days + 1}). Run the report once per year or month instead.",
            "date_to",
        )
    if spec.key in FUTURE_DATE_REPORT_KEYS:
        return
    today = report_today(filters.country)
    if d_from and d_from > today:
        raise _invalid(
            f"There is no attendance yet: the From date ({_show(d_from)}) is after today "
            f"({_show(today)}). Choose today or an earlier date.",
            "date_from",
        )
