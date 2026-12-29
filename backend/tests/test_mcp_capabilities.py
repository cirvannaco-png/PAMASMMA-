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
