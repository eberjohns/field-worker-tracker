"""The client's server (runbook 11, DEC-84): the worker's heartbeat for its health check, and
tools/grant_app_roles.py, which the migrator runs after the migrations."""

import asyncio
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from fw import worker as worker_module
from fw.core.config import get_settings
from fw.worker import WorkerScheduler
from tests.test_batch6_features import db_required

_spec = importlib.util.spec_from_file_location(
    "grant_app_roles", Path(__file__).resolve().parents[1] / "tools" / "grant_app_roles.py"
)
assert _spec and _spec.loader
grant_tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(grant_tool)


async def _run_worker_until(scheduler: WorkerScheduler, done, seconds: float = 5.0) -> None:
    """Start the worker, wait until done() is true (or time runs out), then stop it."""
    task = asyncio.create_task(scheduler.start())
    for _ in range(int(seconds / 0.02)):
        if done():
            break
        await asyncio.sleep(0.02)
    scheduler.stop()
    await asyncio.wait_for(task, timeout=5)


async def test_worker_touches_its_heartbeat_while_it_runs(monkeypatch, tmp_path) -> None:
    beat = tmp_path / "heartbeat"
    monkeypatch.setattr(worker_module, "HEARTBEAT_FILE", beat)
    monkeypatch.setattr(worker_module, "HEARTBEAT_EVERY", 0.05)
    ticks = 0

    async def tick(self, country=None) -> None:
        nonlocal ticks
        ticks += 1

    monkeypatch.setattr(WorkerScheduler, "tick", tick)
    first: list[float] = []

    def touched_twice() -> bool:
        if not beat.exists():
            return False
        if not first:
            first.append(beat.stat().st_mtime_ns)
        return beat.stat().st_mtime_ns > first[0]

    await _run_worker_until(WorkerScheduler(), touched_twice)
    assert beat.exists(), "no heartbeat file"
    assert touched_twice(), "the heartbeat was written once, not kept up"
    assert ticks >= 1


async def test_a_heartbeat_that_cant_be_written_doesnt_stop_the_worker(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(worker_module, "HEARTBEAT_FILE", tmp_path / "missing" / "heartbeat")
    monkeypatch.setattr(worker_module, "HEARTBEAT_EVERY", 0.02)
    ticks = 0

    async def tick(self, country=None) -> None:
        nonlocal ticks
        ticks += 1

    monkeypatch.setattr(WorkerScheduler, "tick", tick)
    await _run_worker_until(WorkerScheduler(), lambda: False, seconds=0.3)
    assert ticks >= 1  # the loop ran and stopped cleanly; the failed touch was only logged


def test_grant_tool_needs_the_app_role(monkeypatch) -> None:
    monkeypatch.setattr(grant_tool, "_role_exists", lambda conn, role: False)
    with pytest.raises(SystemExit, match="fw_app does not exist"):
        grant_tool._grant(object())


@db_required
async def test_grant_tool_gives_the_app_roles_a_table_they_lack(capsys) -> None:
    """A table the API can't see (made without default privileges): the tool fixes it."""
    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_MIGRATOR_URL or settings.DATABASE_URL)
    table = "zz_grant_check"

    async def rights() -> dict[str, bool]:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT r.rolname, has_table_privilege(r.rolname, c.oid, :p) "
                    "FROM pg_roles r CROSS JOIN pg_class c "
                    "WHERE c.oid = to_regclass(:t) AND r.rolname IN ('fw_app', 'fw_readonly')"
                ),
                {"t": f"public.{table}", "p": "SELECT"},
            )
            return {name: bool(ok) for name, ok in rows}

    # CI's database has one superuser and no app roles: make a stand-in fw_app for this test.
    made_role = False
    async with engine.begin() as conn:
        if not await conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = 'fw_app'")):
            can_create = await conn.scalar(
                text("SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user")
            )
            if not can_create:
                await engine.dispose()
                pytest.skip("no fw_app role here, and no right to create one")
            await conn.execute(text("CREATE ROLE fw_app NOLOGIN"))
            made_role = True

    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
            await conn.execute(text(f"CREATE TABLE {table} (id serial PRIMARY KEY)"))
            await conn.execute(text(f"REVOKE ALL ON {table} FROM fw_app"))
            await conn.execute(text(f"REVOKE ALL ON {table}_id_seq FROM fw_app"))
            roles = {
                r
                for (r,) in await conn.execute(
                    text("SELECT rolname FROM pg_roles WHERE rolname IN ('fw_app', 'fw_readonly')")
                )
            }
            if "fw_readonly" in roles:
                await conn.execute(text(f"REVOKE ALL ON {table} FROM fw_readonly"))
        assert not any((await rights()).values())

        done = await grant_tool.main()

        assert done == sorted(roles, key=["fw_app", "fw_readonly"].index)
        assert await rights() == dict.fromkeys(roles, True)
        async with engine.connect() as conn:
            can_write = await conn.scalar(
                text(
                    "SELECT has_table_privilege('fw_app', to_regclass(:t), 'INSERT,UPDATE,DELETE')"
                ),
                {"t": f"public.{table}"},
            )
            can_use_ids = await conn.scalar(
                text("SELECT has_sequence_privilege('fw_app', to_regclass(:s), 'USAGE')"),
                {"s": f"public.{table}_id_seq"},
            )
        assert can_write and can_use_ids
        assert "grant_app_roles: rights checked for fw_app" in capsys.readouterr().out
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
            if made_role:  # its grants and default privileges first, then the role
                await conn.execute(text("DROP OWNED BY fw_app"))
                await conn.execute(text("DROP ROLE fw_app"))
        await engine.dispose()
