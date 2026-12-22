import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.auth.bootstrap import (
    MAX_TTL_SECONDS,
    MIN_TTL_SECONDS,
    consume_enrollment_token,
    issue_enrollment_token,
)


@pytest.mark.asyncio
async def test_issue_persists_only_hash_and_returns_raw_token():
    with (
        patch(
            "app.auth.bootstrap.get_settings",
            return_value=SimpleNamespace(
                is_persistent=True, founder_user_id="kelson-mwangi-cirvanna"
            ),
        ),
        patch(
            "app.auth.bootstrap.get_auth_status",
            new=AsyncMock(return_value={"setup_required": True}),
        ),
        patch("app.auth.bootstrap.put", new=AsyncMock()) as put,
    ):
        token = await issue_enrollment_token(600)

    assert len(token) >= 40
    put.assert_awaited_once()
    args = put.await_args.args
    assert args[0] == "admin_enrollment"
    assert args[1] == "kelson-mwangi-cirvanna"
    assert args[2] == hashlib.sha256(token.encode()).hexdigest()
    assert args[2] != token
    assert put.await_args.kwargs["ttl"] == 600


@pytest.mark.asyncio
async def test_issue_refuses_when_founder_authentication_is_configured():
    with (
        patch(
            "app.auth.bootstrap.get_settings",
            return_value=SimpleNamespace(
                is_persistent=True, founder_user_id="kelson-mwangi-cirvanna"
            ),
        ),
        patch(
            "app.auth.bootstrap.get_auth_status",
            new=AsyncMock(return_value={"setup_required": False}),
        ),
        patch("app.auth.bootstrap.put", new=AsyncMock()) as put,
    ):
        with pytest.raises(RuntimeError, match="already configured"):
            await issue_enrollment_token()

    put.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("ttl", [MIN_TTL_SECONDS - 1, MAX_TTL_SECONDS + 1, 0, -1])
async def test_issue_rejects_unsafe_expiry(ttl):
    with pytest.raises(ValueError, match="Enrollment TTL"):
        await issue_enrollment_token(ttl)


@pytest.mark.asyncio
async def test_consume_uses_digest_and_database_atomic_match():
    token = "operator-issued-random-token"
    with patch(
        "app.auth.bootstrap.take_if_value",
        new=AsyncMock(return_value=True),
    ) as take:
        assert await consume_enrollment_token("founder", token)

    take.assert_awaited_once_with(
        "admin_enrollment",
        "founder",
        hashlib.sha256(token.encode()).hexdigest(),
    )


@pytest.mark.asyncio
async def test_consume_rejects_empty_or_oversized_token_without_database_access():
    with patch("app.auth.bootstrap.take_if_value", new=AsyncMock()) as take:
        assert not await consume_enrollment_token("founder", "")
        assert not await consume_enrollment_token("founder", "x" * 257)

    take.assert_not_awaited()


@pytest.mark.asyncio
async def test_existing_render_bootstrap_token_is_accepted_only_for_initial_setup():
    from pydantic import SecretStr

    import app.auth.router as auth_router

    settings = SimpleNamespace(
        founder_user_id="founder",
        bootstrap_token=SecretStr("existing-render-secret"),
    )
    with (
        patch.object(auth_router, "settings", settings),
        patch.object(
            auth_router, "get_auth_status",
            new=AsyncMock(return_value={"setup_required": True}),
        ),
        patch.object(
            auth_router, "consume_enrollment_token",
            new=AsyncMock(return_value=False),
        ) as consume,
    ):
        await auth_router._enforce_enrollment_credential("existing-render-secret")

    consume.assert_not_awaited()


@pytest.mark.asyncio
async def test_existing_render_bootstrap_token_is_rejected_after_initial_setup():
    from fastapi import HTTPException
    from pydantic import SecretStr

    import app.auth.router as auth_router

    settings = SimpleNamespace(
        founder_user_id="founder",
        bootstrap_token=SecretStr("existing-render-secret"),
    )
    with (
        patch.object(auth_router, "settings", settings),
        patch.object(
            auth_router, "get_auth_status",
            new=AsyncMock(return_value={"setup_required": False}),
        ),
        patch.object(
            auth_router, "consume_enrollment_token",
            new=AsyncMock(return_value=False),
        ),
    ):
        with pytest.raises(HTTPException) as exc:
            await auth_router._enforce_enrollment_credential("existing-render-secret")

    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_pending_totp_secret_closes_first_time_setup_and_keeps_verification_available():
    from types import SimpleNamespace

    import app.auth.service as auth_service

    with (
        patch.object(auth_service, "settings", SimpleNamespace(is_persistent=False)),
        patch.object(
            auth_service.memory_store,
            "users",
            {"founder": {"totp_secret_enc": "encrypted-secret", "totp_enabled": False}},
        ),
        patch.object(auth_service.memory_store, "webauthn_credentials", set()),
    ):
        status = await auth_service.get_auth_status("founder")

    assert status == {
        "setup_required": False,
        "totp_enabled": False,
        "totp_pending": True,
        "webauthn_registered": False,
    }


@pytest.mark.asyncio
async def test_operator_credential_is_rejected_after_initial_setup_closes():
    from fastapi import HTTPException
    from pydantic import SecretStr

    import app.auth.router as auth_router

    settings = SimpleNamespace(
        founder_user_id="founder",
        bootstrap_token=SecretStr(""),
    )
    with (
        patch.object(auth_router, "settings", settings),
        patch.object(
            auth_router, "get_auth_status",
            new=AsyncMock(return_value={"setup_required": False}),
        ),
        patch.object(
            auth_router, "consume_enrollment_token",
            new=AsyncMock(return_value=True),
        ) as consume,
    ):
        with pytest.raises(HTTPException) as exc:
            await auth_router._enforce_enrollment_credential("previously-issued-fallback")

    assert exc.value.status_code == 409
    consume.assert_not_awaited()



def test_bootstrap_login_token_uses_constant_time_comparison_and_rejects_missing_secret():
    from pydantic import SecretStr

    import app.auth.router as auth_router

    configured = SimpleNamespace(
        bootstrap_token=SecretStr("canonical-secret"),
        legacy_bootstrap_token=SecretStr("existing-render-secret-value"),
    )
    with patch.object(auth_router, "settings", configured):
        assert auth_router._verify_bootstrap_login_token("canonical-secret")
        assert auth_router._verify_bootstrap_login_token("existing-render-secret-value")
        assert not auth_router._verify_bootstrap_login_token("wrong-token")
        assert not auth_router._verify_bootstrap_login_token("")

    with patch.object(
        auth_router,
        "settings",
        SimpleNamespace(bootstrap_token=SecretStr("")),
    ):
        assert not auth_router._verify_bootstrap_login_token("existing-render-secret-value")


def test_bootstrap_token_reads_legacy_render_alias_and_prefers_canonical_name(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PERSISTENCE_MODE", "memory")
    monkeypatch.setenv("SECRET_KEY", "x" * 48)
    monkeypatch.delenv("PAMASMMA_BOOTSTRAP_TOKEN", raising=False)
    monkeypatch.setenv("founder_bootstrap_token", "legacy-founder-secret")

    legacy_settings = Settings(_env_file=None)
    assert legacy_settings.bootstrap_token.get_secret_value() == ""
    assert legacy_settings.legacy_bootstrap_token.get_secret_value() == "legacy-founder-secret"

    monkeypatch.setenv("PAMASMMA_BOOTSTRAP_TOKEN", "canonical-founder-secret")
    canonical_settings = Settings(_env_file=None)
    assert canonical_settings.bootstrap_token.get_secret_value() == "canonical-founder-secret"
    assert canonical_settings.legacy_bootstrap_token.get_secret_value() == "legacy-founder-secret"

    monkeypatch.setenv("PAMASMMA_BOOTSTRAP_TOKEN", "")
    empty_canonical_settings = Settings(_env_file=None)
    assert empty_canonical_settings.bootstrap_token.get_secret_value() == ""
    assert empty_canonical_settings.legacy_bootstrap_token.get_secret_value() == "legacy-founder-secret"
