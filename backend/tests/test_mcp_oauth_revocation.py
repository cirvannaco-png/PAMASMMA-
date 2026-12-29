"""Provider-side OAuth revocation tests."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.shared.auth import OAuthToken

import app.integrations.mcp as broker


@pytest.mark.asyncio
async def test_revoke_mcp_oauth_grant_uses_rfc7009_endpoint_and_refresh_token(monkeypatch):
    issuer = "https://auth.vendor.example"
    client_info = SimpleNamespace(
        issuer=issuer,
        client_id="client-123",
        client_secret="client-secret",
        token_endpoint_auth_method="client_secret_basic",
    )
    tokens = SimpleNamespace(
        refresh_token="refresh-token-secret",
        access_token="access-token-secret",
    )

    class FakeStorage:
        def __init__(self, _user_id, _connector_id):
            pass

        async def get_client_info(self):
            return client_info

        async def get_tokens(self):
            return tokens

    captured = {}

    class FakeResponse:
        status_code = 200
        content = json.dumps(
            {
                "issuer": issuer,
                "authorization_endpoint": issuer + "/authorize",
                "token_endpoint": issuer + "/token",
                "revocation_endpoint": issuer + "/revoke",
                "revocation_endpoint_auth_methods_supported": ["client_secret_basic"],
            }
        ).encode()

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url):
            captured["metadata_url"] = url
            return FakeResponse()

        async def post(self, url, *, data, auth):
            captured.update({"revocation_url": url, "form": data, "auth": auth})
            return SimpleNamespace(status_code=200)

    monkeypatch.setattr(broker, "_PersistentOAuthStorage", FakeStorage)
    monkeypatch.setattr(broker, "_McpPinnedTransport", lambda: object())
    monkeypatch.setattr(broker, "_validate_public_mcp_url", AsyncMock())
    monkeypatch.setattr(broker.httpx2, "AsyncClient", lambda **_kwargs: FakeClient())

    result = await broker._revoke_mcp_oauth_grant(
        "owner-1",
        {"id": "connector-1", "endpoint": "https://mcp.vendor.example/mcp"},
    )

    assert result == "revoked"
    assert captured["revocation_url"] == issuer + "/revoke"
    assert captured["form"]["token"] == "refresh-token-secret"
    assert captured["form"]["token_type_hint"] == "refresh_token"
    assert captured["form"]["client_id"] == "client-123"
    assert captured["auth"] == ("client-123", "client-secret")


@pytest.mark.asyncio
async def test_revoke_mcp_oauth_grant_reports_unsupported_when_no_endpoint(monkeypatch):
    issuer = "https://auth.vendor.example"

    class FakeStorage:
        def __init__(self, _user_id, _connector_id):
            pass

        async def get_client_info(self):
            return SimpleNamespace(issuer=issuer, client_id="client-123")

        async def get_tokens(self):
            return SimpleNamespace(refresh_token=None, access_token="access-token")

    class FakeResponse:
        status_code = 200
        content = json.dumps(
            {
                "issuer": issuer,
                "authorization_endpoint": issuer + "/authorize",
                "token_endpoint": issuer + "/token",
            }
        ).encode()

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, _url):
            return FakeResponse()

    monkeypatch.setattr(broker, "_PersistentOAuthStorage", FakeStorage)
    monkeypatch.setattr(broker, "_McpPinnedTransport", lambda: object())
    monkeypatch.setattr(broker.httpx2, "AsyncClient", lambda **_kwargs: FakeClient())

    result = await broker._revoke_mcp_oauth_grant(
        "owner-1",
        {"id": "connector-1", "endpoint": "https://mcp.vendor.example/mcp"},
    )

    assert result == "unsupported"


@pytest.mark.asyncio
async def test_revoke_mcp_oauth_grant_skips_when_not_connected(monkeypatch):
    class FakeStorage:
        def __init__(self, _user_id, _connector_id):
            pass

        async def get_client_info(self):
            return None

        async def get_tokens(self):
            return None

    monkeypatch.setattr(broker, "_PersistentOAuthStorage", FakeStorage)

    result = await broker._revoke_mcp_oauth_grant(
        "owner-1",
        {"id": "connector-1", "endpoint": "https://mcp.vendor.example/mcp"},
    )

    assert result == "not_connected"



@pytest.mark.asyncio
async def test_persistent_oauth_storage_saves_refresh_token_for_sdk_refresh(monkeypatch):
    captured = {}
    save_tokens = AsyncMock(
        side_effect=lambda _user_id, _connector_id, payload: captured.update(payload)
    )
    monkeypatch.setattr(broker, "save_mcp_oauth_tokens", save_tokens)
    storage = broker._PersistentOAuthStorage("owner-1", "connector-1")
    tokens = OAuthToken(
        access_token="short-lived-access",
        refresh_token="long-lived-refresh",
        expires_in=60,
    )

    await storage.set_tokens(tokens)

    assert captured["access_token"] == "short-lived-access"
    assert captured["refresh_token"] == "long-lived-refresh"
    save_tokens.assert_awaited_once()
