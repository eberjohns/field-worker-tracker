"""Admin "Reset password": back to the company default password (owner, 7 Dec 2026)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.audit import AuditService
from fw.modules.identity import (
    ResetPasswordResponse,
    User,
    get_default_password,
    put_on_default_password,
)
from fw.modules.org import default_password_expires_at, default_password_max_days


async def reset_to_default_response(
    session: AsyncSession,
    user: User,
    actor: User,
    *,
    entity: tuple[str, str],
    created: bool = False,
) -> ResetPasswordResponse:
    """Put ``user`` on the default, audit it (never a password) and commit."""
    signed_out = await put_on_default_password(session, user)
    default_set = await get_default_password(session) is not None
    max_days = await default_password_max_days(session)
    await AuditService.log_action(
        session=session,
        action="RESET_PASSWORD",
        entity_type=entity[0],
        entity_id=entity[1],
        diff={
            "username": user.username,
            "to_company_default": True,
            "account_created": created,
            "sessions_signed_out": signed_out,
        },
        actor_user_id=actor.id,
        actor_role=actor.role,
    )
    await session.commit()
    message = (
        f"{user.username} now signs in with the company default password and must change it."
        if default_set
        else (
            f"{user.username} is on the company default password, but no default is set yet: "
            "set it in Settings > Security before they can sign in."
        )
    )
    return ResetPasswordResponse(
        message=message,
        must_change_password=True,
        username=user.username,
        default_password_set=default_set,
        expires_at=default_password_expires_at(user.password_changed_at, max_days)
        if user.password_changed_at
        else None,
        sessions_signed_out=signed_out,
    )
