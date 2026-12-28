"""Validation tests for the normalized contacts and communications API."""
import pytest
from pydantic import ValidationError

from app.routers.contacts import ContactCreate, IdentityCreate, MessageDraft


def test_contact_requires_a_display_name() -> None:
    with pytest.raises(ValidationError):
        ContactCreate(display_name="")


def test_contact_fields_are_bounded() -> None:
    with pytest.raises(ValidationError):
        ContactCreate(display_name="A" * 181)


def test_contact_identity_rejects_unknown_provider() -> None:
    with pytest.raises(ValidationError):
        IdentityCreate(provider="unsupported", external_id="123")


def test_message_draft_is_bounded_and_nonempty() -> None:
    with pytest.raises(ValidationError):
        MessageDraft(body="")
    with pytest.raises(ValidationError):
        MessageDraft(body="x" * 10001)
