"""Pydantic schemas for bulk imports, row-level diffs, and preview/commit states."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fw.rules.settings_visibility import MASK, SECRET_SETTING_KEYS, mask_value_fields


class ImportBatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    filename: str
    file_hash: str
    template_version: str
    uploaded_by_user_id: UUID
    status: str
    summary: dict[str, Any] = Field(default_factory=dict)
    committed_at: datetime | None = None
    created_at: datetime


class ImportRowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    batch_id: UUID
    sheet: str
    row_number: int
    natural_key: str
    action: str  # NEW, UPDATED, UNCHANGED, REACTIVATED, CLASH, ERROR, SKIPPED
    status: str  # OK, WARNING, ERROR, INFO
    codes: list[str] = Field(default_factory=list)
    messages: list[dict[str, Any]] = Field(default_factory=list)
    diff: dict[str, Any] = Field(default_factory=dict)
    normalized: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _mask_secret_settings(self) -> "ImportRowRead":
        """Audit 2026-12-01 C1: a Company_Settings row for the default password never shows
        its value in a preview or batch listing (the stored row keeps it for the commit)."""
        if self.sheet != "Company_Settings":
            return self
        raw_key = self.normalized.get("setting_key")
        key = raw_key.get("value") if isinstance(raw_key, dict) else raw_key
        if key not in SECRET_SETTING_KEYS and not self.natural_key.startswith(
            tuple(SECRET_SETTING_KEYS)
        ):
            return self
        normalized = dict(self.normalized)
        if isinstance(normalized.get("value"), dict):
            normalized["value"] = {**normalized["value"], "value": MASK}
        elif "value" in normalized:
            normalized["value"] = MASK
        self.normalized = normalized
        self.diff = mask_value_fields(self.diff)
        return self


class ImportPreviewResponse(BaseModel):
    batch_id: UUID
    filename: str
    template_version: str
    status: str
    can_commit: bool
    summary: dict[str, Any] = Field(default_factory=dict)
    rows: list[ImportRowRead] = Field(default_factory=list)
    filtered_total: int | None = None


class ImportCountryCorrection(BaseModel):
    """A worker's country corrected by the import (DEC-87). ``applied`` false: it couldn't be
    (attendance arrived after the preview) and ``message`` says why."""

    tally_id: str
    name: str
    old_country: str
    new_country: str
    currency: str = Field(description="The currency the salary amounts are now read in.")
    applied: bool
    message: str
    drafts_to_rerun: list[str] = Field(default_factory=list)


class ImportCommitResponse(BaseModel):
    batch_id: UUID
    status: str
    committed_at: datetime
    summary: dict[str, Any] = Field(default_factory=dict)
    # Each country corrected (DEC-87): "salary now read in <currency>, check it".
    country_corrections: list[ImportCountryCorrection] = Field(default_factory=list)
    # This batch's accounts still on the company default password (owner, 7 Dec 2026). With
    # ``default_password_set`` false they can't sign in until the Admin sets one in Settings.
    accounts_on_default_password: int = 0
    default_password_set: bool = True


class ImportRollbackResponse(BaseModel):
    batch_id: UUID
    status: str
    summary: dict[str, Any] = Field(default_factory=dict)
