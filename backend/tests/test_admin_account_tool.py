"""tools/admin_account.py (runbook 11): emergency Admin reset and the first-Admin guard."""

import importlib.util
import io
import sys
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from fw.core.db import async_session_factory
from fw.modules.audit.models import AuditLog
from fw.modules.identity import User, verify_password
from fw.modules.identity.models import UserSession
from tests.test_batch6_features import db_required, get_admin_user_and_token

pytestmark = [db_required, pytest.mark.asyncio]

_spec = importlib.util.spec_from_file_location(
    "admin_account", Path(__file__).resolve().parents[1] / "tools" / "admin_account.py"
)
assert _spec and _spec.loader
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


def _args(**kw) -> Namespace:
    return Namespace(**{"action": "reset", "generate": False, "password_stdin": True, **kw})


async def test_reset_unlocks_signs_out_and_forces_a_change(monkeypatch, capsys) -> None:
    async with async_session_factory() as session:
        admin, _ = await get_admin_user_and_token(session)
        saved = (admin.credential_hash, admin.password_changed_at)
        admin.locked_until = datetime.now(UTC) + timedelta(minutes=10)
        admin.failed_attempts = 5
        session.add(
            UserSession(
                user_id=admin.id,
                token_hash=f"t-{datetime.now(UTC).timestamp()}",
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        await session.commit()
        admin_id = admin.id
    try:
        monkeypatch.setattr(sys, "stdin", io.StringIO("Emergency-Reset-Pw-2026\n"))
        await tool.reset(_args())
        assert "reset" in capsys.readouterr().out
        async with async_session_factory() as session:
            admin = (await session.execute(select(User).where(User.id == admin_id))).scalar_one()
            assert verify_password("Emergency-Reset-Pw-2026", admin.credential_hash)
            assert admin.must_change_password is True
            assert admin.locked_until is None and admin.failed_attempts == 0
            open_sessions = (
                await session.execute(
                    select(UserSession).where(
                        UserSession.user_id == admin_id, UserSession.revoked_at.is_(None)
                    )
                )
            ).all()
            assert open_sessions == []
            log = (
                (
                    await session.execute(
                        select(AuditLog)
                        .where(
                            AuditLog.action == "ADMIN_EMERGENCY_RESET",
                            AuditLog.entity_id == str(admin_id),
                        )
                        .order_by(AuditLog.created_at.desc())
                    )
                )
                .scalars()
                .first()
            )
            assert log is not None and log.diff["before"]["locked"] is True
            assert "Emergency-Reset-Pw-2026" not in str(log.diff)

        # Too short: refused, nothing changed.
        monkeypatch.setattr(sys, "stdin", io.StringIO("short\n"))
        with pytest.raises(SystemExit):
            await tool.reset(_args())
        async with async_session_factory() as session:
            admin = (await session.execute(select(User).where(User.id == admin_id))).scalar_one()
            assert verify_password("Emergency-Reset-Pw-2026", admin.credential_hash)
    finally:
        async with async_session_factory() as session:
            admin = (await session.execute(select(User).where(User.id == admin_id))).scalar_one()
            admin.credential_hash, admin.password_changed_at = saved
            admin.must_change_password = False
            await session.commit()


async def test_create_refused_when_an_admin_exists(monkeypatch) -> None:
    async with async_session_factory() as session:
        await get_admin_user_and_token(session)
    monkeypatch.setattr(sys, "stdin", io.StringIO("Another-Admin-Pw-2026\n"))
    with pytest.raises(SystemExit, match="already exists"):
        await tool.create(_args(action="create"))
