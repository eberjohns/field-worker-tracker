from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field

from fw.core.countries import CountryCode
from fw.rules.time_rules import LEVEL_LABELS, is_default_rule, missing_default_fields, rule_level


class CompanySettingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    setting_key: str
    country: str | None
    value: Any
    unit: str | None
    effective_from: date
    effective_to: date | None
    created_at: datetime


class CompanySettingUpdate(BaseModel):
    value: Any
    country: CountryCode | None = None
    effective_from: date | None = None
    unit: str | None = None


class TimeRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    country: str | None
    scope_type: str
    scope_employee_id: UUID | None
    worksite_ids: list[UUID] = Field(default_factory=list)
    start_date: date
    end_date: date | None
    accommodation_start: time | None
    first_site_start: time | None
    break_minutes: int | None
    last_site_end: time | None
    accommodation_end: time | None
    standard_hours_change_minutes: int | None
    notes: str | None
    is_active: bool
    version: int
    created_at: datetime
    updated_at: datetime
    employee_label: str | None = Field(
        None, description="EMPLOYEE rules: the person's Tally ID and name (list and edit routes)"
    )
    worksite_labels: list[str] = Field(
        default_factory=list, description="WORKSITES rules: job number and name of each site"
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def level(self) -> str:
        """COMPANY_DEFAULT, COMPANY_SEASON, WORKSITES, DRIVERS or EMPLOYEE (DEC-71)."""
        lv = rule_level(self.scope_type, self.end_date)
        return str(lv) if lv else self.scope_type

    @computed_field  # type: ignore[prop-decorator]
    @property
    def level_label(self) -> str:
        return LEVEL_LABELS.get(self.level, self.level)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_default(self) -> bool:
        """A Company rule with no end date: the bottom level every other rule overrides."""
        return is_default_rule(self.scope_type, self.end_date)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def missing_default_times(self) -> list[str]:
        """For a company default rule, the planned points it leaves empty (should be none)."""
        return missing_default_fields(self)


TIME_RULE_LEVELS = ("COMPANY_DEFAULT", "COMPANY_SEASON", "WORKSITES", "DRIVERS", "EMPLOYEE")


class TimeRuleCreate(BaseModel):
    """A new rule (DEC-71). Give ``level`` (or the older ``scope_type``); WORKSITES needs
    ``worksite_ids``, EMPLOYEE ``scope_employee_id``; COMPANY_SEASON needs an end date and
    COMPANY_DEFAULT must not have one. Blank times inherit from the level below."""

    name: str = Field(..., min_length=1, max_length=100)
    country: CountryCode | None = None
    level: str | None = Field(None, description="One of " + ", ".join(TIME_RULE_LEVELS))
    scope_type: str | None = Field(None, description="COMPANY, WORKSITES, DRIVERS or EMPLOYEE")
    scope_employee_id: UUID | None = None
    worksite_ids: list[UUID] = Field(default_factory=list)
    start_date: date = Field(..., description="Takes effect from this date")
    end_date: date | None = None
    accommodation_start: time | None = None
    first_site_start: time | None = None
    break_minutes: int | None = Field(None, ge=0, le=600)
    last_site_end: time | None = None
    accommodation_end: time | None = None
    standard_hours_change_minutes: int | None = None
    notes: str | None = None


class TimeRuleUpdate(BaseModel):
    """An edit (DEC-71). Only the fields sent change; send ``null`` to clear a time, the end
    date or the notes. ``effective_from``: the edit takes effect from this date; when it is after
    the rule's start date, the rule is ended the day before and a new version starts that day."""

    version: int
    effective_from: date | None = None
    name: str | None = None
    country: CountryCode | None = None
    scope_employee_id: UUID | None = None
    worksite_ids: list[UUID] | None = None
    start_date: date | None = None
    end_date: date | None = None
    accommodation_start: time | None = None
    first_site_start: time | None = None
    break_minutes: int | None = Field(None, ge=0, le=600)
    last_site_end: time | None = None
    accommodation_end: time | None = None
    standard_hours_change_minutes: int | None = None
    notes: str | None = None
    is_active: bool | None = None


class WinningFieldSourceRead(BaseModel):
    rule_id: UUID | str
    rule_name: str
    scope_type: str
    field_name: str
    value: Any
    level: str = ""
    worksite_id: UUID | None = None


class MatchedRuleExplanationRead(BaseModel):
    rule_id: UUID | str
    rule_name: str
    scope_type: str
    level: str
    is_match: bool
    status: str
    reasons: list[str] = Field(default_factory=list)


class TimeRuleResolveResponse(BaseModel):
    employee_id: UUID
    date: date
    site_ids: list[UUID] = Field(default_factory=list)
    accommodation_start: time | None
    first_site_start: time | None
    break_minutes: int
    break_source: str
    last_site_end: time | None
    accommodation_end: time | None
    planned_total_minutes: int
    planned_worked_minutes: int
    standard_hours_change_minutes: int
    has_accommodation: bool
    winning_rule_id: UUID | str | None
    winning_rule_name: str | None
    winning_sources: dict[str, WinningFieldSourceRead]
    matched_rules: list[MatchedRuleExplanationRead]


class PublicHolidayRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    holiday_date: date
    name: str
    country: str
    is_tentative: bool = False
    created_at: datetime


class PublicHolidayCreate(BaseModel):
    holiday_date: date
    name: str
    country: CountryCode
    is_tentative: bool = False
    # Optional last day: one row per date from holiday_date to to_date (at most 14 days).
    to_date: date | None = None


class PublicHolidayGroupUpdate(BaseModel):
    """Edit one holiday shown as a range: its rows become one per date from_date..to_date."""

    ids: list[UUID]
    from_date: date
    to_date: date
    name: str
    is_tentative: bool = False


class ConsentPolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: int
    language: str
    title: str
    body: str
    published_at: datetime
    created_at: datetime


class ConsentPolicyCreate(BaseModel):
    version: int
    language: str
    title: str
    body: str


# --- Settings › Countries (DEC-96) --------------------------------------------------------------


class CountryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    short_name: str
    currency_code: str
    currency_symbol: str
    time_zone: str
    weekly_off_day: str
    map_bounds: list[float] | None = None
    sort_order: int
    is_active: bool


class CountryCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=2, description="ISO 3166-1 alpha-2, e.g. QA.")
    name: str = Field(..., min_length=1, max_length=100)
    short_name: str | None = Field(None, max_length=50, description="Defaults to the name.")
    currency_code: str = Field(..., min_length=3, max_length=3, description="ISO 4217, e.g. QAR.")
    currency_symbol: str | None = Field(
        None, max_length=10, description="Shown next to amounts; defaults to the currency code."
    )
    time_zone: str = Field(..., description="IANA time zone, e.g. Asia/Qatar.")
    weekly_off_day: str = Field(..., description="MONDAY .. SUNDAY.")
    map_bounds: list[float] | None = Field(
        None, description="West, south, east, north (longitude, latitude); none: no check."
    )
    copy_settings_from: str = Field(
        ...,
        min_length=2,
        max_length=2,
        description="The country whose company settings and company and drivers time rules the "
        "new one starts with.",
    )


class CountryUpdate(BaseModel):
    """Only the fields sent change. The currency code and time zone change only while nothing
    uses the country; the code never changes."""

    name: str | None = Field(None, min_length=1, max_length=100)
    short_name: str | None = Field(None, min_length=1, max_length=50)
    currency_code: str | None = Field(None, min_length=3, max_length=3)
    currency_symbol: str | None = Field(None, min_length=1, max_length=10)
    time_zone: str | None = None
    weekly_off_day: str | None = None
    map_bounds: list[float] | None = None
    sort_order: int | None = None
    is_active: bool | None = None
