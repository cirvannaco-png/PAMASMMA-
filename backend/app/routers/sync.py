"""Authenticated, idempotent sync endpoint for offline-first mutations."""
import json
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db

router = APIRouter(prefix="/sync", tags=["Offline Sync"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
Database = Annotated[AsyncSession | None, Depends(get_db)]


class ContactCreatePayload(BaseModel):
    display_name: str = Field(min_length=1, max_length=180)

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Contact name cannot be blank.")
        return value
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    organization: str | None = Field(default=None, max_length=180)
    notes: str = Field(default="", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=30)


class TaskStatusPayload(BaseModel):
    task_id: uuid.UUID
    status: Literal["todo", "in_progress", "done"]
    base_updated_at: datetime

    @field_validator("base_updated_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("base_updated_at must include a timezone.")
        return value


class SyncOperationCreate(BaseModel):
    operation_id: uuid.UUID
    kind: Literal["contact_create", "project_task_status"]
    payload: dict


def _session(db: AsyncSession | None) -> AsyncSession:
    if db is None:
        raise HTTPException(status_code=503, detail="Offline sync requires persistent storage.")
    return db


@router.post("/operations", status_code=status.HTTP_202_ACCEPTED)
async def apply_sync_operation(body: SyncOperationCreate, user: CurrentUser, db: Database) -> dict:
    session = _session(db)
    try:
        if body.kind == "contact_create":
            contact_payload = ContactCreatePayload.model_validate(body.payload)
            if not contact_payload.display_name.strip():
                raise ValueError("Contact name cannot be blank.")
            normalized = contact_payload.model_dump()
        else:
            task_payload = TaskStatusPayload.model_validate(body.payload)
            normalized = task_payload.model_dump(mode="json")
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid offline operation: {str(exc)[:160]}") from None

    op_id = uuid.uuid4()
    inserted = await session.execute(text("""
        INSERT INTO pamasmma_sync_operations
          (id,user_id,client_operation_id,kind,payload,status)
        VALUES (:id,:user_id,:client_id,:kind,CAST(:payload AS jsonb),'queued')
        ON CONFLICT (user_id,client_operation_id) DO NOTHING
        RETURNING id
    """), {"id": op_id, "user_id": user["user_id"], "client_id": body.operation_id,
           "kind": body.kind, "payload": json.dumps(normalized)})
    created = inserted.scalar_one_or_none()
    if created is None:
        existing = (await session.execute(text("""
            SELECT client_operation_id,kind,status,result,conflict_data
            FROM pamasmma_sync_operations
            WHERE user_id=:user_id AND client_operation_id=:client_id
        """), {"user_id": user["user_id"], "client_id": body.operation_id})).mappings().one()
        return {
            "operation_id": str(existing["client_operation_id"]),
            "status": existing["status"],
            "duplicate": True,
            "result": existing["result"],
            "conflict": existing["conflict_data"],
        }

    if body.kind == "contact_create":
        contact = (await session.execute(text("""
            INSERT INTO pamasmma_contacts
              (id,user_id,display_name,email,phone,organization,notes,tags)
            VALUES (:id,:user_id,:name,:email,:phone,:organization,:notes,CAST(:tags AS jsonb))
            RETURNING id,display_name,email,phone,organization,notes,tags,created_at,updated_at
        """), {"id": uuid.uuid4(), "user_id": user["user_id"],
               "name": contact_payload.display_name.strip(), "email": contact_payload.email,
               "phone": contact_payload.phone, "organization": contact_payload.organization,
               "notes": contact_payload.notes, "tags": json.dumps(contact_payload.tags)})).mappings().one()
        result = {"contact": dict(contact)}
        await session.execute(text("""
            UPDATE pamasmma_sync_operations
            SET status='applied',result=CAST(:result AS jsonb),updated_at=now()
            WHERE id=:id AND user_id=:user_id
        """), {"id": created, "user_id": user["user_id"], "result": json.dumps(result, default=str)})
        await session.commit()
        await session.commit()
    return {"operation_id": str(body.operation_id), "status": "applied", "result": result}

    task = (await session.execute(text("""
        SELECT id,project_id,title,status,priority,updated_at
        FROM pamasmma_project_tasks WHERE id=:task_id AND user_id=:user_id
    """), {"task_id": task_payload.task_id, "user_id": user["user_id"]})).mappings().first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found for offline sync.")
    if task["updated_at"] != task_payload.base_updated_at:
        conflict = {"server": dict(task), "local": normalized}
        await session.execute(text("""
            UPDATE pamasmma_sync_operations
            SET status='conflict',conflict_data=CAST(:conflict AS jsonb),updated_at=now()
            WHERE id=:id AND user_id=:user_id
        """), {"id": created, "user_id": user["user_id"], "conflict": json.dumps(conflict, default=str)})
        await session.commit()
        return {"operation_id": str(body.operation_id), "status": "conflict", "conflict": conflict}

    updated = (await session.execute(text("""
        UPDATE pamasmma_project_tasks SET status=:status,updated_at=now()
        WHERE id=:task_id AND user_id=:user_id
        RETURNING id,project_id,title,status,priority,updated_at
    """), {"status": task_payload.status, "task_id": task_payload.task_id, "user_id": user["user_id"]})).mappings().one()
    result = {"task": dict(updated)}
    await session.execute(text("""
        UPDATE pamasmma_sync_operations
        SET status='applied',result=CAST(:result AS jsonb),updated_at=now()
        WHERE id=:id AND user_id=:user_id
    """), {"id": created, "user_id": user["user_id"], "result": json.dumps(result, default=str)})
    return {"operation_id": str(body.operation_id), "status": "applied", "result": result}


@router.get("/operations")
async def list_sync_operations(user: CurrentUser, db: Database,
                               operation_status: Literal["queued", "conflict", "rejected"] | None = Query(default=None),
                               limit: int = Query(default=100, ge=1, le=200)) -> dict:
    session = _session(db)
    if operation_status:
        query = text("""
            SELECT client_operation_id,kind,status,result,conflict_data,created_at,updated_at
            FROM pamasmma_sync_operations
            WHERE user_id=:user_id AND status=:status
            ORDER BY created_at DESC LIMIT :limit
        """)
        params = {"user_id": user["user_id"], "status": operation_status, "limit": limit}
    else:
        query = text("""
            SELECT client_operation_id,kind,status,result,conflict_data,created_at,updated_at
            FROM pamasmma_sync_operations
            WHERE user_id=:user_id
            ORDER BY created_at DESC LIMIT :limit
        """)
        params = {"user_id": user["user_id"], "limit": limit}
    rows = (await session.execute(query, params)).mappings().all()
    return {"operations": [dict(row) for row in rows]}
