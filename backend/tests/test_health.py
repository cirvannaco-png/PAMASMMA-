"""Health endpoint behavior tests."""
from unittest.mock import AsyncMock, patch

import pytest


@pytest.mark.asyncio
async def test_liveness_does_not_probe_database(client):
    with patch(
        "app.routers.health._dependency_status",
        new_callable=AsyncMock,
        side_effect=AssertionError("liveness must not touch the database"),
    ):
        response = await client.get("/health/live")

    assert response.status_code == 200
    assert response.json()["status"] == "alive"


@pytest.mark.asyncio
async def test_root_health_probe_supports_get_and_head(client):
    response = await client.get("/")
    assert response.status_code == 200
    assert response.json() == {
        "service": "PAMASMMA API",
        "status": "ok",
        "health": "/health/live",
    }

    head_response = await client.head("/")
    assert head_response.status_code == 200
