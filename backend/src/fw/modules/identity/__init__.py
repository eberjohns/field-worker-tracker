"""Public interface for identity module."""

from fw.modules.identity.default_password import (
    default_credential_hash,
    get_default_password,
    is_default_password,
    put_on_default_password,
    set_default_password,
    unusable_password_hash,
)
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
from fw.modules.identity.models import CompanyDefaultPassword, User, UserSession
from fw.modules.identity.schemas import (
    DefaultPasswordStatus,
    DefaultPasswordUpdate,
    LoginRequest,
    PasswordChangeRequest,
    ResetPasswordResponse,
    TokenResponse,
    UserRead,
    UserUpdate,
)
from fw.modules.identity.service import (
    MOBILE_ACCESS_TOKEN_SECONDS,
    AuthService,
    UserService,
    hash_password,
    refuse_company_default,
    verify_password,
)

__all__ = [
    "MOBILE_ACCESS_TOKEN_SECONDS",
    "SETTING_LOCKOUT_MINUTES",
    "SETTING_MAX_FAILED_ATTEMPTS",
    "AuditHook",
    "AuthService",
    "CompanyDefaultPassword",
    "default_credential_hash",
    "get_default_password",
    "is_default_password",
    "put_on_default_password",
    "set_default_password",
    "unusable_password_hash",
    "LockoutPolicy",
    "LoginGuard",
    "spend_password_check",
    "DefaultPasswordStatus",
    "DefaultPasswordUpdate",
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
    "refuse_company_default",
    "verify_password",
]
