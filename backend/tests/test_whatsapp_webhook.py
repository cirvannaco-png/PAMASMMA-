"""Security and normalization tests for WhatsApp webhook ingress."""
import hashlib
import hmac

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.social.whatsapp import webhook
from app.social.whatsapp.security import (
    extract_inbound_messages,
    parse_webhook_json,
    verify_meta_signature,
)


def test_meta_signature_accepts_exact_raw_body() -> None:
    body = b'{"object":"whatsapp_business_account"}'
    digest = hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
    assert verify_meta_signature(body, f"sha256={digest}", "app-secret")


def test_meta_signature_rejects_wrong_secret_and_malformed_header() -> None:
    body = b'{"object":"whatsapp_business_account"}'
    digest = hmac.new(b"other-secret", body, hashlib.sha256).hexdigest()
    assert not verify_meta_signature(body, f"sha256={digest}", "app-secret")
    assert not verify_meta_signature(body, "sha1=deadbeef", "app-secret")
    assert not verify_meta_signature(body, None, "app-secret")


def test_extract_inbound_messages_ignores_status_only_events() -> None:
    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "metadata": {"phone_number_id": "123"},
                    "statuses": [{"id": "wamid.status"}],
                }
            }]
        }]
    }
    assert extract_inbound_messages(payload) == []


def test_extract_inbound_messages_normalizes_message_identity() -> None:
    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "metadata": {"phone_number_id": "123"},
                    "messages": [{
                        "id": "wamid.abc",
                        "from": "254700000000",
                        "type": "text",
                        "text": {"body": "Hello"},
                    }],
                }
            }]
        }]
    }
    messages = extract_inbound_messages(payload)
    assert len(messages) == 1
    assert messages[0]["provider_message_id"] == "wamid.abc"
    assert messages[0]["sender_wa_id"] == "254700000000"
    assert messages[0]["message_payload"]["text"]["body"] == "Hello"


def test_parse_webhook_json_requires_object() -> None:
    assert parse_webhook_json(b'{"entry": []}') == {"entry": []}
    with pytest.raises(ValueError):
        parse_webhook_json(b"[]")
    with pytest.raises(ValueError):
        parse_webhook_json(b"{broken")


def test_parse_webhook_json_rejects_oversized_payload() -> None:
    from app.social.whatsapp.security import MAX_WEBHOOK_BYTES

    with pytest.raises(ValueError, match="1 MiB"):
        parse_webhook_json(b" " * (MAX_WEBHOOK_BYTES + 1))


@pytest.mark.asyncio
async def test_meta_get_verification_returns_challenge_only_for_configured_token(monkeypatch) -> None:
    monkeypatch.setattr(
        webhook,
        "get_settings",
        lambda: type("Settings", (), {
            "social_whatsapp_webhook_verify_token": SecretStr("verify-token")
        })(),
    )
    response = await webhook.verify_whatsapp_webhook(
        mode="subscribe",
        verify_token="verify-token",
        challenge="meta-challenge",
    )
    assert response.body == b"meta-challenge"


@pytest.mark.asyncio
async def test_meta_get_verification_rejects_wrong_token(monkeypatch) -> None:
    monkeypatch.setattr(
        webhook,
        "get_settings",
        lambda: type("Settings", (), {
            "social_whatsapp_webhook_verify_token": SecretStr("verify-token")
        })(),
    )
    with pytest.raises(HTTPException) as error:
        await webhook.verify_whatsapp_webhook(
            mode="subscribe",
            verify_token="wrong-token",
            challenge="meta-challenge",
        )
    assert error.value.status_code == 403
