"""Contract tests for MCP tools, resources and prompt capability coverage."""
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import app.integrations.mcp as broker


class _Dumpable:
    def __init__(self, **values):
        self.values = values

    def model_dump(self, mode="python"):
        assert mode == "json"
        return self.values


class _FakeClient:
    def __init__(self):
        self.list_resources = AsyncMock(
            return_value=SimpleNamespace(
                resources=[_Dumpable(uri="file:///readme", name="README")]
            )
        )
        self.read_resource = AsyncMock(
            return_value=_Dumpable(contents=[{"type": "text", "text": "safe content"}])
        )
        self.list_prompts = AsyncMock(
            return_value=SimpleNamespace(
                prompts=[_Dumpable(name="summarize", description="Summarize a document")]
            )
        )
        self.get_prompt = AsyncMock(
            return_value=_Dumpable(
                description="Summarize a document",
                messages=[{"role": "user", "content": {"type": "text", "text": "Summarize"}}],
            )
        )


@pytest.fixture
def connected_client(monkeypatch):
    client = _FakeClient()
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(
            return_value={
                "id": "connector-1",
                "auth_mode": "bearer",
                "endpoint": "https://mcp.example.test/mcp",
            }
        ),
    )

    @asynccontextmanager
    async def connected(*_args, **_kwargs):
        yield client

    monkeypatch.setattr(broker, "_connected_mcp_client", connected)
    return client


@pytest.mark.asyncio
async def test_resources_can_be_listed_and_read(connected_client):
    listed = await broker.discover_resources("owner-1", "connector-1")
    assert listed == [{"uri": "file:///readme", "name": "README"}]

    result = await broker.read_resource("owner-1", "connector-1", "file:///readme")
    assert result["contents"][0]["text"] == "safe content"
    connected_client.read_resource.assert_awaited_once_with("file:///readme")


@pytest.mark.asyncio
async def test_prompts_can_be_listed_and_rendered(connected_client):
    listed = await broker.discover_prompts("owner-1", "connector-1")
    assert listed == [{"name": "summarize", "description": "Summarize a document"}]

    result = await broker.get_prompt(
        "owner-1", "connector-1", "summarize", {"document": "readme"}
    )
    assert result["description"] == "Summarize a document"
    connected_client.get_prompt.assert_awaited_once_with(
        "summarize", {"document": "readme"}
    )


def test_mcp_capability_payloads_are_json_safe_and_size_bounded():
    assert broker._serialize_mcp_payload(
        _Dumpable(value="safe"), label="test"
    ) == {"value": "safe"}
    with pytest.raises(ValueError, match="1 MiB"):
        broker._serialize_mcp_payload(
            {"value": "x" * 1_000_001}, label="test"
        )


@pytest.mark.asyncio
async def test_oauth_resources_and_prompts_require_authorization(monkeypatch):
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(
            return_value={
                "id": "connector-1",
                "auth_mode": "oauth",
                "oauth_tokens_enc": None,
            }
        ),
    )
    with pytest.raises(PermissionError, match="Authorize"):
        await broker.discover_resources("owner-1", "connector-1")
    with pytest.raises(PermissionError, match="Authorize"):
        await broker.discover_prompts("owner-1", "connector-1")


@pytest.mark.asyncio
async def test_resource_and_prompt_inputs_are_bounded(connected_client):
    with pytest.raises(ValueError, match="resource URI"):
        await broker.read_resource("owner-1", "connector-1", "")
    with pytest.raises(ValueError, match="prompt name"):
        await broker.get_prompt("owner-1", "connector-1", "")
    with pytest.raises(ValueError, match="arguments"):
        await broker.get_prompt(
            "owner-1",
            "connector-1",
            "summarize",
            {"x" * 256: "value"},
        )
