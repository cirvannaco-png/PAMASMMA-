import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.routers.prime import OfflineMutation, OfflineTaskStatusPayload


def test_offline_task_status_mutation_accepts_project_task_updates():
    mutation = OfflineMutation(
        idempotency_key="offline-task-change-0001",
        entity_type="project_task",
        entity_id=uuid.uuid4(),
        operation="update",
        base_version=0,
        payload={
            "project_id": str(uuid.uuid4()),
            "status": "in_progress",
            "base_updated_at": datetime.now(UTC).isoformat(),
        },
    )

    assert mutation.entity_type == "project_task"
    assert mutation.operation == "update"


def test_offline_task_status_payload_requires_timezone():
    with pytest.raises(ValidationError):
        OfflineTaskStatusPayload(
            project_id=uuid.uuid4(),
            status="done",
            base_updated_at=datetime(2026, 12, 30, 8, 0, 0),
        )


def test_offline_task_status_payload_rejects_unknown_status():
    with pytest.raises(ValidationError):
        OfflineTaskStatusPayload(
            project_id=uuid.uuid4(),
            status="blocked",
            base_updated_at=datetime.now(UTC),
        )


def test_offline_contact_create_mutation_is_supported():
    mutation = OfflineMutation(
        idempotency_key="offline-contact-create-0001",
        entity_type="contact",
        entity_id=uuid.uuid4(),
        operation="create",
        base_version=0,
        payload={"display_name": "Offline contact", "email": "customer@example.com"},
    )
    assert mutation.entity_type == "contact"
    assert mutation.operation == "create"


def test_offline_mutation_rejects_unsupported_entity_type():
    with pytest.raises(ValidationError):
        OfflineMutation(
            idempotency_key="offline-task-change-0002",
            entity_type="invoice",
            entity_id=uuid.uuid4(),
            operation="create",
            base_version=0,
            payload={},
        )


def test_offline_contact_mutations_are_create_only() -> None:
    with pytest.raises(ValidationError):
        OfflineMutation(
            idempotency_key="offline-contact-delete-0001",
            entity_type="contact",
            entity_id=uuid.uuid4(),
            operation="delete",
            base_version=1,
            payload={},
        )

    with pytest.raises(ValidationError):
        OfflineMutation(
            idempotency_key="offline-contact-update-0001",
            entity_type="contact",
            entity_id=uuid.uuid4(),
            operation="update",
            base_version=1,
            payload={"display_name": "Not allowed"},
        )
