from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LookupValueRead(BaseModel):
    """One managed-list value. ``id`` is None for a value in use that is not in the list."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID | None = None
    value: str
    is_active: bool = True
    source: str = "SEED"
    version: int | None = None
    created_at: datetime | None = None
    # Designations only: the grade level it maps to, e.g. "G3" (client feedback, 22 Dec 2026).
    grade_level: str | None = None
    # Designations only: the roles it fits (owner, 2 Jan 2027); empty: every role.
    roles: list[str] = Field(default_factory=list)

    @field_validator("roles", mode="before")
    @classmethod
    def _none_is_every_role(cls, v: object) -> object:
        return v or []


class LookupValueCreate(BaseModel):
    value: str = Field(..., min_length=1, max_length=100)
    confirm_near_match: bool = Field(
        False, description="Add even though a near match or known alias exists ('Add anyway')."
    )


class LookupValueUpdate(BaseModel):
    is_active: bool
    version: int


class GradeLevelUpdate(BaseModel):
    """Map a designation to a grade level (e.g. ``G3``), or clear it with null."""

    grade_level: str | None = Field(None, max_length=10)
    version: int


class DesignationRolesUpdate(BaseModel):
    """The roles a designation fits (WORKER, SUPERVISOR, SUPERINTENDENT, ENGINEER); empty: all."""

    roles: list[str] = Field(default_factory=list, max_length=4)
    version: int


class DesignationGrades(BaseModel):
    """The grade codes a designation offers: its level and the adjacent ones, or every grade."""

    designation: str | None = None
    grade_level: str | None = None
    grade_codes: list[str] = Field(default_factory=list)
    filtered: bool = Field(False, description="True when the designation has a grade level")


class LookupFilterOption(BaseModel):
    """A value present in the data a filter applies to. ``retired``: deactivated in the list."""

    value: str
    retired: bool = False


class LookupValueUsage(BaseModel):
    """What uses a managed-list value, shown before it is deactivated."""

    value: str
    employees: int = Field(0, description="Active employees with this value")
    job_items: int = Field(0, description="Active job items on active worksites with this value")
    budget_only_countries: list[str] = Field(
        default_factory=list,
        description="Countries whose budget-only roles setting lists this value",
    )
    is_last_active: bool = Field(False, description="Deactivating it would leave the list empty")
