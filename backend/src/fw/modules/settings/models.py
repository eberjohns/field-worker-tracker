from datetime import UTC, date, datetime, time
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fw.core.db import Base


class Country(Base):
    """A country the system supports (Settings › Countries, DEC-96). The process keeps the list
    in ``fw.rules.countries`` (loaded by ``fw.modules.settings.countries``)."""

    __tablename__ = "countries"
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z]{2}$'", name="ck_countries_code"),
        CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="ck_countries_currency_code"),
        CheckConstraint(
            "weekly_off_day IN ('MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', "
            "'SATURDAY', 'SUNDAY')",
            name="ck_countries_weekly_off_day",
        ),
    )

    code: Mapped[str] = mapped_column(String(2), primary_key=True)  # ISO 3166-1 alpha-2
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    short_name: Mapped[str] = mapped_column(String(50), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)  # ISO 4217
    currency_symbol: Mapped[str] = mapped_column(String(10), nullable=False)
    time_zone: Mapped[str] = mapped_column(String(64), nullable=False)  # IANA
    weekly_off_day: Mapped[str] = mapped_column(String(15), nullable=False)
    # (min_lng, min_lat, max_lng, max_lat) for the boundary check; null: no check.
    map_bounds: Mapped[list[float] | None] = mapped_column(JSONB, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class CompanySettingValue(Base):
    """Effective-dated company setting values (docs/07-data-model.md, BR-ST-04)."""

    __tablename__ = "company_setting_values"
    __table_args__ = (
        UniqueConstraint(
            "setting_key",
            "country",
            "effective_from",
            name="uq_setting_key_country_effective_from",
        ),
        Index("ix_company_settings_key_date", "setting_key", "effective_from"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    setting_key: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class TimeRule(Base):
    """Time rules for planned schedules, breaks, and seasons (docs/07-data-model.md, D3)."""

    __tablename__ = "time_rules"
    __table_args__ = (
        Index("ix_time_rules_scope", "scope_type", "scope_employee_id"),
        Index("ix_time_rules_dates", "start_date", "end_date"),
        Index("ix_time_rules_country", "country"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    # COMPANY (no end date: the company default; with one: a season), WORKSITES, DRIVERS,
    # EMPLOYEE (DEC-71). TEAM survives only on deactivated rows (history, migration 0033).
    scope_type: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_employee_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="RESTRICT"),
        nullable=True,
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # 5-point schedule (nullable = inherit)
    accommodation_start: Mapped[time | None] = mapped_column(Time, nullable=True)
    first_site_start: Mapped[time | None] = mapped_column(Time, nullable=True)
    break_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_site_end: Mapped[time | None] = mapped_column(Time, nullable=True)
    accommodation_end: Mapped[time | None] = mapped_column(Time, nullable=True)

    standard_hours_change_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    worksite_links: Mapped[list["TimeRuleWorksite"]] = relationship(
        "TimeRuleWorksite", lazy="selectin", cascade="all, delete-orphan"
    )

    @property
    def worksite_ids(self) -> list[UUID]:
        """The sites of a WORKSITES rule (empty for the other levels)."""
        return [link.worksite_id for link in self.worksite_links]

    def set_worksites(self, worksite_ids: "list[UUID] | set[UUID]") -> None:
        """Replace the rule's sites (WORKSITES rules)."""
        wanted = list(dict.fromkeys(worksite_ids))
        keep = [link for link in self.worksite_links if link.worksite_id in wanted]
        have = {link.worksite_id for link in keep}
        self.worksite_links = keep + [
            TimeRuleWorksite(worksite_id=w) for w in wanted if w not in have
        ]


class TimeRuleWorksite(Base):
    """A worksite a WORKSITES time rule applies to (DEC-71)."""

    __tablename__ = "time_rule_worksites"
    __table_args__ = (Index("ix_time_rule_worksites_worksite", "worksite_id"),)

    time_rule_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("time_rules.id", ondelete="CASCADE"), primary_key=True
    )
    worksite_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("worksites.id", ondelete="RESTRICT"), primary_key=True
    )


class PublicHoliday(Base):
    """Statutory and observed public holidays per country (docs/07-data-model.md)."""

    __tablename__ = "public_holidays"
    __table_args__ = (
        UniqueConstraint("holiday_date", "country", name="uq_public_holidays_date_country"),
        Index("ix_public_holidays_country_date", "country", "holiday_date"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str] = mapped_column(
        String(2),
        ForeignKey("countries.code", ondelete="RESTRICT", name="fk_public_holidays_country"),
        nullable=False,
    )
    # "Subject to moon sighting": the date may still move (Batch 10 C). Display only.
    is_tentative: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class ConsentPolicy(Base):
    """Versioned location consent policies per language (docs/07-data-model.md)."""

    __tablename__ = "consent_policies"
    __table_args__ = (
        UniqueConstraint("version", "language", name="uq_consent_policies_version_lang"),
        Index("ix_consent_policies_version_lang", "version", "language"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)  # en, ar, etc.
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    published_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class MapUsageCounter(Base):
    """Google Maps usage this app caused, per environment and month (Batch 8, ADR-033).

    Our own count of billable events, next to Google's quotas: ``MAP_LOAD`` (a Google map
    created) and ``GEOCODE`` (a Search button press). One row per (environment, month, kind),
    incremented in place.
    """

    __tablename__ = "map_usage_counters"
    __table_args__ = (
        UniqueConstraint("environment", "month", "kind", name="uq_map_usage_env_month_kind"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    environment: Mapped[str] = mapped_column(String(20), nullable=False)
    month: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
