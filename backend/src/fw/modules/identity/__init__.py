"""Public interface for identity module."""

from fw.modules.identity.dependencies import (
    get_current_user,
    get_current_user_any_role,
    get_current_user_password_pending,
    refuse_worker_on_web,
    require_role,
)
from fw.modules.identity.lockout import (
    SETTING_LOCKOUT_MINUTES,
    SETTING_MAX_FAILED_ATTEMPTS,
    AuditHook,
    LockoutPolicy,
    LoginGuard,
    spend_password_check,
)
from fw.modules.identity.models import User, UserSession
from fw.modules.identity.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    ResetPasswordResponse,
    TokenResponse,
    UserRead,
    UserUpdate,
)
from fw.modules.identity.service import AuthService, UserService, hash_password, verify_password
from fw.modules.identity.temporary_passwords import (
    IssuedPassword,
    generate_temporary_password,
    issue_temporary_password,
    temporary_password_expires_at,
    unusable_password_hash,
)

__all__ = [
    "SETTING_LOCKOUT_MINUTES",
    "SETTING_MAX_FAILED_ATTEMPTS",
    "AuditHook",
    "AuthService",
    "IssuedPassword",
    "generate_temporary_password",
    "issue_temporary_password",
    "temporary_password_expires_at",
    "unusable_password_hash",
    "LockoutPolicy",
    "LoginGuard",
    "spend_password_check",
    "LoginRequest",
    "PasswordChangeRequest",
    "ResetPasswordResponse",
    "TokenResponse",
    "User",
    "UserRead",
    "UserSession",
    "UserService",
    "UserUpdate",
    "get_current_user",
    "get_current_user_any_role",
    "get_current_user_password_pending",
    "refuse_worker_on_web",
    "hash_password",
    "require_role",
    "verify_password",
]
