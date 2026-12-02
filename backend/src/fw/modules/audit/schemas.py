from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fw.rules.settings_visibility import SECRET_SETTING_KEYS, mask_value_fields


class AuditLogCreate(BaseModel):
    actor_user_id: UUID | None = None
    actor_role: str | None = None
    action: str
    entity_type: str
    entity_id: str
    diff: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    ip: str | None = None


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_user_id: UUID | None = None
    actor_role: str | None = None
    actor_name: str | None = None
    action: str
    entity_type: str
    entity_id: str
    entity_label: str | None = None
    diff: dict[str, Any]
    diff_labels: dict[str, str] = Field(default_factory=dict)
    reason: str | None = None
    ip: str | None = None
    created_at: datetime

    @model_validator(mode="after")
    def _mask_secret_settings(self) -> "AuditLogRead":
        """Audit 2026-12-01 C1: setting changes of the default password are shown masked,
        including rows written before the fix (the stored row is not rewritten)."""
        if self.entity_type == "company_setting" and (
            self.diff.get("key") in SECRET_SETTING_KEYS
            or self.entity_id.split(":", 1)[0] in SECRET_SETTING_KEYS
        ):
            self.diff = mask_value_fields(self.diff)
        return self
