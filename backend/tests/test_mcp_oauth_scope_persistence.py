"""Provider scope normalization, persistence and consent metadata regressions."""
import pytest

import app.integrations.mcp as mcp_module
import app.integrations.store as store_module
from app.integrations.contracts import McpConnectorCreate


def test_provider_scope_contract_normalizes_exact_scope_tokens():
    cases = [
        (
            "Buffer",
            "https://mcp.buffer.com/mcp",
            "posts:read   posts:write ideas:read offline_access",
            "posts:read posts:write ideas:read offline_access",
        ),
        (
            "Notion",
            "https://mcp.notion.com/mcp",
            "read_content update_content",
            "read_content update_content",
        ),
        (
            "Generic MCP",
            "https://mcp.vendor.example/mcp",
            "workspace:read workspace:write",
            "workspace:read workspace:write",
        ),
    ]
    for name, endpoint, requested, expected in cases:
        connector = McpConnectorCreate(
            name=name,
            endpoint=endpoint,
            auth_mode="oauth",
            oauth_scopes=requested,
        )
        assert connector.oauth_scopes == expected


@pytest.mark.asyncio
async def test_oauth_scope_is_persisted_in_connector_row(monkeypatch):
    captured = {}

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def execute(self, statement, params):
            captured["sql"] = str(statement)
            captured["params"] = params

        async def commit(self):
            captured["committed"] = True

    monkeypatch.setattr(store_module, "AsyncSessionLocal", Session)
    monkeypatch.setattr(store_module, "encrypt_secret", lambda value: f"enc:{value}")
    result = await store_module.save_mcp_connector(
        "owner-1",
        "Buffer",
        "https://mcp.buffer.com/mcp",
        None,
        True,
        "oauth",
        None,
        "posts:read posts:write offline_access",
    )
    assert captured["committed"] is True
    assert "oauth_scopes" in captured["sql"]
    assert captured["params"]["oauth_scopes"] == "posts:read posts:write offline_access"
    assert result["oauth_scopes"] == captured["params"]["oauth_scopes"]


@pytest.mark.parametrize(
    ("provider", "endpoint", "scopes"),
    [
        (
            "Buffer",
            "https://mcp.buffer.com/mcp",
            "posts:read posts:write ideas:read ideas:write account:read assets:read assets:write offline_access",
        ),
        ("Notion", "https://mcp.notion.com/mcp", "read_content update_content"),
        ("Generic", "https://mcp.vendor.example/mcp", "workspace:read workspace:write"),
    ],
)
def test_provider_specific_scope_is_sent_in_oauth_consent_metadata(
    monkeypatch, provider, endpoint, scopes
):
    captured = {}

    def fake_provider(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(mcp_module, "OAuthClientProvider", fake_provider)
    monkeypatch.setattr(
        mcp_module.settings,
        "mcp_oauth_redirect_uri",
        "https://pamasmma.example/api/v1/integrations/mcp/oauth/cimd/callback",
    )
    monkeypatch.setattr(mcp_module.settings, "mcp_oauth_client_metadata_url", None)
    mcp_module._oauth_client(
        {"id": provider.lower(), "endpoint": endpoint, "oauth_scopes": scopes},
        "owner-1",
        None,
    )
    assert captured["client_metadata"].scope == scopes
    assert captured["client_metadata"].grant_types == [
        "authorization_code",
        "refresh_token",
    ]
    assert captured["client_metadata"].response_types == ["code"]


@pytest.mark.asyncio
async def test_oauth_token_refresh_rotation_is_persisted_encrypted(monkeypatch):
    captured = {}

    async def save_tokens(user_id, connector_id, payload):
        captured.update(
            user_id=user_id,
            connector_id=connector_id,
            payload=payload,
        )

    monkeypatch.setattr(mcp_module, "save_mcp_oauth_tokens", save_tokens)
    storage = mcp_module._PersistentOAuthStorage("owner-1", "connector-1")
    rotated = type(
        "RotatedTokens",
        (),
        {
            "model_dump": lambda self, mode: {
                "access_token": "rotated-access",
                "refresh_token": "rotated-refresh",
                "token_type": "Bearer",
                "expires_in": 3600,
            },
        },
    )()
    await storage.set_tokens(rotated)
    assert captured == {
        "user_id": "owner-1",
        "connector_id": "connector-1",
        "payload": {
            "access_token": "rotated-access",
            "refresh_token": "rotated-refresh",
            "token_type": "Bearer",
            "expires_in": 3600,
        },
    }
