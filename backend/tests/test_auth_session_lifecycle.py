"""Regression tests for refresh-token and server-side session lifecycle."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import redis_client


@pytest.mark.asyncio
async def test_session_ttl_covers_refresh_token_lifetime(monkeypatch):
    put = AsyncMock()
    monkeypatch.setattr(
        redis_client,
        "settings",
        SimpleNamespace(
            is_persistent=True,
            redis_session_ttl_seconds=1800,
            jwt_refresh_token_expire_days=7,
        ),
    )
    monkeypatch.setattr(redis_client.state, "put", put)

    await redis_client.set_session("session-id", {"user_id": "founder"})

    put.assert_awaited_once_with(
        "session",
        "session-id",
        json.dumps({"user_id": "founder"}),
        7 * 24 * 60 * 60,
    )


@pytest.mark.asyncio
async def test_configured_longer_session_ttl_is_preserved(monkeypatch):
    put = AsyncMock()
    monkeypatch.setattr(
        redis_client,
        "settings",
        SimpleNamespace(
            is_persistent=True,
            redis_session_ttl_seconds=10 * 24 * 60 * 60,
            jwt_refresh_token_expire_days=7,
        ),
    )
    monkeypatch.setattr(redis_client.state, "put", put)

    await redis_client.set_session("session-id", {"user_id": "founder"})

    assert put.await_args.kwargs["ttl"] == 10 * 24 * 60 * 60


@pytest.mark.asyncio
async def test_consume_session_uses_atomic_postgres_take(monkeypatch):
    take = AsyncMock(return_value=json.dumps({"user_id": "founder"}))
    monkeypatch.setattr(
        redis_client,
        "settings",
        SimpleNamespace(is_persistent=True),
    )
    monkeypatch.setattr(redis_client.state, "take", take)

    result = await redis_client.consume_session("session-id")

    assert result == {"user_id": "founder"}
    take.assert_awaited_once_with("session", "session-id")


@pytest.mark.asyncio
async def test_consume_session_removes_memory_session_once(monkeypatch):
    sessions = {"session-id": {"user_id": "founder"}}
    monkeypatch.setattr(
        redis_client,
        "settings",
        SimpleNamespace(is_persistent=False),
    )
    monkeypatch.setattr(redis_client.memory_store, "sessions", sessions)

    assert await redis_client.consume_session("session-id") == {"user_id": "founder"}
    assert await redis_client.consume_session("session-id") is None


def _request() -> Request:
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/token/refresh",
        "headers": [],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
        "scheme": "http",
    })


@pytest.mark.asyncio
async def test_refresh_consumes_old_session_before_issuing_replacement():
    import app.auth.router as auth_router

    with (
        patch.object(auth_router, "_enforce_rate_limit", new=AsyncMock()),
        patch.object(
            auth_router,
            "decode_token",
            return_value={"type": "refresh", "sub": "founder", "sid": "old-session"},
        ),
        patch.object(
            auth_router,
            "consume_session",
            new=AsyncMock(return_value={"user_id": "founder"}),
        ) as consume,
        patch.object(
            auth_router,
            "create_auth_session",
            new=AsyncMock(return_value="new-session"),
        ) as create,
        patch.object(auth_router, "issue_access_token", return_value="access"),
        patch.object(auth_router, "issue_refresh_token", return_value="refresh"),
    ):
        result = await auth_router.token_refresh(
            auth_router.TokenRefreshRequest(refresh_token="signed-refresh"),
            _request(),
        )

    assert result["access_token"] == "access"
    assert result["refresh_token"] == "refresh"
    consume.assert_awaited_once_with("old-session")
    create.assert_awaited_once()


@pytest.mark.asyncio
async def test_refresh_rejects_session_owned_by_another_user():
    import app.auth.router as auth_router

    with (
        patch.object(auth_router, "_enforce_rate_limit", new=AsyncMock()),
        patch.object(
            auth_router,
            "decode_token",
            return_value={"type": "refresh", "sub": "founder", "sid": "old-session"},
        ),
        patch.object(
            auth_router,
            "consume_session",
            new=AsyncMock(return_value={"user_id": "different-user"}),
        ),
        patch.object(auth_router, "create_auth_session", new=AsyncMock()) as create,
    ):
        with pytest.raises(HTTPException) as exc:
            await auth_router.token_refresh(
                auth_router.TokenRefreshRequest(refresh_token="signed-refresh"),
                _request(),
            )

    assert exc.value.status_code == 401
    create.assert_not_awaited()
