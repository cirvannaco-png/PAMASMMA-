"""
PAMASMMA v4.0.1 — Authentication Router
TOTP enrollment/verification, WebAuthn/FIDO2 and JWT session lifecycle.
"""
import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.auth.bootstrap import consume_enrollment_token
from app.auth.core import (
    begin_webauthn_authentication,
    begin_webauthn_registration,
    complete_webauthn_authentication,
    complete_webauthn_registration,
    create_auth_session,
    decode_token,
    issue_access_token,
    issue_refresh_token,
    revoke_auth_session,
)
from app.auth.dependencies import get_current_user
from app.auth.google_login import (
    begin_google_sign_in,
    complete_google_callback,
    exchange_google_login_ticket,
)
from app.auth.service import (
    TotpAlreadyConfiguredError,
    get_auth_status,
    mark_webauthn_registered,
    setup_totp,
    verify_totp_for_user,
)
from app.config import get_settings
from app.middleware.rate_limit import get_client_ip
from app.redis_client import check_rate_limit, consume_session

log = logging.getLogger(__name__)
settings = get_settings()
router = APIRouter(prefix="/auth", tags=["Authentication"])


class BootstrapLoginRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=256)


class TOTPVerifyRequest(BaseModel):
    user_id: str
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


class TOTPSetupRequest(BaseModel):
    user_id: str
    username: str


class WebAuthnRegistrationVerifyRequest(BaseModel):
    credential: dict


class WebAuthnAuthRequest(BaseModel):
    user_id: str


class WebAuthnAuthVerifyRequest(BaseModel):
    user_id: str
    credential: dict


class TokenRefreshRequest(BaseModel):
    refresh_token: str


class GoogleLoginStartRequest(BaseModel):
    access_code: str | None = Field(default=None, max_length=32)


class GoogleLoginCompleteRequest(BaseModel):
    ticket: str = Field(..., min_length=1, max_length=256)


async def _enforce_rate_limit(request: Request, key: str, limit: int) -> None:
    client_ip = get_client_ip(request)
    allowed, _remaining = await check_rate_limit(
        f"{key}:{client_ip}",
        limit,
        window_seconds=60,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Try again in 60 seconds.",
            headers={
                "Retry-After": "60",
                "X-RateLimit-Remaining": "0",
            },
        )


def _verify_bootstrap_login_token(provided_token: str) -> bool:
    """Compare the submitted founder credential without exposing its value."""
    configured_tokens = (
        settings.bootstrap_token.get_secret_value(),
        getattr(settings, "legacy_bootstrap_token", None).get_secret_value()
        if getattr(settings, "legacy_bootstrap_token", None)
        else "",
    )
    return any(
        bool(configured)
        and len(provided_token) <= 256
        and hmac.compare_digest(provided_token, configured)
        for configured in configured_tokens
    )


async def _enforce_enrollment_credential(provided_token: str | None) -> None:
    """Accept the existing Render token only while first-founder setup is open.

    The legacy secret is never used for ordinary login or later recovery.
    Once TOTP setup succeeds, setup_required becomes false and this path closes.
    Operator-issued short-lived credentials remain available for recovery.
    """
    if not provided_token or len(provided_token) > 256:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or already-used enrollment credential.",
        )

    # Re-check setup state for both credential types. A fallback credential
    # issued earlier must not remain usable after another enrollment path closes
    # first-time setup (for example, a TOTP secret or passkey was configured).
    auth_status = await get_auth_status(settings.founder_user_id)
    if not auth_status["setup_required"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Initial administrator enrollment is already complete.",
        )

    configured_tokens = (
        settings.bootstrap_token.get_secret_value(),
        getattr(settings, "legacy_bootstrap_token", None).get_secret_value()
        if getattr(settings, "legacy_bootstrap_token", None)
        else "",
    )
    if any(
        configured and hmac.compare_digest(provided_token, configured)
        for configured in configured_tokens
    ):
        return

    if await consume_enrollment_token(settings.founder_user_id, provided_token):
        return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid, expired, or already-used enrollment credential.",
    )


def _enforce_founder_identity(user_id: str, username: str | None = None) -> None:
    if user_id != settings.founder_user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Identity not found.")
    if username is not None and username != settings.founder_username:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Identity not found.")


@router.post("/google/start")
async def google_login_start(
    body: GoogleLoginStartRequest,
    request: Request,
) -> dict:
    """Start Google-only sign-in; first-time accounts must submit the temporary code."""
    await _enforce_rate_limit(
        request,
        "ordinary_google_login",
        min(settings.rate_limit_auth_per_minute, 5),
    )
    return {"authorization_url": await begin_google_sign_in(body.access_code)}


@router.get("/google/callback")
async def google_login_callback(
    state: str,
    code: str | None = None,
    error: str | None = None,
):
    """Google OIDC callback; exchange provider response for a one-time app ticket."""
    origin = (
        settings.allowed_origins[0].rstrip("/")
        if settings.allowed_origins
        else "http://localhost:3000"
    )
    try:
        ticket = await complete_google_callback(code, state, error)
        return RedirectResponse(f"{origin}/auth#google_ticket={ticket}", status_code=303)
    except HTTPException as exc:
        from urllib.parse import quote

        message = quote(str(exc.detail))
        return RedirectResponse(f"{origin}/auth#google_error={message}", status_code=303)


@router.post("/google/complete")
async def google_login_complete(
    body: GoogleLoginCompleteRequest,
    request: Request,
) -> dict:
    """Consume a one-time verified Google ticket and issue a PAMASMMA session."""
    await _enforce_rate_limit(
        request,
        "ordinary_google_complete",
        min(settings.rate_limit_auth_per_minute, 5),
    )
    return await exchange_google_login_ticket(body.ticket)


@router.get("/status")
async def authentication_status(
    user_id: str,
    request: Request,
) -> dict:
    """Expose non-sensitive authentication capabilities for the founder login UI."""
    await _enforce_rate_limit(request, "auth_status", settings.rate_limit_auth_per_minute)
    _enforce_founder_identity(user_id)
    return await get_auth_status(user_id)


@router.post("/bootstrap/login")
async def bootstrap_login(body: BootstrapLoginRequest, request: Request) -> dict:
    """Exchange the founder bootstrap credential for a normal server-side session."""
    await _enforce_rate_limit(
        request,
        "bootstrap_login",
        min(settings.rate_limit_auth_per_minute, 5),
    )
    if not _verify_bootstrap_login_token(body.token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid founder access credential.",
        )

    user_id = settings.founder_user_id
    auth_state = await get_auth_status(user_id)
    if not auth_state.get("setup_required", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Founder bootstrap login is disabled after authentication setup. Use your registered TOTP code or passkey.",
        )

    session_id = await create_auth_session(user_id, {"method": "bootstrap"})
    return {
        "access_token": issue_access_token(user_id, session_id),
        "refresh_token": issue_refresh_token(user_id, session_id),
        "token_type": "bearer",
        "expires_in": settings.jwt_access_token_expire_minutes * 60,
    }


@router.post("/totp/setup")
async def totp_setup(
    body: TOTPSetupRequest,
    request: Request,
    x_enrollment_token: str | None = Header(None, alias="X-Enrollment-Token"),
) -> dict:
    """
    First-time founder enrollment.

    The server stores the generated secret encrypted at rest. The secret is
    returned exactly once for QR enrollment; verification never accepts it
    from the client.
    """
    await _enforce_rate_limit(request, "totp_setup", settings.rate_limit_auth_per_minute)
    _enforce_founder_identity(body.user_id, body.username)
    await _enforce_enrollment_credential(x_enrollment_token)

    try:
        secret = await setup_totp(body.user_id, body.username)
    except TotpAlreadyConfiguredError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="TOTP is already configured. Use the authenticated recovery flow.",
        ) from None
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Identity configuration conflicts with the existing account.",
        ) from None

    from app.auth.core import get_totp_uri
    return {
        "secret": secret,
        "uri": get_totp_uri(secret, body.username),
        "issuer": settings.totp_issuer,
    }


@router.post("/totp/verify")
async def totp_verify(body: TOTPVerifyRequest, request: Request) -> dict:
    """Verify the backend-stored TOTP secret and issue a fresh session."""
    await _enforce_rate_limit(request, "totp_verify", settings.rate_limit_auth_per_minute)
    _enforce_founder_identity(body.user_id)

    valid = await verify_totp_for_user(body.user_id, body.code)
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired TOTP code.",
        )

    session_id = await create_auth_session(body.user_id, {"method": "totp"})
    return {
        "access_token": issue_access_token(body.user_id, session_id),
        "refresh_token": issue_refresh_token(body.user_id, session_id),
        "token_type": "bearer",
        "expires_in": settings.jwt_access_token_expire_minutes * 60,
    }


@router.post("/webauthn/register/begin")
async def webauthn_register_begin(current_user: dict = Depends(get_current_user)) -> dict:
    """Begin passkey enrollment from an already authenticated session."""
    _enforce_founder_identity(current_user["user_id"])
    return await begin_webauthn_registration(
        current_user["user_id"],
        settings.founder_username,
    )


@router.post("/webauthn/register/complete")
async def webauthn_register_complete(
    body: WebAuthnRegistrationVerifyRequest,
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Complete passkey enrollment after authenticated TOTP/WebAuthn access."""
    _enforce_founder_identity(current_user["user_id"])
    success = await complete_webauthn_registration(
        current_user["user_id"],
        body.credential,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="WebAuthn registration failed. Challenge expired or invalid.",
        )

    await mark_webauthn_registered(current_user["user_id"])
    return {"status": "registered"}


@router.post("/webauthn/authenticate/begin")
async def webauthn_auth_begin(
    body: WebAuthnAuthRequest,
    request: Request,
) -> dict:
    """Begin passkey authentication for the configured founder identity."""
    await _enforce_rate_limit(request, "webauthn_auth", settings.rate_limit_auth_per_minute)
    _enforce_founder_identity(body.user_id)

    options = await begin_webauthn_authentication(body.user_id)
    if not options:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No WebAuthn credential registered for this user.",
        )
    return options


@router.post("/webauthn/authenticate/complete")
async def webauthn_auth_complete(
    body: WebAuthnAuthVerifyRequest,
    request: Request,
) -> dict:
    """Complete passkey authentication and create a server-side session."""
    await _enforce_rate_limit(request, "webauthn_auth", settings.rate_limit_auth_per_minute)
    _enforce_founder_identity(body.user_id)

    success = await complete_webauthn_authentication(
        body.user_id,
        body.credential,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="WebAuthn authentication failed.",
        )

    session_id = await create_auth_session(body.user_id, {"method": "webauthn"})
    return {
        "access_token": issue_access_token(body.user_id, session_id),
        "refresh_token": issue_refresh_token(body.user_id, session_id),
        "token_type": "bearer",
        "expires_in": settings.jwt_access_token_expire_minutes * 60,
    }


@router.post("/token/refresh")
async def token_refresh(
    body: TokenRefreshRequest,
    request: Request,
) -> dict:
    """Validate, rotate and revoke the exact server-side refresh session."""
    await _enforce_rate_limit(request, "token_refresh", 10)

    try:
        payload = decode_token(body.refresh_token)
        if payload.get("type") != "refresh":
            raise ValueError("Not a refresh token")
        user_id = str(payload["sub"])
        old_session_id = str(payload["sid"])
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        ) from None

    # Consume the old session atomically: concurrent requests carrying the
    # same refresh token cannot both rotate it into separate live sessions.
    session = await consume_session(old_session_id)
    if not session or session.get("user_id") != user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session is expired, revoked, or already rotated.",
        )
    new_session_id = await create_auth_session(
        user_id,
        {"method": "refresh", "rotated_from": old_session_id},
    )
    return {
        "access_token": issue_access_token(user_id, new_session_id),
        "refresh_token": issue_refresh_token(user_id, new_session_id),
        "token_type": "bearer",
        "expires_in": settings.jwt_access_token_expire_minutes * 60,
    }


@router.post("/logout")
async def logout(current_user: dict = Depends(get_current_user)) -> dict:
    await revoke_auth_session(current_user["session_id"])
    return {"status": "logged_out"}
