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


def test_mcp_discovery_failure_classifier_distinguishes_auth_transport_and_timeout():
    from app.integrations.mcp import _mcp_failure_details

    category, message, status = _mcp_failure_details(
        RuntimeError("401 Unauthorized")
    )
    assert category == "provider_auth_rejected"
    assert status == 401
    assert "credentials" in message.lower()

    category, message, status = _mcp_failure_details(
        RuntimeError("405 Method Not Allowed")
    )
    assert category == "endpoint_or_transport_mismatch"
    assert status == 405
    assert "Streamable HTTP" in message

    category, message, status = _mcp_failure_details(
        TimeoutError("remote endpoint timed out")
    )
    assert category == "provider_timeout"
    assert status is None
    assert "retry" in message.lower()


def test_mcp_discovery_failure_classifier_inspects_nested_exception_groups():
    from app.integrations.mcp import _mcp_failure_details

    error = ExceptionGroup(
        "remote MCP task failed",
        [RuntimeError("TLS certificate verification failed")],
    )
    category, message, _status = _mcp_failure_details(error)
    assert category == "tls_handshake_failed"
    assert "certificate" in message.lower()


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
    assert {"github", "google-workspace", "notion", "slack", "hubspot", "canva"} <= ids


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
async def test_mcp_oauth_request_targets_accept_public_mcp_and_oauth_hosts(monkeypatch):
    from types import SimpleNamespace

    import app.integrations.mcp as broker

    monkeypatch.setattr(integration_settings, "app_env", "production")
    monkeypatch.setattr(integration_settings, "mcp_allowed_hosts", [])

    async def public_resolution(*_args, **_kwargs):
        return [(2, 1, 6, "", ("8.8.8.8", 443))]

    monkeypatch.setattr(broker.asyncio, "to_thread", public_resolution)
    await broker._validate_mcp_request_target(
        SimpleNamespace(url="https://mcp.example.com/mcp")
    )
    await broker._validate_mcp_request_target(
        SimpleNamespace(url="https://auth.example.com/.well-known/oauth-authorization-server")
    )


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


def test_mcp_endpoint_allows_owner_registered_public_host_in_production(monkeypatch):
    monkeypatch.setattr(integration_settings, "app_env", "production")
    monkeypatch.setattr(integration_settings, "mcp_allowed_hosts", [])
    assert validate_mcp_endpoint("https://mcp.example.com/mcp") == "mcp.example.com"
    assert validate_mcp_endpoint("https://other.example.com/mcp") == "other.example.com"


def test_mcp_oauth_contract_accepts_pre_registered_public_client():
    connector = McpConnectorCreate(
        name="Notion",
        endpoint="https://mcp.notion.com/mcp",
        auth_mode="oauth",
        oauth_client_id="public-client-id",
        oauth_issuer="https://auth.notion.com",
        oauth_token_endpoint_auth_method="none",
    )
    assert connector.auth_mode == "oauth"
    assert connector.oauth_client_id == "public-client-id"


def test_hubspot_mcp_requires_pre_registered_oauth_credentials():
    with pytest.raises(ValueError, match="pre-registered MCP connector client ID and secret"):
        McpConnectorCreate(
            name="HubSpot CRM",
            endpoint="https://mcp.hubspot.com",
            auth_mode="oauth",
        )


def test_hubspot_mcp_accepts_its_required_confidential_client_configuration():
    connector = McpConnectorCreate(
        name="HubSpot CRM",
        endpoint="https://mcp.hubspot.com",
        auth_mode="oauth",
        oauth_client_id="hubspot-client-id",
        oauth_client_secret="hubspot-client-secret",
        oauth_issuer="https://mcp.hubspot.com",
        oauth_token_endpoint_auth_method="client_secret_post",
    )
    assert connector.oauth_issuer == "https://mcp.hubspot.com"
    assert connector.oauth_token_endpoint_auth_method == "client_secret_post"


def test_hubspot_mcp_rejects_wrong_issuer_or_token_auth_method():
    with pytest.raises(ValueError, match="issuer must be exactly"):
        McpConnectorCreate(
            name="HubSpot CRM",
            endpoint="https://mcp.hubspot.com",
            auth_mode="oauth",
            oauth_client_id="hubspot-client-id",
            oauth_client_secret="hubspot-client-secret",
            oauth_issuer="https://wrong-issuer.example",
            oauth_token_endpoint_auth_method="client_secret_post",
        )
    with pytest.raises(ValueError, match="requires client_secret_post"):
        McpConnectorCreate(
            name="HubSpot CRM",
            endpoint="https://mcp.hubspot.com",
            auth_mode="oauth",
            oauth_client_id="hubspot-client-id",
            oauth_client_secret="hubspot-client-secret",
            oauth_issuer="https://mcp.hubspot.com",
            oauth_token_endpoint_auth_method="client_secret_basic",
        )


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
    endpoint_urls = {
        endpoint.get("endpoint")
        for endpoint in endpoints
        if isinstance(endpoint, dict)
    }
    assert {
        "https://gmailmcp.googleapis.com/mcp/v1",
        "https://drivemcp.googleapis.com/mcp/v1",
        "https://calendarmcp.googleapis.com/mcp/v1",
        "https://docsmcp.googleapis.com/mcp/v1",
        "https://sheetsmcp.googleapis.com/mcp/v1",
        "https://slidesmcp.googleapis.com/mcp/v1",
        "https://chatmcp.googleapis.com/mcp/v1",
        "https://tasksmcp.googleapis.com/mcp/v1",
        "https://people.googleapis.com/mcp/v1",
    } <= endpoint_urls

    analytics = get_mcp_connection_profile("google-analytics")
    assert analytics is not None
    assert analytics["remote_endpoints"] == []
    assert "third-party" in analytics["verified_source"]



def test_mcp_catalog_contains_all_requested_connections():
    profiles = recommended_mcp_connections()
    ids = {entry["id"] for entry in profiles}
    expected = {
        "google-workspace",
        "notion",
        "slack",
        "linear",
        "sentry",
        "hubspot",
        "figma",
        "canva",
        "buffer",
        "google-analytics",
        "google-search-console",
        "jira",
        "grafana",
        "apify",
    }
    assert expected <= ids
    figma = get_mcp_connection_profile("figma")
    assert figma is not None
    assert figma["connection_state"] == "provider_restricted"
    assert all(
        entry.get("connection_state") == (
            "provider_restricted" if entry["id"] == "figma" else "discoverable"
        )
        for entry in profiles
    )

    canva = get_mcp_connection_profile("canva")
    assert canva is not None
    assert [item["endpoint"] for item in canva["remote_endpoints"]] == [
        "https://api.canva.com/connect/v1/mcp"
    ]

    buffer = get_mcp_connection_profile("buffer")
    assert buffer is not None
    assert buffer["risk"] == "critical"
    assert [item["auth_mode"] for item in buffer["remote_endpoints"]] == [
        "oauth", "bearer"
    ]
    assert all(
        item["endpoint"] == "https://mcp.buffer.com/mcp"
        for item in buffer["remote_endpoints"]
    )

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
async def test_mcp_oauth_request_targets_accept_dynamic_public_hosts(monkeypatch):
    from types import SimpleNamespace

    import app.integrations.mcp as broker

    monkeypatch.setattr(integration_settings, "app_env", "production")
    monkeypatch.setattr(integration_settings, "mcp_allowed_hosts", [])

    async def public_resolution(*_args, **_kwargs):
        return [(2, 1, 6, "", ("8.8.8.8", 443))]

    monkeypatch.setattr(broker.asyncio, "to_thread", public_resolution)
    await broker._validate_mcp_request_target(
        SimpleNamespace(url="https://mcp.example.com/mcp")
    )
    await broker._validate_mcp_request_target(
        SimpleNamespace(url="https://auth.example.com/.well-known/oauth-authorization-server")
    )


def test_mcp_pinned_backend_refuses_hostname_reuse():
    from app.integrations.mcp import _PinnedAsyncBackend

    backend = _PinnedAsyncBackend("mcp.example.com", "8.8.8.8")
    assert backend._pinned_host("mcp.example.com") == "8.8.8.8"
    with pytest.raises(RuntimeError, match="unexpected hostname"):
        backend._pinned_host("metadata.google.internal")


@pytest.mark.asyncio
async def test_mcp_dns_validation_rejects_private_resolution(monkeypatch):
    import app.integrations.mcp as broker

    async def private_resolution(*_args, **_kwargs):
        return [(2, 1, 6, "", ("169.254.169.254", 443))]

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


def test_mcp_accepts_any_public_registered_host_in_production(monkeypatch):
    monkeypatch.setattr(integration_settings, "app_env", "production")
    monkeypatch.setattr(integration_settings, "mcp_allowed_hosts", [])
    assert validate_mcp_endpoint("https://new-provider.example/mcp") == "new-provider.example"


@pytest.mark.asyncio
async def test_mcp_connector_enable_disable_is_owner_scoped(monkeypatch):
    from unittest.mock import AsyncMock

    from app.integrations import router

    update = AsyncMock(return_value=True)
    monkeypatch.setattr(router, "set_mcp_connector_enabled", update)

    result = await router.mcp_set_enabled(
        "connector-1",
        {"user_id": "owner-1"},
        enabled=False,
    )

    assert result == {"connector_id": "connector-1", "enabled": False}
    update.assert_awaited_once_with("owner-1", "connector-1", False)


@pytest.mark.asyncio
async def test_mcp_connector_enable_disable_returns_not_found_for_other_owner(monkeypatch):
    from unittest.mock import AsyncMock

    from fastapi import HTTPException

    from app.integrations import router

    update = AsyncMock(return_value=False)
    monkeypatch.setattr(router, "set_mcp_connector_enabled", update)

    with pytest.raises(HTTPException) as exc:
        await router.mcp_set_enabled(
            "connector-1",
            {"user_id": "different-owner"},
            enabled=False,
        )

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_mcp_oauth_callback_rejects_connector_revision_changed_during_consent(monkeypatch):
    from datetime import UTC, datetime

    import app.integrations.mcp as broker

    monkeypatch.setattr(
        broker,
        "cache_pop",
        AsyncMock(return_value={
            "user_id": "owner-1",
            "connector_id": "connector-1",
            "flow_id": "flow-1",
            "connector_updated_at": "2026-12-24T08:00:00+00:00",
        }),
    )
    monkeypatch.setattr(broker, "cache_get", AsyncMock(return_value=None))
    monkeypatch.setattr(
        broker,
        "get_mcp_connector",
        AsyncMock(return_value={
            "id": "connector-1",
            "updated_at": datetime(2026, 12, 24, 8, 1, tzinfo=UTC),
        }),
    )
    callback_write = AsyncMock()
    monkeypatch.setattr(broker, "cache_set", callback_write)

    with pytest.raises(ValueError, match="connector state changed"):
        await broker.receive_oauth_callback("stale-code", "state-1", None, None)

    callback_write.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("endpoint", "tool_name", "message"),
    [
        (
            "https://mcp.runpod.io/",
            "create_pod",
            "RunPod MCP tool execution is disabled",
        ),
        (
            "https://cloud.comfy.org/mcp",
            "generate_image",
            "Comfy Cloud generation and workflow execution are disabled",
        ),
    ],
)
async def test_mcp_paid_infrastructure_tools_are_blocked_and_audited(
    monkeypatch, endpoint, tool_name, message
):
    import app.integrations.mcp as broker

    connector = {
        "id": "paid-provider",
        "name": "Paid provider",
        "endpoint": endpoint,
        "auth_mode": "bearer",
        "bearer_token_enc": None,
    }
    monkeypatch.setattr(
        broker, "get_mcp_connector", AsyncMock(return_value=connector)
    )
    audit = AsyncMock(return_value="blocked-audit")
    monkeypatch.setattr(broker, "create_mcp_tool_audit", audit)
    client = AsyncMock()
    monkeypatch.setattr(broker, "_client", client)

    with pytest.raises(PermissionError, match=message):
        await broker.call_tool(
            "owner-1",
            "paid-provider",
            tool_name,
            {"prompt": "test"},
            confirmed=True,
        )

    audit.assert_awaited_once()
    assert audit.await_args.kwargs["status"] == "blocked"
    assert audit.await_args.kwargs["confirmed"] is True
    client.assert_not_awaited()


@pytest.mark.asyncio
async def test_comfy_cloud_usage_inspection_tools_are_not_spend_blocked(monkeypatch):
    import app.integrations.mcp as broker

    assert broker._comfy_cloud_tool_is_free("estimate_credits")
    assert broker._comfy_cloud_tool_is_free("get_usage_report")
    assert not broker._comfy_cloud_tool_is_free("run_workflow")


def test_media_provider_catalog_exposes_huggingface_and_comfy_with_cost_disclosure():
    from app.integrations.mcp_catalog import get_mcp_connection_profile

    huggingface = get_mcp_connection_profile("huggingface")
    comfy = get_mcp_connection_profile("comfy-cloud")

    assert huggingface is not None
    assert comfy is not None
    assert huggingface["remote_endpoints"][0]["endpoint"] == "https://huggingface.co/mcp"
    assert huggingface["remote_endpoints"][0]["auth_mode"] == "bearer"
    assert "quota" in huggingface["remote_endpoints"][0]["notes"].lower()
    assert comfy["remote_endpoints"][0]["endpoint"] == "https://cloud.comfy.org/mcp"
    assert "may incur usage charges" in comfy["remote_endpoints"][0]["notes"]
    assert get_mcp_connection_profile("runpod") is None


def test_mcp_contract_supports_explicit_public_no_auth_mode():
    connector = McpConnectorCreate(
        name="Public MCP",
        endpoint="https://public-mcp.example.com/mcp",
        auth_mode="none",
    )
    assert connector.auth_mode == "none"


def test_mcp_public_mode_rejects_any_supplied_credentials():
    with pytest.raises(ValueError, match="cannot include credentials"):
        McpConnectorCreate(
            name="Public MCP",
            endpoint="https://public-mcp.example.com/mcp",
            auth_mode="none",
            bearer_token="should-not-be-stored",
        )


@pytest.mark.asyncio
async def test_mcp_public_auth_mode_sends_no_provider_credentials(monkeypatch):
    import app.integrations.mcp as broker

    connector = {
        "id": "public-connector",
        "endpoint": "https://public-mcp.example.com/mcp",
        "auth_mode": "none",
        "bearer_token_enc": None,
    }
    monkeypatch.setattr(broker, "_validate_public_mcp_url", AsyncMock())

    captured = {}

    class FakeHTTPClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(broker.httpx2, "AsyncClient", FakeHTTPClient)
    monkeypatch.setattr(
        broker,
        "streamable_http_client",
        lambda *_args, **_kwargs: object(),
    )

    http_client, _transport = await broker._client(connector, "owner-1")

    assert isinstance(http_client, FakeHTTPClient)
    assert captured["headers"] == {}
    assert captured["auth"] is None
    assert captured["follow_redirects"] is False
    assert captured["trust_env"] is False


def test_render_infrastructure_profile_uses_official_endpoint_and_strict_risk():
    from app.integrations.mcp_catalog import get_mcp_connection_profile

    profile = get_mcp_connection_profile("render-infrastructure")
    assert profile is not None
    assert profile["name"] == "Render Infrastructure"
    assert profile["risk"] == "critical"
    assert profile["connection_state"] == "discoverable"
    assert profile["auth"] == ["token"]
    endpoint = profile["remote_endpoints"][0]
    assert endpoint["endpoint"] == "https://mcp.render.com/mcp"
    assert endpoint["auth_mode"] == "bearer"
    assert "infrastructure-ops" in profile["roles"]
    assert "services" in profile["capabilities"]


def test_open_generative_ai_profile_uses_documented_muapi_mcp_and_discloses_costs():
    from app.integrations.mcp_catalog import get_mcp_connection_profile

    profile = get_mcp_connection_profile("open-generative-ai")
    assert profile is not None
    assert profile["name"] == "Open Generative AI (MuAPI)"
    assert profile["risk"] == "high"
    assert profile["connection_state"] == "discoverable"
    endpoint = profile["remote_endpoints"][0]
    assert endpoint["endpoint"] == "https://api.muapi.ai/mcp"
    assert endpoint["auth_mode"] == "bearer"
    assert "paid credits" in endpoint["notes"]
    assert "media-generation" in profile["roles"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool_name",
    ["muapi_account_topup", "muapi_keys_create", "muapi_keys_delete"],
)
async def test_muapi_billing_and_key_mutations_are_blocked_and_audited(
    monkeypatch, tool_name
):
    import app.integrations.mcp as broker

    connector = {
        "id": "muapi-connector",
        "name": "Open Generative AI (MuAPI)",
        "endpoint": "https://api.muapi.ai/mcp",
        "auth_mode": "bearer",
        "bearer_token_enc": None,
    }
    monkeypatch.setattr(
        broker, "get_mcp_connector", AsyncMock(return_value=connector)
    )
    audit = AsyncMock(return_value="blocked-audit")
    monkeypatch.setattr(broker, "create_mcp_tool_audit", audit)
    client = AsyncMock()
    monkeypatch.setattr(broker, "_client", client)

    with pytest.raises(PermissionError, match="top-ups and API-key"):
        await broker.call_tool(
            "owner-1",
            "muapi-connector",
            tool_name,
            {},
            confirmed=True,
        )

    audit.assert_awaited_once()
    assert audit.await_args.kwargs["status"] == "blocked"
    assert audit.await_args.kwargs["confirmed"] is True
    client.assert_not_awaited()



@pytest.mark.asyncio
async def test_mcp_tool_discovery_maps_remote_exception_group_to_safe_502(monkeypatch):
    from fastapi import HTTPException

    from app.integrations import router

    upstream_error = ExceptionGroup(
        "remote MCP task failed",
        [RuntimeError("provider response must not leak to the browser")],
    )
    monkeypatch.setattr(
        router,
        "discover_tools",
        AsyncMock(side_effect=upstream_error),
    )

    with pytest.raises(HTTPException) as exc:
        await router.mcp_tools(
            "connector-1",
            {"user_id": "owner-1"},
        )

    assert exc.value.status_code == 502
    assert "remote MCP server failed during tool discovery" in exc.value.detail
    assert "provider response must not leak" not in exc.value.detail


def test_mcp_custom_header_authentication_contract_accepts_provider_api_key():
    connector = McpConnectorCreate(
        name="Custom API header MCP",
        endpoint="https://mcp.vendor.example/mcp",
        auth_mode="custom_headers",
        custom_headers={"X-API-Key": "provider-secret"},
    )
    assert connector.auth_mode == "custom_headers"
    assert connector.custom_headers == {"X-API-Key": "provider-secret"}


@pytest.mark.parametrize(
    ("headers", "message"),
    [
        ({"Host": "attacker.example"}, "managed by PAMASMMA"),
        ({"Content-Type": "text/plain"}, "managed by PAMASMMA"),
        ({"X-API-Key": "first", "x-api-key": "second"}, "unique"),
        ({"X-API-Key": "token\r\nAuthorization: Bearer injected"}, "control character"),
        ({}, "at least one HTTP header"),
    ],
)
def test_mcp_custom_headers_reject_transport_overrides_and_header_injection(headers, message):
    with pytest.raises(ValueError, match=message):
        McpConnectorCreate(
            name="Invalid custom-header MCP",
            endpoint="https://mcp.vendor.example/mcp",
            auth_mode="custom_headers",
            custom_headers=headers,
        )


def test_mcp_bearer_and_oauth_accept_supplemental_provider_headers():
    bearer = McpConnectorCreate(
        name="Tenant-scoped Bearer MCP",
        endpoint="https://mcp.vendor.example/mcp",
        auth_mode="bearer",
        bearer_token="provider-token",
        custom_headers={"X-Tenant-ID": "tenant-123"},
    )
    oauth = McpConnectorCreate(
        name="Workspace OAuth MCP",
        endpoint="https://mcp.vendor.example/mcp",
        auth_mode="oauth",
        oauth_client_id="client-id",
        oauth_client_secret="client-secret",
        oauth_issuer="https://auth.vendor.example",
        custom_headers={"X-Workspace-ID": "workspace-456"},
    )
    assert bearer.custom_headers == {"X-Tenant-ID": "tenant-123"}
    assert oauth.custom_headers == {"X-Workspace-ID": "workspace-456"}


def test_mcp_supplemental_headers_cannot_override_bearer_authorization():
    with pytest.raises(ValueError, match="Authorization header is managed"):
        McpConnectorCreate(
            name="Bearer MCP with overridden authorization",
            endpoint="https://mcp.vendor.example/mcp",
            auth_mode="bearer",
            bearer_token="provider-token",
            custom_headers={"Authorization": "Basic attacker"},
        )


def test_mcp_custom_headers_cannot_be_combined_with_other_authentication():
    with pytest.raises(ValueError, match="cannot be combined"):
        McpConnectorCreate(
            name="Mixed authentication MCP",
            endpoint="https://mcp.vendor.example/mcp",
            auth_mode="custom_headers",
            bearer_token="do-not-combine",
            custom_headers={"X-API-Key": "provider-secret"},
        )


def test_mcp_provider_adapter_keeps_vendor_requirements_out_of_generic_gateway():
    from app.integrations.mcp_provider_adapters import get_mcp_provider_adapter

    assert get_mcp_provider_adapter("https://mcp.hubspot.com") is not None
    assert get_mcp_provider_adapter("https://tenant.mcp.hubspot.com") is not None
    assert get_mcp_provider_adapter("https://custom.example/mcp") is None


@pytest.mark.asyncio
async def test_mcp_custom_headers_are_encrypted_at_rest_and_not_returned(monkeypatch):
    import json

    import app.integrations.store as store

    captured = {}

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, _statement, params):
            captured.update(params)

        async def commit(self):
            captured["committed"] = True

    monkeypatch.setattr(store, "AsyncSessionLocal", FakeSession)
    monkeypatch.setattr(store, "encrypt_secret", lambda value: "enc:" + value)

    connector = await store.save_mcp_connector(
        "owner-1",
        "Vendor MCP",
        "https://mcp.vendor.example/mcp",
        None,
        True,
        "custom_headers",
        {"X-API-Key": "provider-secret"},
    )

    assert captured["custom_headers"] == "enc:" + json.dumps({"X-API-Key": "provider-secret"})
    assert captured["committed"] is True
    assert "provider-secret" not in str(connector)
    assert connector["auth_mode"] == "custom_headers"


@pytest.mark.asyncio
async def test_mcp_custom_headers_are_sent_without_bearer_reencoding(monkeypatch):
    import json

    import app.integrations.mcp as broker

    connector = {
        "id": "header-connector",
        "endpoint": "https://mcp.vendor.example/mcp",
        "auth_mode": "custom_headers",
        "custom_headers_enc": "encrypted-headers",
        "bearer_token_enc": None,
    }
    monkeypatch.setattr(broker, "_validate_public_mcp_url", AsyncMock())
    monkeypatch.setattr(
        broker,
        "decrypt_secret",
        lambda _value: json.dumps({"X-API-Key": "provider-secret"}),
    )
    captured = {}

    class FakeHTTPClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(broker.httpx2, "AsyncClient", FakeHTTPClient)
    monkeypatch.setattr(
        broker,
        "streamable_http_client",
        lambda *_args, **_kwargs: object(),
    )

    http_client, _transport = await broker._client(connector, "owner-1")

    assert isinstance(http_client, FakeHTTPClient)
    assert captured["headers"] == {"X-API-Key": "provider-secret"}
    assert captured["auth"] is None
    assert captured["follow_redirects"] is False
    assert captured["trust_env"] is False


def test_mcp_oauth_scopes_are_normalized_and_accepted():
    connector = McpConnectorCreate(
        name="Buffer",
        endpoint="https://mcp.buffer.com/mcp",
        auth_mode="oauth",
        oauth_scopes="posts:read   posts:write offline_access",
    )

    assert connector.oauth_scopes == "posts:read posts:write offline_access"


def test_mcp_oauth_scopes_require_oauth_auth_mode():
    with pytest.raises(ValueError, match="require auth_mode='oauth'"):
        McpConnectorCreate(
            name="Bearer MCP",
            endpoint="https://mcp.example.com/mcp",
            auth_mode="bearer",
            oauth_scopes="read",
        )


def test_mcp_oauth_scopes_reject_duplicate_or_invalid_tokens():
    with pytest.raises(ValueError, match="unique, valid"):
        McpConnectorCreate(
            name="Buffer",
            endpoint="https://mcp.buffer.com/mcp",
            auth_mode="oauth",
            oauth_scopes='posts:read posts:read bad"scope',
        )



@pytest.mark.asyncio
async def test_mcp_resource_discovery_serializes_remote_resource_metadata(monkeypatch):
    from types import SimpleNamespace
    from contextlib import asynccontextmanager

    from app.integrations import mcp_capabilities as capabilities

    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "c1", "auth_mode": "none"}),
    )

    class FakeResource:
        uri = "docs://release-notes"
        name = "Release notes"
        mimeType = "text/markdown"

        def model_dump(self, mode, by_alias):
            assert mode == "json"
            assert by_alias is True
            return {"uri": self.uri, "name": self.name, "mimeType": self.mimeType}

    class FakeClient:
        async def list_resources(self):
            return SimpleNamespace(resources=[FakeResource()])

    @asynccontextmanager
    async def connected(*_args, **_kwargs):
        yield FakeClient()

    monkeypatch.setattr(capabilities, "_connected_mcp_client", connected)

    result = await capabilities.discover_resources("user-1", "c1")
    assert result == [
        {"uri": "docs://release-notes", "name": "Release notes", "mimeType": "text/markdown"}
    ]


@pytest.mark.asyncio
async def test_mcp_resource_read_rejects_uri_not_in_current_discovery(monkeypatch):
    from types import SimpleNamespace
    from contextlib import asynccontextmanager

    from app.integrations import mcp_capabilities as capabilities

    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "c1", "auth_mode": "none"}),
    )

    class FakeClient:
        read_calls = 0

        async def list_resources(self):
            return SimpleNamespace(resources=[SimpleNamespace(uri="docs://allowed")])

        async def read_resource(self, uri):
            self.read_calls += 1
            return {"contents": [uri]}

    fake = FakeClient()

    @asynccontextmanager
    async def connected(*_args, **_kwargs):
        yield fake

    monkeypatch.setattr(capabilities, "_connected_mcp_client", connected)

    with pytest.raises(ValueError, match="not present"):
        await capabilities.read_resource("user-1", "c1", "file:///etc/passwd")
    assert fake.read_calls == 0


@pytest.mark.asyncio
async def test_mcp_prompt_get_validates_declared_required_arguments(monkeypatch):
    from types import SimpleNamespace
    from contextlib import asynccontextmanager

    from app.integrations import mcp_capabilities as capabilities

    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "c1", "auth_mode": "none"}),
    )
    prompt = SimpleNamespace(
        name="summarize",
        arguments=[
            SimpleNamespace(name="document_id", required=True),
            SimpleNamespace(name="style", required=False),
        ],
    )

    class FakeClient:
        async def list_prompts(self):
            return SimpleNamespace(prompts=[prompt])

        async def get_prompt(self, name, arguments):
            return {"name": name, "arguments": arguments}

    @asynccontextmanager
    async def connected(*_args, **_kwargs):
        yield FakeClient()

    monkeypatch.setattr(capabilities, "_connected_mcp_client", connected)

    with pytest.raises(ValueError, match="Required prompt arguments"):
        await capabilities.get_prompt("user-1", "c1", "summarize", {})
    with pytest.raises(ValueError, match="undeclared fields"):
        await capabilities.get_prompt(
            "user-1", "c1", "summarize", {"document_id": "doc-1", "admin": "true"}
        )

    result = await capabilities.get_prompt(
        "user-1", "c1", "summarize", {"document_id": "doc-1", "style": "concise"}
    )
    assert result == {
        "name": "summarize",
        "arguments": {"document_id": "doc-1", "style": "concise"},
    }


@pytest.mark.asyncio
async def test_mcp_resource_and_prompt_access_require_oauth_authorization(monkeypatch):
    from app.integrations import mcp_capabilities as capabilities

    monkeypatch.setattr(
        capabilities,
        "get_mcp_connector",
        AsyncMock(return_value={"id": "c1", "auth_mode": "oauth", "oauth_tokens_enc": None}),
    )

    with pytest.raises(PermissionError, match="Authorize this MCP connector"):
        await capabilities.discover_resources("user-1", "c1")
    with pytest.raises(PermissionError, match="Authorize this MCP connector"):
        await capabilities.discover_prompts("user-1", "c1")
