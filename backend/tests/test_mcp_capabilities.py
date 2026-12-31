"""Tests for MCP resources and prompts through the shared transport gateway."""
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import app.integrations.mcp_capabilities as capabilities


@pytest.fixture
def fake_client():
    resource = SimpleNamespace(uri="file:///readme.txt", name="Readme", description="Docs")
    prompt = SimpleNamespace(
        name="review",
        arguments=[SimpleNamespace(name="language", required=True)],
    )
    client = SimpleNamespace(
        list_resources=AsyncMock(return_value=SimpleNamespace(resources=[resource])),
        read_resource=AsyncMock(return_value=SimpleNamespace(contents=[{"text": "hello"}])),
        list_prompts=AsyncMock(return_value=SimpleNamespace(prompts=[prompt])),
        get_prompt=AsyncMock(return_value=SimpleNamespace(messages=[{"role": "user", "content": "Review"}])),
    )
    return client


@pytest.fixture
def connected(monkeypatch, fake_client):
    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "connector-1", "auth_mode": "none"}),
    )

    @asynccontextmanager
    async def open_client(_connector, _user_id):
        yield fake_client

    monkeypatch.setattr(capabilities, "_connected_mcp_client", open_client)
    return fake_client


@pytest.mark.asyncio
async def test_discover_resources_uses_shared_transport(connected):
    result = await capabilities.discover_resources("owner-1", "connector-1")
    assert result[0]["uri"] == "file:///readme.txt"


@pytest.mark.asyncio
async def test_read_resource_requires_uri_from_current_listing(connected):
    result = await capabilities.read_resource(
        "owner-1", "connector-1", "file:///readme.txt"
    )
    assert result["contents"][0]["text"] == "hello"
    connected.read_resource.assert_awaited_once_with("file:///readme.txt")


@pytest.mark.asyncio
async def test_read_resource_rejects_unlisted_uri(connected):
    with pytest.raises(ValueError, match="current resource list"):
        await capabilities.read_resource(
            "owner-1", "connector-1", "https://attacker.example/resource"
        )
    connected.read_resource.assert_not_awaited()


@pytest.mark.asyncio
async def test_discover_prompts_uses_shared_transport(connected):
    result = await capabilities.discover_prompts("owner-1", "connector-1")
    assert result[0]["name"] == "review"


@pytest.mark.asyncio
async def test_get_prompt_validates_required_arguments(connected):
    with pytest.raises(ValueError, match="Required prompt arguments"):
        await capabilities.get_prompt("owner-1", "connector-1", "review", {})
    connected.get_prompt.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_prompt_rejects_unknown_arguments(connected):
    with pytest.raises(ValueError, match="undeclared"):
        await capabilities.get_prompt(
            "owner-1", "connector-1", "review", {"language": "Python", "admin": "true"}
        )
    connected.get_prompt.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_prompt_calls_provider_with_validated_arguments(connected):
    result = await capabilities.get_prompt(
        "owner-1", "connector-1", "review", {"language": "Python"}
    )
    assert result["messages"][0]["role"] == "user"
    connected.get_prompt.assert_awaited_once_with(
        "review", arguments={"language": "Python"}
    )


@pytest.mark.asyncio
async def test_oauth_connector_requires_authorization(monkeypatch):
    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "connector-1", "auth_mode": "oauth", "oauth_tokens_enc": None}),
    )
    with pytest.raises(PermissionError, match="Authorize"):
        await capabilities.discover_resources("owner-1", "connector-1")



@pytest.mark.asyncio
async def test_resources_prompts_and_tools_work_after_legacy_sse_fallback(monkeypatch):
    import app.integrations.mcp as broker

    endpoint = "https://mcp.example.test/mcp"
    attempted = []

    class Transport:
        def __init__(self, mode):
            self.mode = mode

    class UnsupportedStreamableHTTP(Exception):
        def __init__(self):
            self.response = SimpleNamespace(
                status_code=405,
                request=SimpleNamespace(url=endpoint),
            )

    fake_mcp = SimpleNamespace(
        list_resources=AsyncMock(return_value=SimpleNamespace(resources=[])),
        read_resource=AsyncMock(return_value={"contents": []}),
        list_prompts=AsyncMock(return_value=SimpleNamespace(prompts=[])),
        get_prompt=AsyncMock(return_value={"messages": []}),
        list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])),
        call_tool=AsyncMock(return_value={"content": []}),
    )

    class FakeClient:
        def __init__(self, transport):
            self.transport = transport

        async def __aenter__(self):
            if self.transport.mode == "streamable_http":
                raise UnsupportedStreamableHTTP()
            return fake_mcp

        async def __aexit__(self, *_args):
            return None

    async def open_transport(_connector, _user_id, _flow_id, transport_mode):
        attempted.append(transport_mode)
        return None, Transport(transport_mode)

    monkeypatch.setattr(broker, "_client", open_transport)
    monkeypatch.setattr(broker, "Client", FakeClient)

    async with broker._connected_mcp_client(
        {"id": "connector-1", "endpoint": endpoint},
        "owner-1",
    ) as client:
        await client.list_tools()
        await client.call_tool("read_only", {})
        await client.list_resources()
        await client.read_resource("file:///example")
        await client.list_prompts()
        await client.get_prompt("review", arguments={})

    assert attempted == ["streamable_http", "sse"]
    fake_mcp.list_resources.assert_awaited_once()
    fake_mcp.list_prompts.assert_awaited_once()
    fake_mcp.read_resource.assert_awaited_once_with("file:///example")
    fake_mcp.get_prompt.assert_awaited_once_with("review", arguments={})
