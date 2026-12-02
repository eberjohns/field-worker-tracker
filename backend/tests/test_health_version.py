"""/health reports the running release (runbook 11 smoke test compares it with version.json)."""

import tomllib
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from fw.main import create_app

PYPROJECT = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())


@pytest.mark.asyncio
async def test_health_reports_the_release_version() -> None:
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        body = (await c.get("/health")).json()
    assert body["status"] == "ok"
    assert body["version"] == PYPROJECT["project"]["version"]
