"""MCP OAuth credentials without issuer bindings must never be reused."""
import json

import pytest

import app.integrations.mcp as mcp_module
from app.integrations.contracts import McpConnectorCreate


def test_static_oauth_client_requires_exact_issuer():
    with pytest.raises(ValueError, match="exact authorization-server issuer"):
        McpConnectorCreate(
            name="Static provider",
            endpoint="https://mcp.example.com/mcp",
            auth_mode="oauth",
            oauth_client_id="client-id",
            oauth_client_secret="client-secret",
        )


def test_static_oauth_client_accepts_explicit_issuer():
    connector = McpConnectorCreate(
        name="Static provider",
        endpoint="https://mcp.example.com/mcp",
        auth_mode="oauth",
        oauth_client_id="client-id",
        oauth_client_secret="client-secret",
        oauth_issuer="https://auth.example.com/",
    )
    assert connector.oauth_issuer == "https://auth.example.com/"


@pytest.mark.asyncio
async def test_legacy_unbound_client_registration_is_not_reused(monkeypatch):
    monkeypatch.setattr(
        mcp_module,
        "get_mcp_connector",
        lambda *_: _async_value({"oauth_client_info_enc": "encrypted"}),
    )
    monkeypatch.setattr(mcp_module, "decrypt_secret", lambda _value: json.dumps({
        "client_id": "legacy-client",
        "redirect_uris": ["https://app.example.com/callback"],
    }))

    storage = mcp_module._PersistentOAuthStorage("user", "connector")
    assert await storage.get_client_info() is None


@pytest.mark.asyncio
async def test_bound_client_registration_is_reused(monkeypatch):
    monkeypatch.setattr(
        mcp_module,
        "get_mcp_connector",
        lambda *_: _async_value({"oauth_client_info_enc": "encrypted"}),
    )
    monkeypatch.setattr(mcp_module, "decrypt_secret", lambda _value: json.dumps({
        "client_id": "bound-client",
        "redirect_uris": ["https://app.example.com/callback"],
        "issuer": "https://auth.example.com/",
    }))

    storage = mcp_module._PersistentOAuthStorage("user", "connector")
    client_info = await storage.get_client_info()
    assert client_info is not None
    assert client_info.issuer == "https://auth.example.com/"


@pytest.mark.asyncio
async def test_legacy_unbound_refresh_token_is_not_reused(monkeypatch):
    monkeypatch.setattr(
        mcp_module,
        "get_mcp_connector",
        lambda *_: _async_value({
            "oauth_tokens_enc": "encrypted",
            "oauth_client_info_enc": "client-info",
        }),
    )
    monkeypatch.setattr(
        mcp_module,
        "decrypt_secret",
        lambda value: json.dumps(
            {"client_id": "legacy-client", "redirect_uris": ["https://app.example.com/callback"]}
            if value == "client-info"
            else {"access_token": "legacy-access-token", "token_type": "Bearer"}
        ),
    )

    storage = mcp_module._PersistentOAuthStorage("user", "connector")
    assert await storage.get_tokens() is None


@pytest.mark.asyncio
async def test_bound_refresh_token_is_reused(monkeypatch):
    monkeypatch.setattr(
        mcp_module,
        "get_mcp_connector",
        lambda *_: _async_value({
            "oauth_tokens_enc": "encrypted",
            "oauth_client_info_enc": "client-info",
        }),
    )
    monkeypatch.setattr(
        mcp_module,
        "decrypt_secret",
        lambda value: json.dumps(
            {
                "client_id": "bound-client",
                "redirect_uris": ["https://app.example.com/callback"],
                "issuer": "https://auth.example.com/",
            }
            if value == "client-info"
            else {"access_token": "bound-access-token", "token_type": "Bearer"}
        ),
    )

    storage = mcp_module._PersistentOAuthStorage("user", "connector")
    tokens = await storage.get_tokens()
    assert tokens is not None
    assert tokens.access_token == "bound-access-token"


async def _async_value(value):
    return value
