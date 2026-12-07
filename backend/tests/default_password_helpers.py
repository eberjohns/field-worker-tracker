"""Tests share one company default password (owner, 7 Dec 2026)."""

from sqlalchemy.ext.asyncio import AsyncSession

from fw.modules.identity import set_default_password, verify_password
from fw.modules.identity.default_password import default_credential_hash

TEST_DEFAULT_PASSWORD = "Company-Default-1"


async def ensure_test_default(session: AsyncSession) -> None:
    """Make the company default ``TEST_DEFAULT_PASSWORD`` (only if it isn't already)."""
    h = await default_credential_hash(session)
    if h is None or not verify_password(TEST_DEFAULT_PASSWORD, h):
        await set_default_password(session, TEST_DEFAULT_PASSWORD, actor_user_id=None)
