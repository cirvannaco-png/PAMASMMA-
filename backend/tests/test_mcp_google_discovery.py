"""Google Workspace MCP permits unauthenticated discovery but not tool execution."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import app.integrations.mcp as broker


@pytest.mark.asyncio
async def test_google_workspace_tools_list_is_available_before_oauth(monkeypatch):
    connector = {
        "id": "google-gmail",
        "endpoint": "https://gmailmcp.googleapis.com/mcp/v1",
        "auth_mode": "oauth",
        "oauth_tokens_enc": None,
    }
    fake_client = SimpleNamespace(
        list_tools=AsyncMock(return_value=SimpleNamespace(tools=[
            SimpleNamespace(name="list_messages", description="List messages", input_schema={})
        ]))
    )
    monkeypatch.setattr(broker, "get_mcp_connector", AsyncMock(return_value=connector))

    @asynccontextmanager
    async def connected(*_args, **_kwargs):
        yield fake_client

    monkeypatch.setattr(broker, "_connected_mcp_client", connected)
    tools = await broker.discover_tools("owner-1", "google-gmail")

    assert [tool["name"] for tool in tools] == ["list_messages"]
    fake_client.list_tools.assert_awaited_once()


@pytest.mark.asyncio
async def test_google_workspace_tool_calls_still_require_valid_oauth(monkeypatch):
    connector = {
        "id": "google-gmail",
        "endpoint": "https://gmailmcp.googleapis.com/mcp/v1",
        "auth_mode": "oauth",
        "oauth_tokens_enc": None,
    }
    monkeypatch.setattr(broker, "get_mcp_connector", AsyncMock(return_value=connector))
    monkeypatch.setattr(broker, "mcp_oauth_is_authorized", AsyncMock(return_value=False))

    with pytest.raises(PermissionError, match="Authorize"):
        await broker.call_tool("owner-1", "google-gmail", "list_messages", {})
