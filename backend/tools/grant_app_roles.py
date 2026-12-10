"""Give the app roles their rights on every table (runbook 11 §1). The migrator service runs it
after ``alembic upgrade head``, as ``fw_migrator`` (DATABASE_MIGRATOR_URL):

    python tools/grant_app_roles.py

A database made by ``infra/db/init-roles.sh`` already does this through its default privileges.
One set up another way (the client's server was) may not, and then a table added by a migration
is invisible to the API ("permission denied"). Granting again is harmless: the same rights as
the default privileges (doc 13 §9), nothing taken away. ``fw_readonly`` gets read rights when it
exists. A table the migrator doesn't own is left as it is (PostgreSQL warns and goes on).
"""

import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from fw.core.config import get_settings

APP_GRANTS = (
    "GRANT USAGE ON SCHEMA public TO fw_app",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO fw_app",
    "GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO fw_app",
    # Tables the migrator makes from now on, also between two runs of this tool.
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
    "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO fw_app",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO fw_app",
)
READONLY_GRANTS = (
    "GRANT USAGE ON SCHEMA public TO fw_readonly",
    "GRANT SELECT ON ALL TABLES IN SCHEMA public TO fw_readonly",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO fw_readonly",
)


def _role_exists(conn: Connection, role: str) -> bool:
    return bool(conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}))


def _grant(conn: Connection) -> list[str]:
    if not _role_exists(conn, "fw_app"):
        raise SystemExit("grant_app_roles: the role fw_app does not exist (infra/db/init-roles.sh)")
    done = ["fw_app"]
    for statement in APP_GRANTS:
        conn.execute(text(statement))
    if _role_exists(conn, "fw_readonly"):
        for statement in READONLY_GRANTS:
            conn.execute(text(statement))
        done.append("fw_readonly")
    return done


async def main() -> list[str]:
    settings = get_settings()
    url = settings.DATABASE_MIGRATOR_URL or settings.DATABASE_URL
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            done = await conn.run_sync(_grant)
    finally:
        await engine.dispose()
    print(f"grant_app_roles: rights checked for {', '.join(done)}")
    return done


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except SystemExit:
        raise
    except Exception as exc:  # a clear line in `docker compose logs migrator`
        print(f"grant_app_roles: FAILED: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
