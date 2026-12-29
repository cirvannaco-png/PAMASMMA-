import uuid
from typing import Any

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.integrations.contracts import GoogleSendEmail
from app.routers.contacts import MessageReconcile, MessageSend, send_conversation_message


def test_unified_send_requires_a_stable_idempotency_key() -> None:
    request = MessageSend(body="Hello", idempotency_key="request-1234567890")
    assert request.confirm_send is False
    assert request.idempotency_key == "request-1234567890"
    with pytest.raises(ValidationError):
        MessageSend(body="Hello", idempotency_key="short")


def test_unified_send_confirmation_is_opt_in() -> None:
    request = MessageSend(
        body="Hello",
        idempotency_key="request-1234567890",
        confirm_send=True,
    )
    assert request.confirm_send is True


def test_uncertain_send_reconciliation_requires_explicit_confirmation() -> None:
    assert MessageReconcile().confirm_not_delivered is False
    assert MessageReconcile(confirm_not_delivered=True).confirm_not_delivered is True


def test_direct_gmail_send_confirmation_is_opt_in() -> None:
    request = GoogleSendEmail(
        to=["customer@example.com"],
        subject="A clear update",
        body="Hello",
    )
    assert request.confirm_send is False
    confirmed = GoogleSendEmail(
        to=["customer@example.com"],
        subject="A clear update",
        body="Hello",
        confirm_send=True,
    )
    assert confirmed.confirm_send is True


class _FakeResult:
    def __init__(self, value: Any = None) -> None:
        self.value = value

    def mappings(self) -> "_FakeResult":
        return self

    def first(self) -> Any:
        return self.value

    def one(self) -> Any:
        if self.value is None:
            raise AssertionError("Expected a row.")
        return self.value


class _FakeSession:
    def __init__(self, results: list[_FakeResult]) -> None:
        self.results = list(results)
        self.commits = 0

    async def execute(self, *_args: Any, **_kwargs: Any) -> _FakeResult:
        if not self.results:
            raise AssertionError("Unexpected SQL statement.")
        return self.results.pop(0)

    async def commit(self) -> None:
        self.commits += 1


@pytest.mark.asyncio
async def test_gmail_unified_send_persists_and_returns_provider_acceptance(monkeypatch: pytest.MonkeyPatch) -> None:
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    conversation = {
        "id": conversation_id,
        "provider": "gmail",
        "external_conversation_id": "google-account:thread-1",
        "title": "A useful update",
        "metadata": {"from": "customer@example.com"},
        "email": None,
        "phone": None,
    }
    inserted = {
        "id": message_id,
        "direction": "outbound",
        "message_type": "email",
        "body": "Hello",
        "delivery_status": "queued",
        "created_at": None,
    }
    sent = {
        "id": message_id,
        "direction": "outbound",
        "message_type": "email",
        "body": "Hello",
        "delivery_status": "sent",
        "provider_message_id": "gmail-message-1",
        "sent_at": None,
        "created_at": None,
    }
    session = _FakeSession([
        _FakeResult(conversation),
        _FakeResult(None),
        _FakeResult(None),
        _FakeResult(inserted),
        _FakeResult(sent),
        _FakeResult(None),
    ])
    calls: list[dict[str, Any]] = []

    async def fake_access_token(user_id: str, account_id: str) -> str:
        assert user_id == "owner-1"
        assert account_id == "google-account"
        return "test-token"

    async def fake_send_message(token: str, payload: dict[str, Any]) -> dict[str, Any]:
        calls.append({"token": token, **payload})
        return {"id": "gmail-message-1"}

    monkeypatch.setattr("app.integrations.store.google_access_token", fake_access_token)
    monkeypatch.setattr("app.integrations.google.send_message", fake_send_message)

    result = await send_conversation_message(
        conversation_id,
        MessageSend(body="Hello", confirm_send=True, idempotency_key="request-1234567890"),
        {"user_id": "owner-1"},
        session,  # type: ignore[arg-type]
    )

    assert result["status"] == "sent"
    assert result["message"]["provider_message_id"] == "gmail-message-1"
    assert len(calls) == 1
    assert calls[0]["token"] == "test-token"
    assert calls[0]["to"] == ["customer@example.com"]
    assert session.commits == 2


@pytest.mark.asyncio
async def test_unified_send_refuses_to_repeat_an_existing_idempotency_key() -> None:
    conversation_id = uuid.uuid4()
    session = _FakeSession([
        _FakeResult({
            "id": conversation_id,
            "provider": "gmail",
            "external_conversation_id": "google-account:thread-1",
            "title": "A useful update",
            "metadata": {},
            "email": "customer@example.com",
            "phone": None,
        }),
        _FakeResult({"id": uuid.uuid4(), "delivery_status": "sent"}),
    ])

    with pytest.raises(HTTPException) as error:
        await send_conversation_message(
            conversation_id,
            MessageSend(body="Hello", confirm_send=True, idempotency_key="request-1234567890"),
            {"user_id": "owner-1"},
            session,  # type: ignore[arg-type]
        )

    assert error.value.status_code == 409


@pytest.mark.asyncio
async def test_unified_send_blocks_new_key_while_previous_delivery_is_uncertain() -> None:
    conversation_id = uuid.uuid4()
    session = _FakeSession([
        _FakeResult({
            "id": conversation_id,
            "provider": "gmail",
            "external_conversation_id": "google-account:thread-1",
            "title": "A useful update",
            "metadata": {},
            "email": "customer@example.com",
            "phone": None,
        }),
        _FakeResult(None),
        _FakeResult({"id": uuid.uuid4(), "created_at": None}),
    ])

    with pytest.raises(HTTPException) as error:
        await send_conversation_message(
            conversation_id,
            MessageSend(body="Hello again", confirm_send=True, idempotency_key="request-abcdefghijk"),
            {"user_id": "owner-1"},
            session,  # type: ignore[arg-type]
        )

    assert error.value.status_code == 409
