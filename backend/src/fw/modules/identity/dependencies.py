from collections.abc import Callable
from typing import Any
from uuid import UUID

import jwt
from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.config import get_settings
from fw.core.db import get_db
from fw.core.errors import AppError
from fw.modules.identity.models import User
from fw.modules.identity.service import UserService

WEB_ROLES = frozenset({"ADMIN", "ENGINEER", "SUPERINTENDENT", "SUPERVISOR"})


def refuse_worker_on_web(user: User) -> None:
    """Audit 2026-12-01 H1: workers use the phone app only; their tokens are refused on every
    non-mobile route (the web is for Admin, Engineers, Superintendents and Supervisors)."""
    if (user.role or "").upper() not in WEB_ROLES:
        raise AppError(
            code="WEB_ACCESS_NOT_ALLOWED",
            message="Workers sign in on the phone app, not on the web.",
            status_code=403,
        )


def refuse_pending_password_change(user: User) -> None:
    """Audit 2026-12-01 C1: an account still on the company default password can do nothing
    but change it (and sign out) until it does."""
    if user.must_change_password:
        raise AppError(
            code="PASSWORD_CHANGE_REQUIRED",
            message="Change your password before continuing.",
            status_code=403,
        )


async def get_current_user(
    authorization: str | None = Header(None),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """The signed-in web user: Admin, Engineer, Superintendent or Supervisor, with the
    password already changed from the company default (audit 2026-12-01 C1, H1)."""
    user = await get_authenticated_user(authorization, session)
    refuse_worker_on_web(user)
    refuse_pending_password_change(user)
    return user


async def get_current_user_password_pending(
    authorization: str | None = Header(None),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """A web user who may still be on the default password: only for /auth/me,
    /auth/change-password and /auth/logout."""
    user = await get_authenticated_user(authorization, session)
    refuse_worker_on_web(user)
    return user


async def get_current_user_any_role(
    authorization: str | None = Header(None),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Token and active account only, any role: for the one phone route built on a web
    dependency (``GET /mobile/me/payroll``), so the mobile contract is unchanged."""
    return await get_authenticated_user(authorization, session)


async def get_authenticated_user(
    authorization: str | None,
    session: AsyncSession,
) -> User:
    """Validate the Bearer token and return the active user it names (no role checks)."""
    if not authorization or not authorization.startswith("Bearer "):
        raise AppError(
            code="UNAUTHENTICATED",
            message="Missing or invalid Authorization header.",
            status_code=401,
        )

    token = authorization.split(" ", 1)[1]
    settings = get_settings()

    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=["HS256"],
        )
    except jwt.PyJWTError as err:
        raise AppError(
            code="INVALID_TOKEN",
            message="Token is invalid or expired.",
            status_code=401,
        ) from err

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise AppError(
            code="INVALID_TOKEN",
            message="Invalid token payload.",
            status_code=401,
        )

    user = await UserService.get_by_id(session, UUID(user_id_str))
    if not user:
        raise AppError(code="USER_NOT_FOUND", message="User not found.", status_code=401)

    if not user.is_active:
        raise AppError(code="ACCOUNT_INACTIVE", message="Account inactive.", status_code=403)

    return user


def require_role(*allowed_roles: str) -> Callable[..., Any]:
    """Dependency factory checking that the current user possesses one of allowed_roles."""

    async def role_checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise AppError(
                code="FORBIDDEN",
                message=f"Role '{user.role}' is not authorized to perform this action.",
                status_code=403,
            )
        return user

    return role_checker
