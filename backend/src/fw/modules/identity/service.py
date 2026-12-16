import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.config import get_settings
from fw.core.errors import AppError
from fw.modules.identity.lockout import (
    AuditHook,
    LockoutPolicy,
    LoginGuard,
    no_audit,
    spend_password_check,
)
from fw.modules.identity.models import CompanyDefaultPassword, User, UserSession
from fw.modules.identity.schemas import LoginRequest, PasswordChangeRequest, UserUpdate
from fw.rules.password import (
    PasswordPolicyViolation,
    is_default_password_expired,
    validate_password_strength,
)

hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return hasher.verify(hashed, password)
    except VerifyMismatchError:
        return False


# A rotated refresh token presented again within this window is a race (two browser tabs, a
# retried request): refused, but the session isn't revoked. Later it means the token was copied.
SESSION_REUSE_GRACE = timedelta(seconds=60)

# A phone's access token lasts 15 minutes: the mobile contract says so, and the login and refresh
# replies tell the app with ``expires_in`` (contract rev 1.5.2, owner 16 Dec 2026). Before, it
# lasted ACCESS_TOKEN_MINUTES (60) like a web token while the replies said 900 s. Web tokens keep
# ACCESS_TOKEN_MINUTES.
MOBILE_ACCESS_TOKEN_SECONDS = 900


def session_expiry(now: datetime, family_started_at: datetime, client: str) -> datetime:
    """A refresh token's expiry: REFRESH_TOKEN_DAYS from now, but never past the family's
    absolute limit (SESSION_MAX_DAYS_WEB or _MOBILE from the sign-in; audit M7)."""
    settings = get_settings()
    max_days = (
        settings.SESSION_MAX_DAYS_MOBILE if client == "mobile" else settings.SESSION_MAX_DAYS_WEB
    )
    return min(
        now + timedelta(days=settings.REFRESH_TOKEN_DAYS),
        family_started_at + timedelta(days=max_days),
    )


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def refuse_company_default(session: AsyncSession, new_password: str) -> None:
    """A person's own password can't be the company default (owner, 7 Dec 2026)."""
    row = await session.get(CompanyDefaultPassword, 1)
    if row and verify_password(new_password, row.credential_hash):
        raise PasswordPolicyViolation(
            "CANNOT_REUSE_DEFAULT_PASSWORD",
            "Choose your own password: it can't be the company default password.",
        )


class AuthService:
    @staticmethod
    async def authenticate(
        session: AsyncSession,
        request: LoginRequest,
        audit: AuditHook | None = None,
        default_password_max_days: int = 7,
        policy: LockoutPolicy | None = None,
    ) -> tuple[User, str, str]:
        """Authenticate user by username (tally_id) and password.

        Returns (user, access_token, raw_refresh_token). Wrong passwords count towards the
        lockout (`lockout.py`); the lock is checked before the password.
        """
        policy = policy or LockoutPolicy()
        audit = audit or no_audit
        settings = get_settings()
        now = datetime.now(UTC)

        # DEV-ONLY SHORTCUT (Development Phase Convenience):
        # In local environment only, submitting blank username & password logs in as active ADMIN.
        is_dev_blank_admin = (
            settings.APP_ENV == "local"
            and not request.username.strip()
            and not request.password.strip()
        )

        if is_dev_blank_admin:
            # Prefer the default bootstrap ADMIN001 if present, otherwise the first created active ADMIN
            query = (
                select(User)
                .where(User.role == "ADMIN", User.is_active.is_(True))
                .order_by(
                    (User.username == "ADMIN001").desc(),
                    User.created_at.asc(),
                )
                .limit(1)
            )
            result = await session.execute(query)
            user = result.scalars().first()
            if not user:
                raise AppError(
                    code="UNAUTHENTICATED",
                    message="No active ADMIN user found for dev blank login.",
                    status_code=401,
                )
        else:
            query = select(User).where(User.username == request.username)
            result = await session.execute(query)
            user = result.scalar_one_or_none()

            invalid = AppError(
                code="UNAUTHENTICATED",
                message="Invalid username or password.",
                status_code=401,
            )
            if not user:
                spend_password_check(request.password)
                raise invalid
            await LoginGuard.ensure_not_locked(session, user, policy, now)
            if not verify_password(request.password, user.credential_hash):
                await LoginGuard.record_failure(session, user, policy, now, "web", audit)
                raise invalid

        if not user.is_active:
            raise AppError(
                code="ACCOUNT_INACTIVE",
                message="This account is deactivated.",
                status_code=403,
            )

        await LoginGuard.ensure_not_locked(session, user, policy, now)

        # Check default password expiry
        if is_default_password_expired(
            user.must_change_password,
            user.password_changed_at or user.created_at,
            now,
            max_days=default_password_max_days,
        ):
            raise await LoginGuard.lock_for_expired_default_password(
                session, user, now, "web", audit
            )

        # Update last login
        LoginGuard.record_success(user)
        user.last_login_at = now
        await session.flush()

        # Generate tokens
        access_token = AuthService.create_access_token(user)
        raw_refresh_token = await AuthService.start_session(session, user.id, "web", now)
        return user, access_token, raw_refresh_token

    @staticmethod
    async def start_session(
        session: AsyncSession, user_id: UUID, client: str, now: datetime | None = None
    ) -> str:
        """A new sign-in: a new session family (audit M7). Returns the raw refresh token."""
        now = now or datetime.now(UTC)
        raw_refresh_token = secrets.token_urlsafe(32)
        session.add(
            UserSession(
                user_id=user_id,
                token_hash=_hash_token(raw_refresh_token),
                expires_at=session_expiry(now, now, client),
                family_id=uuid4(),
                family_started_at=now,
                client=client,
            )
        )
        await session.flush()
        return raw_refresh_token

    @staticmethod
    def create_access_token(
        user: User, device_id: UUID | None = None, *, client: str = "web"
    ) -> str:
        """A signed access token. A phone's token (``client="mobile"``) lasts
        ``MOBILE_ACCESS_TOKEN_SECONDS`` and names its device (``device_id``), so a revoked phone's
        token is refused even while the worker has another device (MOB-2). A web token lasts
        ``ACCESS_TOKEN_MINUTES``."""
        settings = get_settings()
        now = datetime.now(UTC)
        lifetime = (
            timedelta(seconds=MOBILE_ACCESS_TOKEN_SECONDS)
            if client == "mobile"
            else timedelta(minutes=settings.ACCESS_TOKEN_MINUTES)
        )
        payload: dict[str, Any] = {
            "sub": str(user.id),
            "employee_id": str(user.employee_id) if user.employee_id else None,
            "username": user.username,
            "role": user.role,
            "must_change_password": user.must_change_password,
            "iat": int(now.timestamp()),
            "exp": int((now + lifetime).timestamp()),
        }
        if device_id is not None:
            payload["device_id"] = str(device_id)
        return jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")

    @staticmethod
    async def change_password(
        session: AsyncSession,
        user: User,
        request: PasswordChangeRequest,
    ) -> User:
        current_valid = verify_password(request.current_password, user.credential_hash)

        # Local development only: a forced change accepts a blank current password.
        if (
            not current_valid
            and user.must_change_password
            and get_settings().APP_ENV == "local"
            and request.current_password == ""
        ):
            current_valid = True

        if not current_valid:
            raise AppError(
                code="INVALID_CURRENT_PASSWORD",
                message="Current password is incorrect.",
                status_code=400,
            )

        # The new password can't be the current one or the company default.
        validate_password_strength(
            request.new_password, default_password=request.current_password or None
        )
        await refuse_company_default(session, request.new_password)

        user.credential_hash = hash_password(request.new_password)
        user.must_change_password = False
        user.awaiting_first_password = False
        user.password_changed_at = datetime.now(UTC)
        user.locked_until = None
        user.version += 1
        await session.flush()

        return user

    @staticmethod
    async def find_session(
        session: AsyncSession, raw_refresh_token: str
    ) -> tuple[UserSession, User] | None:
        """The sign-in a refresh token belongs to, without changing it."""
        row = (
            await session.execute(
                select(UserSession, User)
                .join(User, UserSession.user_id == User.id)
                .where(UserSession.token_hash == _hash_token(raw_refresh_token))
            )
        ).first()
        return (row[0], row[1]) if row else None

    @staticmethod
    async def revoke_user_sessions(
        session: AsyncSession, user_id: UUID, client: str | None = None
    ) -> int:
        """End every open sign-in of a user (only ``client``'s when given): their refresh
        tokens stop working at once. Returns how many were ended."""
        stmt = (
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        if client is not None:
            stmt = stmt.where(UserSession.client == client)
        result = await session.execute(stmt)
        await session.flush()
        return int(getattr(result, "rowcount", 0) or 0)

    @staticmethod
    async def refresh_tokens(
        session: AsyncSession,
        raw_refresh_token: str,
        audit: AuditHook | None = None,
        device_id: UUID | None = None,
    ) -> tuple[User, str, str]:
        settings = get_settings()
        now = datetime.now(UTC)
        token_hash = _hash_token(raw_refresh_token)

        query = (
            select(UserSession, User)
            .join(User, UserSession.user_id == User.id)
            .where(UserSession.token_hash == token_hash)
        )
        result = await session.execute(query)
        row = result.first()

        if not row:
            raise AppError(code="INVALID_TOKEN", message="Session not found.", status_code=401)

        user_session, user = row
        if user_session.revoked_at is not None:
            if now - user_session.revoked_at > SESSION_REUSE_GRACE:
                # A rotated (or signed-out) token used again: it may have been copied, so the
                # whole sign-in ends, every token of the family (audit M7). Committed here,
                # because the error below rolls the request back.
                await AuthService._revoke_family(session, user_session, user, now, audit)
                await session.commit()
            raise AppError(
                code="TOKEN_EXPIRED", message="Session expired or revoked.", status_code=401
            )
        max_days = (
            settings.SESSION_MAX_DAYS_MOBILE
            if user_session.client == "mobile"
            else settings.SESSION_MAX_DAYS_WEB
        )
        if (
            user_session.expires_at < now
            or user_session.family_started_at + timedelta(days=max_days) <= now
        ):
            raise AppError(
                code="TOKEN_EXPIRED",
                message="Session expired: sign in again.",
                status_code=401,
            )

        if not user.is_active:
            raise AppError(code="ACCOUNT_INACTIVE", message="Account inactive.", status_code=403)

        # Revoke old session and rotate, in the same family
        user_session.revoked_at = now

        new_raw_token = secrets.token_urlsafe(32)
        new_session = UserSession(
            user_id=user.id,
            token_hash=_hash_token(new_raw_token),
            expires_at=session_expiry(now, user_session.family_started_at, user_session.client),
            family_id=user_session.family_id,
            family_started_at=user_session.family_started_at,
            client=user_session.client,
        )
        session.add(new_session)
        await session.flush()

        new_access_token = AuthService.create_access_token(
            user, device_id=device_id, client=user_session.client
        )
        return user, new_access_token, new_raw_token

    @staticmethod
    async def _revoke_family(
        session: AsyncSession,
        reused: UserSession,
        user: User,
        now: datetime,
        audit: AuditHook | None,
    ) -> None:
        result = await session.execute(
            update(UserSession)
            .where(UserSession.family_id == reused.family_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await (audit or no_audit)(
            user,
            "SESSION_TOKEN_REUSED",
            {"client": reused.client, "sessions_revoked": int(getattr(result, "rowcount", 0) or 0)},
            "A rotated refresh token was used again: the whole sign-in was ended",
        )

    @staticmethod
    async def revoke_session(session: AsyncSession, raw_refresh_token: str) -> None:
        token_hash = _hash_token(raw_refresh_token)
        query = select(UserSession).where(UserSession.token_hash == token_hash)
        result = await session.execute(query)
        user_session = result.scalar_one_or_none()
        if user_session and user_session.revoked_at is None:
            user_session.revoked_at = datetime.now(UTC)
            await session.flush()


class UserService:
    @staticmethod
    async def list_users(
        session: AsyncSession,
        role: str | None = None,
        is_active: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[User]:
        query = select(User).order_by(User.username.asc())
        if role:
            query = query.where(User.role == role)
        if is_active is not None:
            query = query.where(User.is_active == is_active)
        query = query.limit(limit).offset(offset)
        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def get_by_id(session: AsyncSession, user_id: UUID) -> User | None:
        query = select(User).where(User.id == user_id)
        result = await session.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_employee_id(session: AsyncSession, employee_id: UUID) -> User | None:
        query = select(User).where(User.employee_id == employee_id)
        result = await session.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def update_user(
        session: AsyncSession,
        user_id: UUID,
        update_data: UserUpdate,
    ) -> tuple[User, dict[str, str | bool]]:
        user = await UserService.get_by_id(session, user_id)
        if not user:
            raise AppError(code="NOT_FOUND", message="User not found.", status_code=404)

        if user.version != update_data.version:
            raise AppError(
                code="VERSION_CONFLICT",
                message="User was modified concurrently.",
                status_code=409,
            )

        diff: dict[str, str | bool] = {}
        if update_data.role is not None and update_data.role != user.role:
            if update_data.role.upper() == "ADMIN" or user.role == "ADMIN":
                raise AppError(
                    code="ADMIN_ROLE_RESERVED",
                    message=(
                        "The system administrator role is reserved for the single standalone "
                        "ADMIN001 account and cannot be assigned or revoked."
                    ),
                    status_code=400,
                )
            diff["role"] = f"{user.role} -> {update_data.role}"
            user.role = update_data.role
        if update_data.is_active is not None and update_data.is_active != user.is_active:
            if user.role == "ADMIN" and not update_data.is_active:
                raise AppError(
                    code="FORBIDDEN",
                    message="The system administrator account cannot be deactivated.",
                    status_code=400,
                )
            diff["is_active"] = f"{user.is_active} -> {update_data.is_active}"
            user.is_active = update_data.is_active

        user.version += 1
        await session.flush()
        return user, diff

    @staticmethod
    async def unlock(session: AsyncSession, user_id: UUID) -> tuple[User, dict[str, str | int]]:
        """Admin unlock: clear the lock and the failed-attempt count. Returns (user, before)."""
        user = await UserService.get_by_id(session, user_id)
        if not user:
            raise AppError(code="NOT_FOUND", message="User not found.", status_code=404)
        before: dict[str, str | int] = {
            "locked_until": user.locked_until.isoformat() if user.locked_until else "",
            "failed_attempts": user.failed_attempts,
        }
        user.locked_until = None
        user.failed_attempts = 0
        user.last_failed_login_at = None
        user.version += 1
        await session.flush()
        return user, before
