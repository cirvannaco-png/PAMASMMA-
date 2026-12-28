"""Google-only ordinary-user sign-in and atomic lifetime login accounting."""
from __future__ import annotations

import json
import secrets
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException
from sqlalchemy import text

from app.auth.core import create_auth_session, issue_access_token, issue_refresh_token
from app.config import get_settings
from app.database import engine
from app.postgres_state import put, take
from app.redis_client import delete_session

settings = get_settings()
OAUTH_STATE_NAMESPACE = "ordinary_google_oauth_state"
OAUTH_TICKET_NAMESPACE = "ordinary_google_login_ticket"
OAUTH_STATE_TTL_SECONDS = 600
OAUTH_TICKET_TTL_SECONDS = 120
ORDINARY_LOGIN_LIMIT = 2


def _db_engine():
    if engine is None:
        raise HTTPException(503, "Google sign-in requires persistent PostgreSQL storage.")
    return engine


def _google_config() -> tuple[str, str, str]:
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(503, "Google Sign-In is not configured on the PAMASMMA API.")
    redirect_uri = settings.google_auth_redirect_uri
    if not redirect_uri.startswith("https://") and settings.app_env == "production":
        raise HTTPException(503, "Google Sign-In callback must use HTTPS in production.")
    return settings.google_client_id, settings.google_client_secret, redirect_uri


async def begin_google_sign_in(enrollment_code: str | None) -> str:
    """Create a single-use OAuth state and return Google's consent URL."""
    client_id, _client_secret, redirect_uri = _google_config()
    gate_passed = False
    if enrollment_code is not None:
        supplied = enrollment_code.strip()
        expected = settings.ordinary_user_enrollment_code.get_secret_value()
        if not expected or not secrets.compare_digest(supplied, expected):
            raise HTTPException(401, "Invalid first-time access code.")
        gate_passed = True

    state = secrets.token_urlsafe(32)
    await put(
        OAUTH_STATE_NAMESPACE,
        state,
        json.dumps({"enrollment_gate_passed": gate_passed}),
        OAUTH_STATE_TTL_SECONDS,
    )
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": secrets.token_urlsafe(24),
        "prompt": "select_account",
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)


async def complete_google_callback(
    code: str | None,
    state: str,
    error: str | None,
) -> str:
    """Consume state, exchange Google's code, and issue a short-lived login ticket."""
    state_raw = await take(OAUTH_STATE_NAMESPACE, state)
    if not state_raw:
        raise HTTPException(400, "Google sign-in state is invalid, expired, or already used.")
    state_data = json.loads(state_raw)
    if error:
        raise HTTPException(401, "Google sign-in was cancelled or denied.")
    if not code:
        raise HTTPException(400, "Google authorization code is missing.")

    client_id, client_secret, redirect_uri = _google_config()
    async with httpx.AsyncClient(timeout=25) as client:
        token_response = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if token_response.is_error:
            raise HTTPException(502, "Google authorization-code exchange failed.")
        token_data = token_response.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(502, "Google did not return an access token.")
        identity_response = await client.get(
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if identity_response.is_error:
            raise HTTPException(502, "Google identity verification failed.")
        identity = identity_response.json()

    subject = str(identity.get("sub") or "").strip()
    email = str(identity.get("email") or "").strip().lower()
    email_verified = identity.get("email_verified") is True
    if not subject or not email or not email_verified:
        raise HTTPException(403, "A verified Google email identity is required.")

    ticket = secrets.token_urlsafe(32)
    await put(
        OAUTH_TICKET_NAMESPACE,
        ticket,
        json.dumps({
            "google_subject": subject,
            "google_email": email,
            "enrollment_gate_passed": bool(state_data.get("enrollment_gate_passed")),
        }),
        OAUTH_TICKET_TTL_SECONDS,
    )
    return ticket


async def exchange_google_login_ticket(ticket: str) -> dict[str, Any]:
    """Consume a Google ticket and atomically grant one of two lifetime logins."""
    if not ticket or len(ticket) > 256:
        raise HTTPException(401, "Google sign-in ticket is invalid or expired.")
    raw = await take(OAUTH_TICKET_NAMESPACE, ticket)
    if not raw:
        raise HTTPException(401, "Google sign-in ticket is invalid, expired, or already used.")
    identity = json.loads(raw)
    subject = identity["google_subject"]
    email = identity["google_email"]
    gate_passed = bool(identity.get("enrollment_gate_passed"))

    # The configured founder's verified Google identity is exempt from the
    # ordinary-user quota and maps to the existing founder principal.
    if email.casefold() == settings.founder_username.casefold():
        user_id = settings.founder_user_id
        session_id = await create_auth_session(user_id, {"method": "google", "role": "founder"})
        return _issue_tokens(user_id, session_id)

    user_id = f"google:{subject}"
    session_id = await create_auth_session(user_id, {"method": "google", "role": "ordinary"})
    try:
        async with _db_engine().begin() as conn:
            result = await conn.execute(
                text("""
                    INSERT INTO pamasmma_users (
                        id, user_key, username, google_subject, google_email,
                        account_type, successful_login_count, is_active,
                        created_at, updated_at, last_login_at
                    )
                    VALUES (
                        uuid_generate_v4(), :user_key, :email, :subject, :email,
                        'ordinary', 1, true, now(), now(), now()
                    )
                    ON CONFLICT (google_subject) DO UPDATE
                    SET successful_login_count =
                            pamasmma_users.successful_login_count + 1,
                        google_email = EXCLUDED.google_email,
                        last_login_at = now(),
                        updated_at = now()
                    WHERE pamasmma_users.account_type = 'ordinary'
                      AND pamasmma_users.is_active = true
                      AND pamasmma_users.successful_login_count < :login_limit
                    RETURNING user_key, successful_login_count
                """),
                {
                    "user_key": user_id,
                    "email": email,
                    "subject": subject,
                    "login_limit": ORDINARY_LOGIN_LIMIT,
                },
            )
            row = result.mappings().first()
            if row is None:
                # A new identity is created only after the one-time enrollment
                # gate; returning identities are handled by the same upsert.
                exists = await conn.scalar(
                    text("SELECT 1 FROM pamasmma_users WHERE google_subject=:subject"),
                    {"subject": subject},
                )
                if exists:
                    raise HTTPException(
                        403,
                        "This account has used its two successful logins. Access is exhausted.",
                    )
                if not gate_passed:
                    raise HTTPException(
                        403,
                        "First-time access requires the temporary enrollment code before Google Sign-In.",
                    )
                # The conflict clause also handles simultaneous first-time
                # attempts for the same Google subject without exceeding 2.
                result = await conn.execute(
                    text("""
                        INSERT INTO pamasmma_users (
                            id, user_key, username, google_subject, google_email,
                            account_type, successful_login_count, is_active,
                            created_at, updated_at, last_login_at
                        )
                        VALUES (
                            uuid_generate_v4(), :user_key, :email, :subject, :email,
                            'ordinary', 1, true, now(), now(), now()
                        )
                        ON CONFLICT (google_subject) DO UPDATE
                        SET successful_login_count =
                                pamasmma_users.successful_login_count + 1,
                            last_login_at = now(),
                            updated_at = now()
                        WHERE pamasmma_users.account_type = 'ordinary'
                          AND pamasmma_users.is_active = true
                          AND pamasmma_users.successful_login_count < :login_limit
                        RETURNING user_key, successful_login_count
                    """),
                    {
                        "user_key": user_id,
                        "email": email,
                        "subject": subject,
                        "login_limit": ORDINARY_LOGIN_LIMIT,
                    },
                )
                row = result.mappings().first()
                if row is None:
                    raise HTTPException(
                        403,
                        "This account has used its two successful logins. Access is exhausted.",
                    )
            if row["user_key"] != user_id:
                raise HTTPException(403, "Google identity is not linked to this account.")
    except Exception:
        await delete_session(session_id)
        raise

    return _issue_tokens(user_id, session_id)


def _issue_tokens(user_id: str, session_id: str) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "access_token": issue_access_token(user_id, session_id),
        "refresh_token": issue_refresh_token(user_id, session_id),
        "token_type": "bearer",
        "expires_in": settings.jwt_access_token_expire_minutes * 60,
    }
