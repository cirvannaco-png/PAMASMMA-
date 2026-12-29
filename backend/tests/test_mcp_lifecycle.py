from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
async def test_mcp_resources_and_prompts_use_the_governed_connector(monkeypatch):
    from app.integrations import mcp_capabilities as capabilities

    connector = {
        "id": "connector-1",
        "auth_mode": "none",
        "oauth_tokens_enc": None,
    }
    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value=connector),
    )

    class FakeClient:
        async def list_resources(self):
            return SimpleNamespace(
                resources=[SimpleNamespace(uri="memo://release", name="Release memo")]
            )

        async def read_resource(self, uri):
            assert uri == "memo://release"
            return {"contents": [{"text": "Release checklist"}]}

        async def list_prompts(self):
            return SimpleNamespace(
                prompts=[
                    SimpleNamespace(
                        name="summarize",
                        arguments=[
                            SimpleNamespace(name="topic", required=True),
                        ],
                    )
                ]
            )

        async def get_prompt(self, name, arguments):
            assert name == "summarize"
            assert arguments == {"topic": "release"}
            return {"messages": [{"role": "user", "content": "Summarize release"}]}

    @asynccontextmanager
    async def connected(*_args, **_kwargs):
        yield FakeClient()

    monkeypatch.setattr(capabilities, "_connected_mcp_client", connected)

    resources = await capabilities.discover_resources("owner-1", "connector-1")
    assert resources[0]["uri"] == "memo://release"

    resource = await capabilities.read_resource(
        "owner-1", "connector-1", "memo://release"
    )
    assert resource["contents"][0]["text"] == "Release checklist"

    prompts = await capabilities.discover_prompts("owner-1", "connector-1")
    assert prompts[0]["name"] == "summarize"

    prompt = await capabilities.get_prompt(
        "owner-1", "connector-1", "summarize", {"topic": "release"}
    )
    assert prompt["messages"][0]["role"] == "user"


@pytest.mark.asyncio
async def test_mcp_resource_read_rejects_uri_not_discovered_from_connector(monkeypatch):
    from app.integrations import mcp_capabilities as capabilities

    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "connector-1", "auth_mode": "none"}),
    )

    class FakeClient:
        async def list_resources(self):
            return SimpleNamespace(resources=[SimpleNamespace(uri="memo://allowed")])

        async def read_resource(self, _uri):
            pytest.fail("Undiscovered resource URI must never be read")

    @asynccontextmanager
    async def connected(*_args, **_kwargs):
        yield FakeClient()

    monkeypatch.setattr(capabilities, "_connected_mcp_client", connected)

    with pytest.raises(ValueError, match="not present"):
        await capabilities.read_resource(
            "owner-1", "connector-1", "memo://not-allowed"
        )


@pytest.mark.asyncio
async def test_mcp_prompt_rejects_unknown_and_missing_arguments(monkeypatch):
    from app.integrations import mcp_capabilities as capabilities

    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "connector-1", "auth_mode": "none"}),
    )

    class FakeClient:
        async def list_prompts(self):
            return SimpleNamespace(
                prompts=[
                    SimpleNamespace(
                        name="summarize",
                        arguments=[
                            SimpleNamespace(name="topic", required=True),
                        ],
                    )
                ]
            )

        async def get_prompt(self, *_args, **_kwargs):
            pytest.fail("Invalid prompt arguments must not reach the provider")

    @asynccontextmanager
    async def connected(*_args, **_kwargs):
        yield FakeClient()

    monkeypatch.setattr(capabilities, "_connected_mcp_client", connected)

    with pytest.raises(ValueError, match="undeclared fields"):
        await capabilities.get_prompt(
            "owner-1", "connector-1", "summarize", {"topic": "release", "admin": "true"}
        )

    with pytest.raises(ValueError, match="Required prompt arguments"):
        await capabilities.get_prompt(
            "owner-1", "connector-1", "summarize", {}
        )


@pytest.mark.asyncio
async def test_persistent_mcp_oauth_storage_round_trips_issuer_bound_refresh_tokens(
    monkeypatch,
):
    from app.integrations import mcp as broker

    connector = {
        "id": "connector-1",
        "oauth_tokens_enc": "encrypted-token-payload",
        "oauth_client_info_enc": "encrypted-client-payload",
    }
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(return_value=connector),
    )
    monkeypatch.setattr(
        broker,
        "decrypt_secret",
        lambda value: (
            "client-json" if value == "encrypted-client-payload" else "token-json"
        ),
    )
    monkeypatch.setattr(
        broker.OAuthClientInformationFull,
        "model_validate_json",
        lambda _payload: SimpleNamespace(issuer="https://issuer.example"),
    )
    expected_tokens = SimpleNamespace(
        access_token="access-token",
        refresh_token="refresh-token",
    )
    monkeypatch.setattr(
        broker.OAuthToken,
        "model_validate_json",
        lambda _payload: expected_tokens,
    )

    storage = broker._PersistentOAuthStorage("owner-1", "connector-1")
    tokens = await storage.get_tokens()

    assert tokens is expected_tokens
    assert tokens.refresh_token == "refresh-token"


@pytest.mark.asyncio
async def test_persistent_mcp_oauth_storage_refuses_tokens_without_issuer_binding(
    monkeypatch,
):
    from app.integrations import mcp as broker

    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(
            return_value={
                "id": "connector-1",
                "oauth_tokens_enc": "encrypted-token-payload",
                "oauth_client_info_enc": "encrypted-client-payload",
            }
        ),
    )
    monkeypatch.setattr(
        broker,
        "decrypt_secret",
        lambda _value: "unbound-client-json",
    )
    monkeypatch.setattr(
        broker.OAuthClientInformationFull,
        "model_validate_json",
        lambda _payload: SimpleNamespace(issuer=None),
    )

    storage = broker._PersistentOAuthStorage("owner-1", "connector-1")
    assert await storage.get_tokens() is None


@pytest.mark.asyncio
async def test_mcp_disconnect_clears_local_oauth_even_if_remote_revocation_fails(
    monkeypatch,
):
    from app.integrations import mcp as broker

    monkeypatch.setattr(broker, "cache_get", AsyncMock(return_value=None))
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "connector-1"}),
    )
    monkeypatch.setattr(
        broker,
        "_revoke_mcp_oauth_grant",
        AsyncMock(return_value="failed"),
    )
    clear = AsyncMock()
    monkeypatch.setattr(broker, "clear_mcp_oauth_credentials", clear)

    result = await broker.disconnect_oauth("owner-1", "connector-1")

    assert result == {"remote_revocation": "failed"}
    clear.assert_awaited_once_with("owner-1", "connector-1")
