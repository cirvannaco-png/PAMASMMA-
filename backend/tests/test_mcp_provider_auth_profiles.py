"""Provider-specific MCP authentication profiles must reflect upstream support."""

from app.integrations.mcp_catalog import get_mcp_connection_profile


def test_github_custom_host_uses_supported_pat_authentication():
    profile = get_mcp_connection_profile("github")
    assert profile is not None
    endpoint = profile["remote_endpoints"][0]
    assert endpoint["auth_mode"] == "bearer"
    assert "fine-grained" in endpoint["notes"].lower()
    assert "dcr" in endpoint["notes"].lower()


def test_figma_remote_mcp_is_not_offered_before_client_approval():
    profile = get_mcp_connection_profile("figma")
    assert profile is not None
    assert profile["remote_endpoints"] == []
    assert profile["connection_state"] == "provider_restricted"
    assert "waitlist" in profile["endpoint_status"].lower()


def test_buffer_offers_oauth_dcr_and_api_token_fallback():
    profile = get_mcp_connection_profile("buffer")
    assert profile is not None
    endpoints = profile["remote_endpoints"]
    assert [item["auth_mode"] for item in endpoints] == ["oauth", "bearer"]
    assert "dynamic client registration" in endpoints[0]["notes"].lower()
    assert "bearer" in endpoints[1]["notes"].lower()


def test_apify_offers_public_discovery_oauth_and_api_token_paths():
    profile = get_mcp_connection_profile("apify")
    assert profile is not None
    endpoints = profile["remote_endpoints"]
    assert [item["auth_mode"] for item in endpoints] == ["none", "oauth", "bearer"]
    assert "discovery-only" in endpoints[0]["notes"].lower()


def test_hugging_face_uses_encrypted_bearer_token_path():
    profile = get_mcp_connection_profile("huggingface")
    assert profile is not None
    endpoint = profile["remote_endpoints"][0]
    assert endpoint["auth_mode"] == "bearer"
    assert endpoint["endpoint"] == "https://huggingface.co/mcp"
    assert "do not place" in endpoint["notes"].lower()
