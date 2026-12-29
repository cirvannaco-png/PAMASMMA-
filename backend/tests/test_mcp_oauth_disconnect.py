"""Disconnecting an MCP connector cancels any pending authorization flow."""
import asyncio
from unittest.mock import AsyncMock

import pytest

import app.integrations.mcp as mcp_module


@pytest.mark.asyncio
async def test_disconnect_cancels_inflight_oauth_flow(monkeypatch):
    started = asyncio.Event()

    async def pending_flow():
        started.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(pending_flow())
    await started.wait()
    flow_id = "test-flow"
    user_id = "test-user"
    connector_id = "test-connector"
    mcp_module._oauth_tasks[flow_id] = task
    mcp_module._oauth_task_connectors[flow_id] = (user_id, connector_id)

    cleared = []

    async def clear_credentials(owner, connector):
        cleared.append((owner, connector))

    monkeypatch.setattr(mcp_module, "clear_mcp_oauth_credentials", clear_credentials)
    monkeypatch.setattr(mcp_module, "get_mcp_connector", AsyncMock(return_value=None))

    await mcp_module.disconnect_oauth(user_id, connector_id)
    await asyncio.sleep(0)

    assert task.cancelled()
    assert cleared == [(user_id, connector_id)]
    assert flow_id not in mcp_module._oauth_tasks
    assert flow_id not in mcp_module._oauth_task_connectors
