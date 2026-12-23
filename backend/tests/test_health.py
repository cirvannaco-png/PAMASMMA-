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
