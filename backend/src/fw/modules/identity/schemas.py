from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(..., description="Worker/Employee ID (tally_id)")
    password: str = Field(...)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    employee_id: UUID | None = None
    username: str
    role: str
    is_active: bool
    must_change_password: bool
    awaiting_first_password: bool = False
    last_login_at: datetime | None = None
    locked_until: datetime | None = None
    failed_attempts: int = 0
    employee_name: str | None = None
    version: int


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    must_change_password: bool
    user: UserRead


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


class UserUpdate(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    version: int


class ResetPasswordResponse(BaseModel):
    """An Admin reset: the account is back on the company default password (owner, 7 Dec 2026).

    No password is returned: the Admin already knows the default.
    """

    message: str
    must_change_password: bool = True
    username: str = ""
    # False: no default is set yet, so the account can't sign in until the Admin sets one.
    default_password_set: bool = True
    # When the default expires for this account if it isn't changed (default_password_max_days).
    expires_at: datetime | None = None
    sessions_signed_out: int = 0


class DefaultPasswordStatus(BaseModel):
    """Settings: whether a company default password is set. Never the password itself."""

    is_set: bool
    set_at: datetime | None = None
    accounts_on_default: int = 0
    max_days: int = 7


class DefaultPasswordUpdate(BaseModel):
    password: str = Field(min_length=1, max_length=128)
