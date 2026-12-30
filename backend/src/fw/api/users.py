from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.api.password_reset import reset_to_default_response
from fw.core.db import get_db
from fw.core.errors import AppError
from fw.modules.audit import AuditService
from fw.modules.identity import (
    ResetPasswordResponse,
    User,
    UserRead,
    UserService,
    UserUpdate,
    require_role,
)
from fw.modules.org import Employee

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserRead])
async def list_users(
    role: str | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[UserRead]:
    users = await UserService.list_users(
        session=session,
        role=role,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )
    names: dict[UUID, str] = {}
    employee_ids = [u.employee_id for u in users if u.employee_id]
    if employee_ids:
        rows = await session.execute(
            select(Employee.id, Employee.name).where(Employee.id.in_(employee_ids))
        )
        names = {emp_id: name for emp_id, name in rows.all()}
    out: list[UserRead] = []
    for u in users:
        item = UserRead.model_validate(u)
        item.employee_name = names.get(u.employee_id) if u.employee_id else None
        out.append(item)
    return out


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(
    user_id: UUID,
    request: UserUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> UserRead:
    user, diff = await UserService.update_user(
        session=session,
        user_id=user_id,
        update_data=request,
    )
    if diff:
        await AuditService.log_action(
            session=session,
            action="UPDATE_USER",
            entity_type="user",
            entity_id=str(user.id),
            diff=diff,
            actor_user_id=current_user.id,
            actor_role=current_user.role,
        )
    return UserRead.model_validate(user)


@router.post("/{user_id}/unlock", response_model=UserRead)
async def unlock_user(
    user_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> UserRead:
    """Clear a sign-in lock and the failed-attempt count (Batch 7, DEC-66)."""
    user, before = await UserService.unlock(session=session, user_id=user_id)
    await AuditService.log_action(
        session=session,
        action="UNLOCK_ACCOUNT",
        entity_type="user",
        entity_id=str(user.id),
        diff=before,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        reason="Admin unlocked the account",
    )
    return UserRead.model_validate(user)


@router.post("/{user_id}/reset-password", response_model=ResetPasswordResponse)
async def reset_password(
    user_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> ResetPasswordResponse:
    """Back to the company default password, to be changed at the next sign-in (owner,
    7 Dec 2026). Not for the Admin account itself: that one is reset on the server (runbook 11).
    """
    user = await UserService.get_by_id(session, user_id)
    if not user:
        raise AppError(code="NOT_FOUND", message="User not found.", status_code=404)
    if user.role == "ADMIN":
        raise AppError(
            code="VALIDATION_ERROR",
            message="The Admin account is reset on the server (runbook 11), not here.",
            status_code=422,
        )
    return await reset_to_default_response(
        session, user, current_user, entity=("user", str(user.id))
    )
