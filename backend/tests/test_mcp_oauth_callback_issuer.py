"""OAuth callback issuer-mix-up regression tests."""
import json
from unittest.mock import AsyncMock

import pytest

import app.integrations.mcp as mcp_module


@pytest.mark.asyncio
async def test_callback_rejects_authorization_server_issuer_mixup(monkeypatch):
    monkeypatch.setattr(
        mcp_module,
        "cache_pop",
        AsyncMock(return_value={
            "user_id": "owner-1",
            "connector_id": "connector-1",
            "flow_id": "flow-1",
        }),
    )
    monkeypatch.setattr(mcp_module, "cache_get", AsyncMock(return_value=None))
    monkeypatch.setattr(
        mcp_module,
        "get_mcp_connector",
        AsyncMock(return_value={
            "id": "connector-1",
            "oauth_client_info_enc": "encrypted-client-info",
        }),
    )
    monkeypatch.setattr(
        mcp_module,
        "decrypt_secret",
        lambda _value: json.dumps({
            "client_id": "registered-client",
            "issuer": "https://issuer.expected.example",
            "redirect_uris": ["https://app.example/callback"],
        }),
    )
    cache_set = AsyncMock()
    monkeypatch.setattr(mcp_module, "cache_set", cache_set)

    with pytest.raises(ValueError, match="issuer does not match"):
        await mcp_module.receive_oauth_callback(
            "authorization-code",
            "single-use-state",
            "https://issuer.attacker.example",
            None,
        )

    cache_set.assert_not_awaited()


@pytest.mark.asyncio
async def test_callback_accepts_the_registered_authorization_server_issuer(monkeypatch):
    monkeypatch.setattr(
        mcp_module,
        "cache_pop",
        AsyncMock(return_value={
            "user_id": "owner-1",
            "connector_id": "connector-1",
            "flow_id": "flow-1",
        }),
    )
    monkeypatch.setattr(mcp_module, "cache_get", AsyncMock(return_value=None))
    monkeypatch.setattr(
        mcp_module,
        "get_mcp_connector",
        AsyncMock(return_value={
            "id": "connector-1",
            "oauth_client_info_enc": "encrypted-client-info",
        }),
    )
    monkeypatch.setattr(
        mcp_module,
        "decrypt_secret",
        lambda _value: json.dumps({
            "client_id": "registered-client",
            "issuer": "https://issuer.expected.example",
            "redirect_uris": ["https://app.example/callback"],
        }),
    )
    cache_set = AsyncMock()
    monkeypatch.setattr(mcp_module, "cache_set", cache_set)

    result = await mcp_module.receive_oauth_callback(
        "authorization-code",
        "single-use-state",
        "https://issuer.expected.example",
        None,
    )

    assert result["status"] == "callback_received"
    cache_set.assert_awaited()


@pytest.mark.parametrize(
    ("error_text", "status", "expected_category"),
    [
        ("Protected Resource Metadata discovery failed", 404, "oauth_metadata_discovery_failed"),
        ("HTTP 405 Method Not Allowed", 405, "unsupported_mcp_transport"),
        ("unsupported media type", 415, "unsupported_mcp_transport"),
    ],
)
def test_oauth_diagnostics_distinguish_metadata_and_transport_failures(
    error_text, status, expected_category
):
    error = RuntimeError(error_text)
    error.response = type("FakeResponse", (), {"status_code": status})()

    category, message, returned_status = mcp_module._oauth_failure_details(error)

    assert category == expected_category
    assert message
    assert error_text not in message
    assert returned_status == status


@pytest.mark.asyncio
async def test_callback_accepts_client_registration_persistence_without_config_change(monkeypatch):
    connector = {
        "id": "connector-1",
        "name": "Google Workspace",
        "endpoint": "https://gmailmcp.googleapis.com/mcp/v1",
        "auth_mode": "oauth",
        "oauth_scopes": "https://www.googleapis.com/auth/gmail.readonly",
        "enabled": True,
        "custom_headers_enc": None,
        "oauth_client_info_enc": "encrypted-client-info",
        # DCR/CIMD stores client info and updates this timestamp during the flow.
        "updated_at": "after-client-registration",
    }
    fingerprint = mcp_module._oauth_connector_config_fingerprint(connector)
    monkeypatch.setattr(
        mcp_module,
        "cache_pop",
        AsyncMock(return_value={
            "user_id": "owner-1",
            "connector_id": "connector-1",
            "flow_id": "flow-1",
            "connector_config_fingerprint": fingerprint,
        }),
    )
    monkeypatch.setattr(mcp_module, "cache_get", AsyncMock(return_value=None))
    monkeypatch.setattr(mcp_module, "get_mcp_connector", AsyncMock(return_value=connector))
    monkeypatch.setattr(
        mcp_module,
        "decrypt_secret",
        lambda _value: json.dumps({
            "client_id": "registered-client",
            "issuer": "https://issuer.expected.example",
            "redirect_uris": ["https://app.example/callback"],
        }),
    )
    cache_set = AsyncMock()
    monkeypatch.setattr(mcp_module, "cache_set", cache_set)

    result = await mcp_module.receive_oauth_callback(
        "authorization-code",
        "single-use-state",
        "https://issuer.expected.example",
        None,
    )

    assert result["status"] == "callback_received"
    cache_set.assert_awaited()


@pytest.mark.asyncio
async def test_callback_rejects_connector_configuration_changed_during_authorization(monkeypatch):
    connector = {
        "id": "connector-1",
        "name": "Google Workspace",
        "endpoint": "https://gmailmcp.googleapis.com/mcp/v1",
        "auth_mode": "oauth",
        "oauth_scopes": "https://www.googleapis.com/auth/gmail.readonly",
        "enabled": True,
        "custom_headers_enc": None,
    }
    fingerprint = mcp_module._oauth_connector_config_fingerprint(connector)
    changed = {**connector, "endpoint": "https://drivemcp.googleapis.com/mcp/v1"}
    monkeypatch.setattr(
        mcp_module,
        "cache_pop",
        AsyncMock(return_value={
            "user_id": "owner-1",
            "connector_id": "connector-1",
            "flow_id": "flow-1",
            "connector_config_fingerprint": fingerprint,
        }),
    )
    monkeypatch.setattr(mcp_module, "cache_get", AsyncMock(return_value=None))
    monkeypatch.setattr(mcp_module, "get_mcp_connector", AsyncMock(return_value=changed))

    with pytest.raises(ValueError, match="configuration changed"):
        await mcp_module.receive_oauth_callback(
            "authorization-code",
            "single-use-state",
            None,
            None,
        )
