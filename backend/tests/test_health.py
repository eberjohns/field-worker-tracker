import pytest
from httpx import ASGITransport, AsyncClient

from fw.main import app


@pytest.mark.asyncio
async def test_health_liveness():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["country"] in ("AE", "SA")
        assert "environment" in data


@pytest.mark.asyncio
async def test_readiness_reports_the_database_and_code_migrations():
    """The demo check compares the two: the Render demo sat on 0035 while the code needed 0041."""
    from fw.api.health import migration_head

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["database"] == "connected"
    head = migration_head()
    assert head.startswith("00")  # the migrations folder was found
    assert data["migration_head"] == head
    assert data["migration"] == head  # the test database is migrated to the code's head
