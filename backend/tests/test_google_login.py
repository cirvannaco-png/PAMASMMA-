import json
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
    namespace, state, payload, ttl = put.await_args.args
    assert namespace == google_login.OAUTH_STATE_NAMESPACE
    assert state == params["state"][0]
    assert '"enrollment_gate_passed": true' in payload
    assert ttl == google_login.OAUTH_STATE_TTL_SECONDS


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



class _FakeResult:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _FakeConnection:
    def __init__(self, row=None):
        self.row = row

    async def execute(self, statement, params=None):
        sql = str(statement)
        if "SELECT user_key" in sql:
            return _FakeResult(self.row.copy() if self.row else None)
        if "UPDATE pamasmma_users" in sql:
            self.row["successful_login_count"] += 1
            self.row["google_email"] = params["email"]
            return _FakeResult(None)
        if "INSERT INTO pamasmma_users" in sql:
            assert "totp_enabled, webauthn_registered" in sql
            assert "'ordinary', 1, true, false, false" in sql
            if self.row is None:
                self.row = {
                    "user_key": params["user_key"],
                    "account_type": "ordinary",
                    "successful_login_count": 1,
                    "is_active": True,
                }
            else:
                self.row["successful_login_count"] += 1
            return _FakeResult(self.row.copy())
        raise AssertionError(f"Unexpected SQL in test: {sql}")


class _FakeTransaction:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class _FakeEngine:
    def __init__(self, connection):
        self.connection = connection

    def begin(self):
        return _FakeTransaction(self.connection)


def _patch_ticket_exchange(monkeypatch, connection, identity):
    monkeypatch.setattr(google_login, "settings", _settings())
    monkeypatch.setattr(google_login, "_db_engine", lambda: _FakeEngine(connection))
    monkeypatch.setattr(
        google_login,
        "take",
        AsyncMock(return_value=json.dumps(identity)),
    )
    monkeypatch.setattr(
        google_login,
        "create_auth_session",
        AsyncMock(return_value="session-1"),
    )
    monkeypatch.setattr(google_login, "issue_access_token", lambda *_: "access-token")
    monkeypatch.setattr(google_login, "issue_refresh_token", lambda *_: "refresh-token")
    monkeypatch.setattr(google_login, "delete_session", AsyncMock())


@pytest.mark.asyncio
async def test_first_google_login_creates_account_with_one_of_two_logins(monkeypatch):
    connection = _FakeConnection()
    _patch_ticket_exchange(
        monkeypatch,
        connection,
        {
            "google_subject": "google-subject-1",
            "google_email": "ordinary@example.test",
            "enrollment_gate_passed": True,
        },
    )

    tokens = await google_login.exchange_google_login_ticket("single-use-ticket")

    assert tokens["user_id"] == "google:google-subject-1"
    assert connection.row["successful_login_count"] == 1
    assert connection.row["account_type"] == "ordinary"


@pytest.mark.asyncio
async def test_second_google_login_reaches_lifetime_limit(monkeypatch):
    connection = _FakeConnection(
        {
            "user_key": "google:google-subject-1",
            "account_type": "ordinary",
            "successful_login_count": 1,
            "is_active": True,
        }
    )
    _patch_ticket_exchange(
        monkeypatch,
        connection,
        {
            "google_subject": "google-subject-1",
            "google_email": "ordinary@example.test",
            "enrollment_gate_passed": False,
        },
    )

    tokens = await google_login.exchange_google_login_ticket("single-use-ticket")

    assert tokens["user_id"] == "google:google-subject-1"
    assert connection.row["successful_login_count"] == 2


@pytest.mark.asyncio
async def test_third_google_login_is_denied_and_session_is_revoked(monkeypatch):
    connection = _FakeConnection(
        {
            "user_key": "google:google-subject-1",
            "account_type": "ordinary",
            "successful_login_count": 2,
            "is_active": True,
        }
    )
    _patch_ticket_exchange(
        monkeypatch,
        connection,
        {
            "google_subject": "google-subject-1",
            "google_email": "ordinary@example.test",
            "enrollment_gate_passed": False,
        },
    )

    with pytest.raises(HTTPException) as exc:
        await google_login.exchange_google_login_ticket("single-use-ticket")

    assert exc.value.status_code == 403
    assert connection.row["successful_login_count"] == 2
    google_login.delete_session.assert_awaited_once_with("session-1")


@pytest.mark.asyncio
async def test_first_google_login_without_enrollment_digit_is_denied(monkeypatch):
    connection = _FakeConnection()
    _patch_ticket_exchange(
        monkeypatch,
        connection,
        {
            "google_subject": "google-subject-1",
            "google_email": "ordinary@example.test",
            "enrollment_gate_passed": False,
        },
    )

    with pytest.raises(HTTPException) as exc:
        await google_login.exchange_google_login_ticket("single-use-ticket")

    assert exc.value.status_code == 403
    assert connection.row is None
    google_login.delete_session.assert_awaited_once_with("session-1")
