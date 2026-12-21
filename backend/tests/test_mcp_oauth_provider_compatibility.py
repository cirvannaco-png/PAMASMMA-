"""Regression coverage for MCP OAuth registration compatibility and flow status."""
import pytest

import app.integrations.mcp as mcp_module


def test_oauth_client_uses_web_application_metadata_and_optional_cimd(monkeypatch):
    captured = {}

    def fake_provider(**kwargs):
        captured.update(kwargs)
        return "provider"

    monkeypatch.setattr(mcp_module, "OAuthClientProvider", fake_provider)
    monkeypatch.setattr(
        mcp_module.settings,
        "mcp_oauth_redirect_uri",
        "https://pamasmma.example/api/v1/integrations/mcp/oauth/callback",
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
    assert captured["client_metadata_url"] == (
        "https://pamasmma.example/api/v1/integrations/mcp/oauth/client-metadata.json"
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
    assert result == {"status": "pending", "connector_id": "connector-1"}
