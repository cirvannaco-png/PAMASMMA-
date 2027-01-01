"""Founder authentication must not bypass enrolled factors."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import app.auth.router as auth_router
import app.auth.google_login as google_login


def _request() -> Request:
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/bootstrap/login",
        "headers": [],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
        "scheme": "http",
    })


@pytest.mark.asyncio
async def test_bootstrap_login_is_rejected_after_authenticator_enrollment():
    with (
        patch.object(auth_router, "_enforce_rate_limit", new=AsyncMock()),
        patch.object(auth_router, "_verify_bootstrap_login_token", return_value=True),
        patch.object(
            auth_router,
            "get_auth_status",
            new=AsyncMock(return_value={
                "setup_required": False,
                "totp_enabled": True,
                "totp_pending": False,
                "webauthn_registered": False,
            }),
        ),
        patch.object(auth_router, "create_auth_session", new=AsyncMock()) as create,
    ):
        with pytest.raises(HTTPException) as exc:
            await auth_router.bootstrap_login(
                auth_router.BootstrapLoginRequest(token="valid-bootstrap-token"),
                _request(),
            )

    assert exc.value.status_code == 403
    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_bootstrap_login_remains_available_for_initial_setup():
    with (
        patch.object(auth_router, "_enforce_rate_limit", new=AsyncMock()),
        patch.object(auth_router, "_verify_bootstrap_login_token", return_value=True),
        patch.object(
            auth_router,
            "get_auth_status",
            new=AsyncMock(return_value={"setup_required": True}),
        ),
        patch.object(auth_router, "create_auth_session", new=AsyncMock(return_value="session-id")),
        patch.object(auth_router, "issue_access_token", return_value="access"),
        patch.object(auth_router, "issue_refresh_token", return_value="refresh"),
    ):
        result = await auth_router.bootstrap_login(
            auth_router.BootstrapLoginRequest(token="valid-bootstrap-token"),
            _request(),
        )

    assert result["access_token"] == "access"
    assert result["refresh_token"] == "refresh"


@pytest.mark.asyncio
async def test_founder_google_login_cannot_issue_a_session():
    monkeypatch_settings = SimpleNamespace(
        founder_username="founder@cirvanna.co",
        founder_user_id="founder-user",
    )
    with (
        patch.object(google_login, "settings", monkeypatch_settings),
        patch.object(
            google_login,
            "take",
            new=AsyncMock(return_value=json.dumps({
                "google_subject": "google-subject",
                "google_email": "founder@cirvanna.co",
            })),
        ),
        patch.object(google_login, "create_auth_session", new=AsyncMock()) as create,
    ):
        with pytest.raises(HTTPException) as exc:
            await google_login.exchange_google_login_ticket("single-use-ticket")

    assert exc.value.status_code == 403
    create.assert_not_awaited()
