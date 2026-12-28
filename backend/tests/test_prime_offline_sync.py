"""Validation contracts for the hybrid offline synchronisation API."""
import pytest
from pydantic import ValidationError

from app.routers.sync import ContactCreatePayload, SyncOperationCreate, TaskStatusPayload


def test_sync_operation_rejects_unknown_mutation_kind() -> None:
    with pytest.raises(ValidationError):
        SyncOperationCreate(operation_id="7b9f3b12-6d4a-4d5d-91b8-4a4d8f8eaa10",
                            kind="delete_everything", payload={})


def test_offline_contact_requires_a_nonblank_name() -> None:
    with pytest.raises(ValidationError):
        ContactCreatePayload(display_name="   ")


def test_task_sync_requires_timezone_aware_base_version() -> None:
    with pytest.raises(ValidationError):
        TaskStatusPayload(
            task_id="7b9f3b12-6d4a-4d5d-91b8-4a4d8f8eaa10",
            status="done",
            base_updated_at="2026-12-28T10:00:00",
        )


def test_task_sync_accepts_timezone_aware_base_version() -> None:
    task = TaskStatusPayload(
        task_id="7b9f3b12-6d4a-4d5d-91b8-4a4d8f8eaa10",
        status="done",
        base_updated_at="2026-12-28T10:00:00+03:00",
    )
    assert task.status == "done"
