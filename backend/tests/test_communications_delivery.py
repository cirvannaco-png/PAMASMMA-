import pytest
from pydantic import ValidationError

from app.integrations.contracts import GoogleSendEmail
from app.routers.contacts import MessageReconcile, MessageSend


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
