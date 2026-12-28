from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

import app.auth.google_login as google_login


def _settings():
    return SimpleNamespace(
        google_client_id="test-google-client-id",
        google_client_secret="test-google-client-secret",
        google_auth_redirect_uri="https://api.example.test/api/v1/auth/google/callback",
        ordinary_user_enrollment_code=SecretStr("5"),
        app_env="test",
        founder_username="founder@example.test",
        founder_user_id="founder",
        jwt_access_token_expire_minutes=30,
    )


@pytest.mark.asyncio
async def test_first_time_google_login_requires_exact_temporary_digit():
    with (
        patch.object(google_login, "settings", _settings()),
        patch.object(google_login, "_db_engine", return_value=object()),
        patch.object(google_login, "put", new=AsyncMock()) as put,
    ):
        with pytest.raises(HTTPException) as exc:
            await google_login.begin_google_sign_in("6")

    assert exc.value.status_code == 401
    put.assert_not_awaited()


@pytest.mark.asyncio
async def test_google_sign_in_stores_one_time_enrollment_gate_state():
    with (
        patch.object(google_login, "settings", _settings()),
        patch.object(google_login, "_db_engine", return_value=object()),
        patch.object(google_login, "put", new=AsyncMock()) as put,
    ):
        url = await google_login.begin_google_sign_in("5")

    params = parse_qs(urlparse(url).query)
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert params["client_id"] == ["test-google-client-id"]
    assert params["redirect_uri"] == [
        "https://api.example.test/api/v1/auth/google/callback"
    ]
    assert params["scope"] == ["openid email profile"]
    assert len(params["state"][0]) >= 32
    put.assert_awaited_once()
    namespace, state, payload = put.await_args.args
    assert namespace == google_login.OAUTH_STATE_NAMESPACE
    assert state == params["state"][0]
    assert '"enrollment_gate_passed": true' in payload
    assert put.await_args.kwargs["ttl"] == google_login.OAUTH_STATE_TTL_SECONDS


@pytest.mark.asyncio
async def test_returning_google_login_does_not_require_enrollment_digit():
    with (
        patch.object(google_login, "settings", _settings()),
        patch.object(google_login, "_db_engine", return_value=object()),
        patch.object(google_login, "put", new=AsyncMock()) as put,
    ):
        url = await google_login.begin_google_sign_in(None)

    state = parse_qs(urlparse(url).query)["state"][0]
    payload = put.await_args.args[2]
    assert state == put.await_args.args[1]
    assert '"enrollment_gate_passed": false' in payload
