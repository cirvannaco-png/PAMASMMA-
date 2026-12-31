"""Validation contracts for encrypted offline contact and task sync."""
import pytest
from pydantic import ValidationError

from app.routers.prime import OfflineContactCreatePayload, OfflineMutation, OfflineTaskStatusPayload


def test_offline_contact_requires_nonblank_name() -> None:
    with pytest.raises(ValidationError):
        OfflineContactCreatePayload(display_name="   ")


def test_offline_contact_normalizes_name_and_accepts_optional_fields() -> None:
    contact = OfflineContactCreatePayload(display_name="  Ada Lovelace  ", email="ada@example.test")
    assert contact.display_name == "Ada Lovelace"
    assert contact.email == "ada@example.test"


def test_offline_mutation_accepts_only_contact_create_shape() -> None:
    mutation = OfflineMutation(
        idempotency_key="offline-contact-1234",
        entity_type="contact",
        entity_id="7b9f3b12-6d4a-4d5d-91b8-4a4d8f8eaa10",
        operation="create",
        base_version=0,
        payload={"display_name": "Ada Lovelace"},
    )
    assert mutation.entity_type == "contact"
    with pytest.raises(ValidationError):
        OfflineMutation(
            idempotency_key="offline-contact-1234",
            entity_type="contact",
            entity_id="7b9f3b12-6d4a-4d5d-91b8-4a4d8f8eaa10",
            operation="delete",
            base_version=1,
            payload={},
        )


def test_task_sync_requires_timezone_aware_base_version() -> None:
    with pytest.raises(ValidationError):
        OfflineTaskStatusPayload(
            project_id="7b9f3b12-6d4a-4d5d-91b8-4a4d8f8eaa10",
            status="done",
            base_updated_at="2026-12-28T10:00:00",
        )
