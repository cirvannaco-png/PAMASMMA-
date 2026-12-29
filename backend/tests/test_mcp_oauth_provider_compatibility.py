"""Regression coverage for MCP OAuth registration compatibility and flow status."""
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

import app.integrations.mcp as mcp_module


@pytest.mark.asyncio
async def test_persisted_hubspot_client_credentials_are_issuer_bound(monkeypatch):
    """HubSpot's pre-registered MCP connector must bypass automatic registration."""
    payload = {
        "client_id": "hubspot-issued-client-id",
        "client_secret": "hubspot-issued-client-secret",
        "issuer": "https://mcp.hubspot.com",
        "client_name": "HubSpot CRM",
        "application_type": "web",
        "redirect_uris": [
            "https://pamasmma-api-free.onrender.com/api/v1/integrations/mcp/oauth/cimd/callback"
        ],
        "token_endpoint_auth_method": "client_secret_post",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }
    monkeypatch.setattr(
        mcp_module,
        "get_mcp_connector",
        AsyncMock(return_value={"oauth_client_info_enc": "encrypted-client-info"}),
    )
    monkeypatch.setattr(mcp_module, "decrypt_secret", lambda _value: json.dumps(payload))

    storage = mcp_module._PersistentOAuthStorage("owner-1", "hubspot-connector")
    client_info = await storage.get_client_info()

    assert client_info is not None
    assert client_info.client_id == "hubspot-issued-client-id"
    assert client_info.client_secret == "hubspot-issued-client-secret"
    assert client_info.issuer == "https://mcp.hubspot.com"
    assert client_info.token_endpoint_auth_method == "client_secret_post"



def test_oauth_client_uses_web_application_metadata_and_optional_cimd(monkeypatch):
    captured = {}

    def fake_provider(**kwargs):
        captured.update(kwargs)
        return "provider"

    monkeypatch.setattr(mcp_module, "OAuthClientProvider", fake_provider)
    monkeypatch.setattr(
        mcp_module.settings,
        "mcp_oauth_redirect_uri",
        "https://pamasmma.example/api/v1/integrations/mcp/oauth/cimd/callback",
    )
    monkeypatch.setattr(
        mcp_module.settings,
        "mcp_oauth_client_metadata_url",
        "https://pamasmma.example/api/v1/integrations/mcp/oauth/client-metadata.json",
    )

    provider = mcp_module._oauth_client(
        {"id": "connector-1", "endpoint": "https://mcp.example.com/mcp"},
        "owner-1",
        None,
    )

    assert provider == "provider"
    assert captured["client_metadata"].application_type == "web"
    assert captured["client_metadata"].token_endpoint_auth_method == "none"
    assert captured["client_metadata"].grant_types == ["authorization_code", "refresh_token"]
    assert str(captured["client_metadata"].redirect_uris[0]) == "https://pamasmma.example/api/v1/integrations/mcp/oauth/cimd/callback"
    assert captured["client_metadata"].response_types == ["code"]
    assert captured["client_metadata_url"] == (
        "https://pamasmma.example/api/v1/integrations/mcp/oauth/client-metadata.json"
    )


@pytest.mark.asyncio
async def test_oauth_callback_is_accepted_across_api_instances(monkeypatch):
    stored = {}

    async def cache_pop(_key):
        return {
            "user_id": "owner-1",
            "connector_id": "connector-1",
            "flow_id": "flow-1",
            "connector_updated_at": "2026-12-24T08:00:00+00:00",
        }

    async def cache_get(_key):
        return None

    async def cache_set(key, value, ttl=None):
        stored[key] = (value, ttl)

    monkeypatch.setattr(mcp_module, "cache_pop", cache_pop)
    monkeypatch.setattr(mcp_module, "cache_get", cache_get)
    connector_lookup = AsyncMock(return_value={
        "id": "connector-1",
        "updated_at": datetime(2026, 12, 24, 8, 0, tzinfo=UTC),
    })
    # Patch the function's actual global lookup as well as the module attribute;
    # this keeps the test independent of import/re-export aliasing.
    monkeypatch.setitem(
        mcp_module.receive_oauth_callback.__globals__,
        "get_mcp_connector",
        connector_lookup,
    )
    monkeypatch.setattr(mcp_module, "get_mcp_connector", connector_lookup)
    monkeypatch.setattr(mcp_module, "cache_set", cache_set)
    monkeypatch.setattr(mcp_module, "_oauth_tasks", {})
    monkeypatch.setattr(mcp_module, "_oauth_task_connectors", {})

    result = await mcp_module.receive_oauth_callback(
        "authorization-code", "secure-state", "https://issuer.example", None
    )

    assert result["status"] == "callback_received"
    assert stored["integration:mcp:oauth:callback:secure-state"][0]["code"] == "authorization-code"
    assert stored["integration:mcp:oauth:result:flow-1"][0]["stage"] == "exchanging_token"


@pytest.mark.asyncio
async def test_oauth_callback_rejects_cancelled_flow(monkeypatch):
    async def cache_pop(_key):
        return {"user_id": "owner-1", "connector_id": "connector-1", "flow_id": "flow-1"}

    async def cache_get(_key):
        return {"cancelled": True}

    monkeypatch.setattr(mcp_module, "cache_pop", cache_pop)
    monkeypatch.setattr(mcp_module, "cache_get", cache_get)

    with pytest.raises(ValueError, match="cancelled"):
        await mcp_module.receive_oauth_callback(
            "authorization-code", "secure-state", None, None
        )


@pytest.mark.asyncio
async def test_oauth_flow_status_is_scoped_to_owner_and_connector(monkeypatch):
    async def cache_get(_key):
        return {
            "status": "failed",
            "category": "registration_failed",
            "error_type": "OAuthRegistrationError",
            "message": "Provider registration failed.",
            "user_id": "owner-1",
            "connector_id": "connector-1",
        }

    monkeypatch.setattr(mcp_module, "cache_get", cache_get)
    result = await mcp_module.get_oauth_flow_status(
        "owner-1", "connector-1", "flow-1"
    )
    assert result["status"] == "failed"
    assert result["category"] == "registration_failed"
    assert "user_id" not in result
    assert result["callback_url"] == mcp_module.settings.mcp_oauth_redirect_uri
    assert "dynamic_client_registration" in result["registration_methods"]

    with pytest.raises(ValueError, match="not found"):
        await mcp_module.get_oauth_flow_status(
            "other-owner", "connector-1", "flow-1"
        )


@pytest.mark.asyncio
async def test_oauth_flow_status_reports_pending_without_result(monkeypatch):
    async def cache_get(_key):
        return None

    monkeypatch.setattr(mcp_module, "cache_get", cache_get)
    result = await mcp_module.get_oauth_flow_status(
        "owner-1", "connector-1", "flow-1"
    )
    assert result["status"] == "pending"
    assert result["connector_id"] == "connector-1"
    assert result["callback_url"] == mcp_module.settings.mcp_oauth_redirect_uri



@pytest.mark.parametrize(
    ("error_type", "message", "status", "expected_category"),
    [
        (
            "OAuthRegistrationError",
            "Registration failed: 404 provider route not found",
            404,
            "registration_endpoint_unavailable",
        ),
        (
            "OAuthRegistrationError",
            "Registration failed: 400 invalid_client_metadata",
            400,
            "client_metadata_rejected",
        ),
        (
            "OAuthTokenError",
            "token exchange failed",
            401,
            "token_exchange_failed",
        ),
    ],
)
def test_oauth_failure_details_are_actionable_and_safe(
    error_type, message, status, expected_category
):
    error_class = type(error_type, (Exception,), {})
    error = error_class(message)
    error.response = type("FakeResponse", (), {"status_code": status})()

    category, safe_message, http_status = mcp_module._oauth_failure_details(error)

    assert category == expected_category
    assert safe_message
    assert message not in safe_message
    assert http_status == status


@pytest.mark.parametrize(
    ("error_text", "status", "expected_category", "message_fragment"),
    [
        ("invalid_client: client authentication failed", 401, "invalid_client", "client ID"),
        ("redirect_uri_mismatch", 400, "redirect_uri_mismatch", "exactly match"),
        ("access_denied", 400, "consent_denied", "declined authorization"),
        ("invalid_scope", 400, "invalid_scope", "scopes"),
        ("unsupported_grant_type", 400, "unsupported_grant_type", "grant"),
        ("PKCE code_verifier rejected", 400, "pkce_rejected", "PKCE"),
        ("issuer mismatch", 400, "issuer_mismatch", "issuer"),
    ],
)
def test_oauth_failure_details_classifies_provider_protocol_errors(
    error_text, status, expected_category, message_fragment
):
    error = type("OAuthProviderError", (Exception,), {})(error_text)
    error.response = type("FakeResponse", (), {"status_code": status})()

    category, safe_message, http_status = mcp_module._oauth_failure_details(error)

    assert category == expected_category
    assert message_fragment.lower() in safe_message.lower()
    assert error_text not in safe_message
    assert http_status == status


def test_oauth_failure_details_classifies_host_allowlist_blocks_safely():
    error = ValueError("MCP endpoint host is not in MCP_ALLOWED_HOSTS.")
    category, safe_message, status = mcp_module._oauth_failure_details(error)
    assert category == "legacy_egress_policy_error"
    assert "older MCP host-allowlist path" in safe_message
    assert status is None


def test_oauth_failure_details_extract_status_from_sdk_error_text():
    error = type("OAuthRegistrationError", (Exception,), {})(
        "Registration failed: 404 provider route not found"
    )
    category, safe_message, status = mcp_module._oauth_failure_details(error)

    assert category == "registration_endpoint_unavailable"
    assert "client ID" in safe_message
    assert status == 404


@pytest.mark.asyncio
async def test_oauth_start_waits_for_authorization_url_not_initial_pending(monkeypatch):
    """The queued pending record must not short-circuit discovery before redirect."""
    cache = {}
    ready_polls = 0

    async def cache_set(key, value, ttl=None):
        cache[key] = value

    async def cache_get(key):
        return cache.get(key)

    async def cache_pop(key):
        nonlocal ready_polls
        if key.endswith(":ready:flow-race"):
            ready_polls += 1
        return cache.pop(key, None)

    async def run_flow(_user_id, _connector_id, flow_id):
        await cache_set(
            f"integration:mcp:oauth:ready:{flow_id}",
            {
                "authorization_url": "https://provider.example/authorize?state=opaque",
                "state": "opaque",
            },
        )

    monkeypatch.setattr(
        mcp_module,
        "get_mcp_connector",
        AsyncMock(return_value={
            "id": "connector-1",
            "auth_mode": "oauth",
            "endpoint": "https://mcp.example.com/mcp",
            "enabled": True,
        }),
    )
    monkeypatch.setattr(mcp_module, "validate_mcp_endpoint", lambda _endpoint: None)
    monkeypatch.setattr(mcp_module, "cache_set", cache_set)
    monkeypatch.setattr(mcp_module, "cache_get", cache_get)
    monkeypatch.setattr(mcp_module, "cache_pop", cache_pop)
    monkeypatch.setattr(mcp_module, "_run_oauth_flow", run_flow)
    monkeypatch.setattr(mcp_module, "uuid4", lambda: type("FlowId", (), {"hex": "flow-race"})())
    monkeypatch.setattr(mcp_module, "_oauth_tasks", {})
    monkeypatch.setattr(mcp_module, "_oauth_task_connectors", {})

    result = await mcp_module.begin_oauth_authorization("owner-1", "connector-1")

    assert result["status"] == "authorization_required"
    assert result["flow_id"] == "flow-race"
    assert result["authorization_url"].startswith("https://provider.example/authorize")
    assert ready_polls >= 2


@pytest.mark.asyncio
async def test_oauth_authorization_url_is_validated_before_browser_redirect(monkeypatch):
    captured = {}

    def fake_provider(**kwargs):
        captured.update(kwargs)
        return "provider"

    validate_target = AsyncMock()
    monkeypatch.setattr(mcp_module, "OAuthClientProvider", fake_provider)
    monkeypatch.setattr(mcp_module, "_validate_public_mcp_url", validate_target)
    monkeypatch.setattr(mcp_module, "cache_set", AsyncMock())

    mcp_module._oauth_client(
        {"id": "connector-1", "endpoint": "https://mcp.example.com/mcp"},
        "owner-1",
        "flow-1",
    )
    await captured["redirect_handler"](
        "https://identity.example.com/authorize?state=opaque"
    )

    validate_target.assert_awaited_once_with(
        "https://identity.example.com/authorize?state=opaque"
    )


@pytest.mark.asyncio
async def test_oauth_authorization_url_rejects_private_destination(monkeypatch):
    captured = {}

    def fake_provider(**kwargs):
        captured.update(kwargs)
        return "provider"

    async def reject_private(_url):
        raise ValueError("MCP endpoint resolves to a private, local, link-local, or reserved address.")

    cache_write = AsyncMock()
    monkeypatch.setattr(mcp_module, "OAuthClientProvider", fake_provider)
    monkeypatch.setattr(mcp_module, "_validate_public_mcp_url", reject_private)
    monkeypatch.setattr(mcp_module, "cache_set", cache_write)

    mcp_module._oauth_client(
        {"id": "connector-1", "endpoint": "https://mcp.example.com/mcp"},
        "owner-1",
        "flow-1",
    )

    with pytest.raises(ValueError, match="private"):
        await captured["redirect_handler"](
            "https://127.0.0.1/authorize?state=opaque"
        )

    cache_write.assert_not_awaited()



@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (404, True),
        (405, True),
        (406, True),
        (415, True),
        (501, True),
        (401, False),
        (403, False),
        (500, False),
    ],
)
def test_legacy_sse_fallback_only_for_transport_negotiation_errors(status, expected):
    error = RuntimeError("MCP transport request failed")
    request = type("FakeRequest", (), {"url": "https://mcp.example.com/mcp"})()
    error.response = type(
        "FakeResponse",
        (),
        {"status_code": status, "request": request},
    )()

    assert (
        mcp_module._is_transport_compatibility_error(
            error, "https://mcp.example.com/mcp"
        )
        is expected
    )


def test_legacy_sse_fallback_detects_nested_method_not_allowed():
    inner = RuntimeError("405 Method Not Allowed")
    wrapped = RuntimeError("MCP session initialization failed")
    wrapped.__cause__ = inner

    assert mcp_module._is_transport_compatibility_error(
        wrapped, "https://mcp.example.com/mcp"
    )


def test_oauth_registration_404_does_not_trigger_sse_fallback():
    error = type("OAuthRegistrationError", (Exception,), {})(
        "OAuth registration failed"
    )
    request = type(
        "FakeRequest", (), {"url": "https://auth.example.com/register"}
    )()
    error.response = type(
        "FakeResponse",
        (),
        {"status_code": 404, "request": request},
    )()

    assert not mcp_module._is_transport_compatibility_error(
        error, "https://mcp.example.com/mcp"
    )

def test_oauth_registration_priority_prefers_cimd_before_legacy_dcr(monkeypatch):
    monkeypatch.setattr(
        mcp_module.settings,
        "mcp_oauth_client_metadata_url",
        "https://pamasmma.example/api/v1/integrations/mcp/oauth/client-metadata.json",
    )

    async def cache_get(_key):
        return None

    monkeypatch.setattr(mcp_module, "cache_get", cache_get)

    import asyncio
    result = asyncio.run(
        mcp_module.get_oauth_flow_status("owner-1", "connector-1", "flow-missing")
    )

    assert result["registration_methods"] == [
        "pre_registered_client",
        "client_id_metadata_document",
        "dynamic_client_registration",
    ]



def test_oauth_failure_details_classifies_wrapped_registration_errors():
    inner = type("OAuthRegistrationError", (Exception,), {})(
        "Registration failed: 404 endpoint unavailable"
    )
    wrapped = RuntimeError("MCP authorization discovery failed")
    wrapped.__cause__ = inner

    category, safe_message, status = mcp_module._oauth_failure_details(wrapped)

    assert category == "registration_endpoint_unavailable"
    assert "client ID" in safe_message
    assert status == 404
    assert str(inner) not in safe_message


def test_exception_chain_is_bounded_and_deduplicated():
    error = RuntimeError("outer")
    cause = ValueError("inner")
    error.__cause__ = cause
    cause.__cause__ = error

    chain = mcp_module._exception_chain(error)

    assert chain == [error, cause]


def test_oauth_client_uses_connector_requested_scopes():
    provider = mcp_module._oauth_client(
        {
            "id": "connector-with-scopes",
            "endpoint": "https://mcp.example.com/mcp",
            "oauth_scopes": "posts:read posts:write offline_access",
        },
        "test-user",
        None,
    )

    assert provider.context.client_metadata.scope == (
        "posts:read posts:write offline_access"
    )


def test_oauth_client_uses_connector_requested_scopes():
    provider = mcp_module._oauth_client(
        {
            "id": "connector-with-scopes",
            "endpoint": "https://mcp.example.com/mcp",
            "oauth_scopes": "posts:read posts:write offline_access",
        },
        "test-user",
        None,
    )

    assert provider.context.client_metadata.scope == (
        "posts:read posts:write offline_access"
    )
