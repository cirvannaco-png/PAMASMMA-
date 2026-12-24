from unittest.mock import AsyncMock, patch

import pytest

from app.integrations.contracts import McpConnectorCreate
from app.integrations.google import GOOGLE_SCOPES, encode_raw_message
from app.integrations.mcp import requires_confirmation
from app.integrations.mcp_catalog import get_mcp_connection_profile, recommended_mcp_connections
from app.integrations.store import settings as integration_settings
from app.integrations.store import validate_mcp_endpoint


def test_google_scopes_include_read_write_workspace_access():
    assert "https://www.googleapis.com/auth/gmail.modify" in GOOGLE_SCOPES
    assert "https://www.googleapis.com/auth/drive" in GOOGLE_SCOPES


def test_google_email_encoding():
    raw = encode_raw_message({"to": ["user@example.com"], "subject": "Hello", "body": "World"})
    assert raw
    assert "=" not in raw[-2:]


def test_mcp_tools_require_confirmation_without_read_only_annotations():
    assert requires_confirmation("send_email")
    assert requires_confirmation("delete_file")
    assert requires_confirmation("search_documents")

@pytest.mark.asyncio
async def test_google_oauth_state_is_user_bound():
    with patch("app.integrations.store.cache_set", new_callable=AsyncMock) as cache_set:
        from app.integrations.store import save_oauth_state
        await save_oauth_state("state123", "user-1")
        cache_set.assert_awaited_once()
        assert cache_set.await_args.args[1]["user_id"] == "user-1"


def test_mcp_catalog_contains_core_assistant_connections():
    ids = {entry["id"] for entry in recommended_mcp_connections(priority="core")}
    assert {"github", "google-workspace", "buffer", "notion", "slack", "hubspot", "canva"} <= ids


def test_buffer_mcp_profile_uses_official_endpoint_and_oauth():
    profile = get_mcp_connection_profile("buffer")
    assert profile is not None
    assert profile["connection_state"] == "discoverable"
    assert profile["verified_source"] == "official Buffer developer documentation"
    assert profile["auth"] == ["oauth"]
    endpoints = profile["remote_endpoints"]
    assert isinstance(endpoints, list)
    assert endpoints[0]["endpoint"] == "https://mcp.buffer.com/mcp"
    assert endpoints[0]["auth_mode"] == "oauth"


def test_mcp_catalog_role_filtering():
    entries = recommended_mcp_connections(role="marketing")
    assert entries
    assert all("marketing" in entry["roles"] for entry in entries)


def test_mcp_catalog_profile_lookup():
    profile = get_mcp_connection_profile("apify")
    assert profile is not None
    assert profile["registry_server"] == "com.apify/apify-mcp-server"
    assert profile["connection_state"] == "discoverable"


@pytest.mark.asyncio
async def test_mcp_oauth_request_targets_accept_dynamic_public_hosts(monkeypatch):
    from types import SimpleNamespace

    import app.integrations.mcp as broker
    from app.integrations.mcp import _validate_mcp_request_target

    monkeypatch.setattr(integration_settings, "app_env", "production")
    monkeypatch.setattr(integration_settings, "mcp_allowed_hosts", [])

    async def public_resolution(*_args, **_kwargs):
        return [(2, 1, 6, "", ("8.8.8.8", 443))]

    monkeypatch.setattr(broker.asyncio, "to_thread", public_resolution)
    await _validate_mcp_request_target(
        SimpleNamespace(url="https://mcp.example.com/mcp")
    )
    await _validate_mcp_request_target(
        SimpleNamespace(
            url="https://unapproved.example/.well-known/oauth-authorization-server"
        )
    )


def test_mcp_pinned_backend_refuses_hostname_reuse():
    from app.integrations.mcp import _PinnedAsyncBackend

    backend = _PinnedAsyncBackend("mcp.example.com", "8.8.8.8")
    assert backend._pinned_host("mcp.example.com") == "8.8.8.8"
    with pytest.raises(RuntimeError, match="unexpected hostname"):
        backend._pinned_host("metadata.google.internal")


@pytest.mark.asyncio
async def test_mcp_pinned_resolution_rejects_private_dns_answer(monkeypatch):
    import app.integrations.mcp as broker

    async def private_resolution(*_args, **_kwargs):
        return [(2, 1, 6, "", ("169.254.169.254", 443))]

    monkeypatch.setattr(broker.asyncio, "to_thread", private_resolution)
    with pytest.raises(ValueError, match="private"):
        await broker._resolve_public_mcp_target("https://mcp.example.com/mcp")


def test_mcp_confirmation_does_not_trust_remote_annotations():
    assert requires_confirmation("sync_workspace")
    assert requires_confirmation("update_customer")
    assert requires_confirmation("search_documents")
    # The remote server cannot label its own tool as read-only to bypass
    # PAMASMMA's explicit approval boundary.
    assert requires_confirmation(
        "opaque_tool",
        {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
    )
    assert requires_confirmation(
        "nominally_read_only",
        {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
    )


def test_mcp_endpoint_rejects_local_and_private_destinations():
    with pytest.raises(ValueError, match="Local and internal"):
        validate_mcp_endpoint("https://localhost/mcp")
    with pytest.raises(ValueError, match="Private"):
        validate_mcp_endpoint("https://127.0.0.1/mcp")
    with pytest.raises(ValueError, match="HTTPS"):
        validate_mcp_endpoint("http://mcp.example.com/mcp")


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.1/mcp",
        "https://2130706433/mcp",
        "https://0x7f000001/mcp",
        "https://0177.0.0.1/mcp",
    ],
)
def test_mcp_endpoint_rejects_noncanonical_ipv4_literals(endpoint):
    with pytest.raises(ValueError, match="Non-canonical IP literal"):
        validate_mcp_endpoint(endpoint)


def test_mcp_accepts_any_public_registered_host_in_production(monkeypatch):
    monkeypatch.setattr(integration_settings, "app_env", "production")
    monkeypatch.setattr(integration_settings, "mcp_allowed_hosts", [])
    assert validate_mcp_endpoint("https://new-provider.example/mcp") == "new-provider.example"


@pytest.mark.asyncio
async def test_mcp_dns_validation_rejects_private_resolution(monkeypatch):
    import app.integrations.mcp as broker

    async def private_resolution(*_args, **_kwargs):
        return [(2, 1, 6, "", ("10.0.0.8", 443))]

    monkeypatch.setattr(broker.asyncio, "to_thread", private_resolution)
    with pytest.raises(ValueError, match="private"):
        await broker._validate_public_mcp_url("https://mcp.example.com/mcp")


@pytest.mark.asyncio
async def test_mcp_dns_validation_accepts_public_resolution(monkeypatch):
    import app.integrations.mcp as broker

    async def public_resolution(*_args, **_kwargs):
        return [(2, 1, 6, "", ("8.8.8.8", 443))]

    monkeypatch.setattr(broker.asyncio, "to_thread", public_resolution)
    await broker._validate_public_mcp_url("https://mcp.example.com/mcp")


def test_mcp_oauth_contract_accepts_pre_registered_public_client():
    connector = McpConnectorCreate(
        name="Notion",
        endpoint="https://mcp.notion.com/mcp",
        auth_mode="oauth",
        oauth_client_id="public-client-id",
        oauth_token_endpoint_auth_method="none",
    )
    assert connector.auth_mode == "oauth"
    assert connector.oauth_client_id == "public-client-id"


def test_mcp_oauth_contract_rejects_secret_without_client_id():
    with pytest.raises(ValueError, match="requires an OAuth client ID"):
        McpConnectorCreate(
            name="Slack",
            endpoint="https://mcp.slack.com/mcp",
            auth_mode="oauth",
            oauth_client_secret="not-persisted-plaintext",
        )


def test_mcp_oauth_contract_requires_secret_for_confidential_client():
    with pytest.raises(ValueError, match="requires a client secret"):
        McpConnectorCreate(
            name="Slack",
            endpoint="https://mcp.slack.com/mcp",
            auth_mode="oauth",
            oauth_client_id="client-id",
            oauth_token_endpoint_auth_method="client_secret_post",
        )


def test_mcp_catalog_contains_remote_endpoints_and_flags_third_party_services():
    workspace = get_mcp_connection_profile("google-workspace")
    assert workspace is not None
    endpoints = workspace["remote_endpoints"]
    assert isinstance(endpoints, list)
    assert any(
        isinstance(endpoint, dict)
        and endpoint.get("endpoint") == "https://calendarmcp.googleapis.com/mcp/v1"
        for endpoint in endpoints
    )

    analytics = get_mcp_connection_profile("google-analytics")
    assert analytics is not None
    assert analytics["remote_endpoints"] == []
    assert "third-party" in analytics["verified_source"]



def test_mcp_catalog_contains_all_requested_connections():
    profiles = recommended_mcp_connections()
    ids = {entry["id"] for entry in profiles}
    expected = {
        "google-workspace",
        "buffer",
        "notion",
        "slack",
        "linear",
        "sentry",
        "hubspot",
        "figma",
        "canva",
        "google-analytics",
        "google-search-console",
        "jira",
        "grafana",
        "apify",
    }
    assert expected <= ids
    assert all(entry.get("connection_state") == "discoverable" for entry in profiles)

@pytest.mark.asyncio
async def test_mcp_tool_broker_requires_confirmation_and_audits_execution(monkeypatch):
    from types import SimpleNamespace

    from app.integrations import mcp as broker

    connector = {
        "id": "connector-e2e",
        "name": "Local MCP test connector",
        "endpoint": "https://mcp.example.com/mcp",
        "auth_mode": "bearer",
        "bearer_token_enc": None,
    }
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(return_value=connector),
    )

    class FakeHTTPClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    tool = SimpleNamespace(
        name="search_documents",
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    )
    invocation = {"count": 0}

    class FakeMCPClient:
        def __init__(self, _transport):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def list_tools(self):
            return SimpleNamespace(tools=[tool])

        async def call_tool(self, name, arguments):
            assert name == "search_documents"
            assert arguments == {"query": "release checklist"}
            invocation["count"] += 1
            return SimpleNamespace(
                content=[
                    SimpleNamespace(
                        model_dump=lambda mode: {
                            "type": "text",
                            "text": "one matching document",
                        }
                    )
                ],
                structured_content={"matches": 1},
                isError=False,
            )

    monkeypatch.setattr(
        broker,
        "_client",
        AsyncMock(return_value=(FakeHTTPClient(), object())),
    )
    monkeypatch.setattr(broker, "Client", FakeMCPClient)
    create_audit = AsyncMock(
        side_effect=["blocked-audit", "started-audit"]
    )
    finish_audit = AsyncMock()
    monkeypatch.setattr(broker, "create_mcp_tool_audit", create_audit)
    monkeypatch.setattr(broker, "finish_mcp_tool_audit", finish_audit)

    with pytest.raises(PermissionError, match="Explicit confirmation is required"):
        await broker.call_tool(
            "founder-test",
            "connector-e2e",
            "search_documents",
            {"query": "release checklist"},
            confirmed=False,
        )

    assert invocation["count"] == 0
    assert create_audit.await_args_list[0].kwargs["status"] == "blocked"

    result = await broker.call_tool(
        "founder-test",
        "connector-e2e",
        "search_documents",
        {"query": "release checklist"},
        confirmed=True,
    )

    assert invocation["count"] == 1
    assert result["content"][0]["text"] == "one matching document"
    assert result["structured_content"] == {"matches": 1}
    assert result["audit_id"] == "started-audit"
    assert result["audit_status"] == "recorded"
    assert finish_audit.await_args.kwargs["status"] == "succeeded"



@pytest.mark.asyncio
async def test_mcp_oauth_callback_rejects_disabled_connector(monkeypatch):
    from app.integrations import mcp as broker

    monkeypatch.setattr(
        broker,
        "cache_pop",
        AsyncMock(return_value={
            "user_id": "owner-1",
            "connector_id": "connector-1",
            "flow_id": "flow-1",
        }),
    )
    monkeypatch.setattr(broker, "get_mcp_connector", AsyncMock(return_value=None))
    callback_write = AsyncMock()
    monkeypatch.setattr(broker, "cache_set", callback_write)

    with pytest.raises(ValueError, match="connector is disabled"):
        await broker.receive_oauth_callback("authorization-code", "state-1", None, None)

    callback_write.assert_not_awaited()


@pytest.mark.asyncio
async def test_disabling_connector_cancels_its_pending_oauth_task(monkeypatch):
    import asyncio

    from app.integrations import mcp as broker

    task = asyncio.create_task(asyncio.sleep(60))
    broker._oauth_tasks["flow-1"] = ("owner-1", "connector-1", task)
    cache_write = AsyncMock()
    monkeypatch.setattr(broker, "cache_set", cache_write)

    await broker.cancel_mcp_oauth_flows("owner-1", "connector-1")
    await asyncio.gather(task, return_exceptions=True)

    assert task.cancelled()
    assert "flow-1" not in broker._oauth_tasks
    cache_write.assert_awaited_once()

@pytest.mark.asyncio
async def test_mcp_oauth_storage_invalidates_legacy_client_registration(monkeypatch):
    import json

    from app.integrations import mcp as broker

    connector = {
        "oauth_client_info_enc": "legacy-encrypted",
        "oauth_tokens_enc": "legacy-token",
    }
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(return_value=connector),
    )
    monkeypatch.setattr(
        broker,
        "decrypt_secret",
        lambda _value: json.dumps({"client_id": "legacy-client"}),
    )
    clear = AsyncMock()
    monkeypatch.setattr(broker, "clear_mcp_oauth_credentials", clear)

    storage = broker._PersistentOAuthStorage("owner-1", "connector-1")
    assert await storage.get_client_info() is None
    clear.assert_awaited_once_with("owner-1", "connector-1")


@pytest.mark.asyncio
async def test_mcp_oauth_storage_invalidates_legacy_registration_before_token_reuse(monkeypatch):
    import json

    from app.integrations import mcp as broker

    connector = {
        "oauth_client_info_enc": "legacy-encrypted",
        "oauth_tokens_enc": "legacy-token",
    }
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(return_value=connector),
    )
    monkeypatch.setattr(
        broker,
        "decrypt_secret",
        lambda _value: json.dumps({"client_id": "legacy-client"}),
    )
    clear = AsyncMock()
    monkeypatch.setattr(broker, "clear_mcp_oauth_credentials", clear)

    storage = broker._PersistentOAuthStorage("owner-1", "connector-1")
    assert await storage.get_tokens() is None
    clear.assert_awaited_once_with("owner-1", "connector-1")

@pytest.mark.asyncio
async def test_mcp_oauth_callback_rejects_flow_after_disable_and_reenable(monkeypatch):
    from datetime import UTC, datetime

    from app.integrations import mcp as broker

    monkeypatch.setattr(
        broker,
        "cache_pop",
        AsyncMock(return_value={
            "user_id": "owner-1",
            "connector_id": "connector-1",
            "flow_id": "old-flow",
            "connector_updated_at": "2026-12-24T08:00:00+00:00",
        }),
    )
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(return_value={
            "auth_mode": "oauth",
            "updated_at": datetime(2026, 12, 24, 8, 1, tzinfo=UTC),
        }),
    )
    callback_write = AsyncMock()
    monkeypatch.setattr(broker, "cache_set", callback_write)

    with pytest.raises(ValueError, match="connector state change"):
        await broker.receive_oauth_callback("stale-code", "state-2", None, None)

    callback_write.assert_not_awaited()
