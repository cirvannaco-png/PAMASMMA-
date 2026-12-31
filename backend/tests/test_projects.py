"""Validation tests for durable Prime project and task contracts."""
import pytest
from pydantic import ValidationError

from app.routers.projects import ProjectCreate, ProjectUpdate, TaskCreate, TaskUpdate


def test_project_create_trims_name_and_applies_safe_defaults() -> None:
    project = ProjectCreate(name="  Midas  ")
    assert project.name == "Midas"
    assert project.status == "active"
    assert project.color == "gold"


def test_project_create_rejects_blank_name() -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(name="   ")


def test_project_update_rejects_unsupported_status() -> None:
    with pytest.raises(ValidationError):
        ProjectUpdate(status="running")


def test_task_create_trims_title_and_applies_defaults() -> None:
    task = TaskCreate(title="  Write tests  ")
    assert task.title == "Write tests"
    assert task.status == "todo"
    assert task.priority == "medium"


def test_task_create_rejects_blank_title() -> None:
    with pytest.raises(ValidationError):
        TaskCreate(title="   ")


def test_task_update_rejects_invalid_priority() -> None:
    with pytest.raises(ValidationError):
        TaskUpdate(priority="urgent")
