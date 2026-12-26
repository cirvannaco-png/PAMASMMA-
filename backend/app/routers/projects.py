"""Founder-authenticated CRUD API for durable Prime projects and tasks."""
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.models.projects import Project, ProjectTask

router = APIRouter(prefix="/projects", tags=["Projects"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
Database = Annotated[AsyncSession | None, Depends(get_db)]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Project name cannot be blank.")
        return value
    description: str = Field(default="", max_length=4000)
    status: Literal["active", "paused", "completed", "archived"] = "active"
    color: Literal["gold", "violet", "blue", "green"] = "gold"


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    status: Literal["active", "paused", "completed", "archived"] | None = None
    color: Literal["gold", "violet", "blue", "green"] | None = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=180)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Task title cannot be blank.")
        return value
    description: str = Field(default="", max_length=4000)
    status: Literal["todo", "in_progress", "done"] = "todo"
    priority: Literal["low", "medium", "high"] = "medium"
    due_at: datetime | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=180)
    description: str | None = Field(default=None, max_length=4000)
    status: Literal["todo", "in_progress", "done"] | None = None
    priority: Literal["low", "medium", "high"] | None = None
    due_at: datetime | None = None


def _project_out(row: Project, task_count: int = 0) -> dict:
    return {
        "id": str(row.id), "name": row.name, "description": row.description,
        "status": row.status, "color": row.color, "task_count": task_count,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _task_out(row: ProjectTask) -> dict:
    return {
        "id": str(row.id), "project_id": str(row.project_id), "title": row.title,
        "description": row.description, "status": row.status, "priority": row.priority,
        "position": row.position, "due_at": row.due_at.isoformat() if row.due_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def _owned_project(db: AsyncSession, project_id: uuid.UUID, user_id: str) -> Project:
    row = await db.scalar(select(Project).where(Project.id == project_id, Project.user_id == user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return row


@router.get("")
async def list_projects(user: CurrentUser, db: Database, limit: int = Query(100, ge=1, le=200)) -> dict:
    if db is None:
        return {"projects": [], "count": 0}
    rows = (await db.scalars(select(Project).where(Project.user_id == user["user_id"]).order_by(Project.updated_at.desc()).limit(limit))).all()
    result = []
    for row in rows:
        count = await db.scalar(select(func.count()).select_from(ProjectTask).where(ProjectTask.project_id == row.id, ProjectTask.user_id == user["user_id"]))
        result.append(_project_out(row, int(count or 0)))
    return {"projects": result, "count": len(result)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable project storage is unavailable.")
    row = Project(user_id=user["user_id"], **body.model_dump())
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return {"project": _project_out(row)}


@router.get("/{project_id}")
async def get_project(project_id: uuid.UUID, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable project storage is unavailable.")
    row = await _owned_project(db, project_id, user["user_id"])
    tasks = (await db.scalars(select(ProjectTask).where(ProjectTask.project_id == row.id, ProjectTask.user_id == user["user_id"]).order_by(ProjectTask.position, ProjectTask.created_at))).all()
    return {"project": _project_out(row, len(tasks)), "tasks": [_task_out(task) for task in tasks]}


@router.patch("/{project_id}")
async def update_project(project_id: uuid.UUID, body: ProjectUpdate, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable project storage is unavailable.")
    row = await _owned_project(db, project_id, user["user_id"])
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(row, key, value)
    await db.flush()
    await db.refresh(row)
    count = await db.scalar(
        select(func.count()).select_from(ProjectTask).where(
            ProjectTask.project_id == row.id,
            ProjectTask.user_id == user["user_id"],
        )
    )
    return {"project": _project_out(row, int(count or 0))}


@router.delete("/{project_id}")
async def delete_project(project_id: uuid.UUID, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable project storage is unavailable.")
    row = await _owned_project(db, project_id, user["user_id"])
    await db.delete(row)
    await db.flush()
    return {"status": "deleted", "project_id": str(project_id)}


@router.post("/{project_id}/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(project_id: uuid.UUID, body: TaskCreate, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable project storage is unavailable.")
    await _owned_project(db, project_id, user["user_id"])
    row = ProjectTask(project_id=project_id, user_id=user["user_id"], **body.model_dump())
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return {"task": _task_out(row)}


@router.patch("/{project_id}/tasks/{task_id}")
async def update_task(project_id: uuid.UUID, task_id: uuid.UUID, body: TaskUpdate, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable project storage is unavailable.")
    await _owned_project(db, project_id, user["user_id"])
    row = await db.scalar(select(ProjectTask).where(ProjectTask.id == task_id, ProjectTask.project_id == project_id, ProjectTask.user_id == user["user_id"]))
    if row is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    await db.flush()
    await db.refresh(row)
    return {"task": _task_out(row)}


@router.delete("/{project_id}/tasks/{task_id}")
async def delete_task(project_id: uuid.UUID, task_id: uuid.UUID, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable project storage is unavailable.")
    await _owned_project(db, project_id, user["user_id"])
    result = await db.execute(delete(ProjectTask).where(ProjectTask.id == task_id, ProjectTask.project_id == project_id, ProjectTask.user_id == user["user_id"]))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Task not found.")
    return {"status": "deleted", "task_id": str(task_id)}
