"""Contacts and normalized multi-provider communications APIs."""
import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db

contacts_router = APIRouter(prefix="/contacts", tags=["Contacts"])
communications_router = APIRouter(prefix="/communications", tags=["Unified Communications"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
Database = Annotated[AsyncSession | None, Depends(get_db)]


class ContactCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=180)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    organization: str | None = Field(default=None, max_length=180)
    notes: str = Field(default="", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=30)


class ContactUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=180)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    organization: str | None = Field(default=None, max_length=180)
    notes: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=30)


class IdentityCreate(BaseModel):
    provider: Literal["gmail", "outlook", "telegram", "whatsapp", "slack", "discord", "linkedin"]
    external_id: str = Field(min_length=1, max_length=255)
    display_handle: str | None = Field(default=None, max_length=255)
    metadata: dict = Field(default_factory=dict)


class MessageDraft(BaseModel):
    body: str = Field(min_length=1, max_length=10000)
    message_type: Literal["text", "email"] = "text"


def _require_db(db: AsyncSession | None) -> AsyncSession:
    if db is None:
        raise HTTPException(status_code=503, detail="Persistent contact storage is unavailable.")
    return db


@contacts_router.post("", status_code=status.HTTP_201_CREATED)
async def create_contact(body: ContactCreate, user: CurrentUser, db: Database) -> dict:
    session = _require_db(db)
    name = body.display_name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Contact name cannot be blank.")
    row = (await session.execute(text("""
        INSERT INTO pamasmma_contacts
          (id,user_id,display_name,email,phone,organization,notes,tags)
        VALUES (:id,:user_id,:name,:email,:phone,:organization,:notes,CAST(:tags AS jsonb))
        RETURNING id,display_name,email,phone,organization,notes,tags,created_at,updated_at
    """), {"id": uuid.uuid4(), "user_id": user["user_id"], "name": name,
           "email": body.email, "phone": body.phone, "organization": body.organization,
           "notes": body.notes, "tags": json.dumps(body.tags)})).mappings().one()
    return {"contact": dict(row)}


@contacts_router.get("")
async def list_contacts(user: CurrentUser, db: Database,
                        q: str | None = Query(default=None, max_length=120),
                        limit: int = Query(default=100, ge=1, le=200)) -> dict:
    session = _require_db(db)
    rows = (await session.execute(text("""
        SELECT id,display_name,email,phone,organization,notes,tags,created_at,updated_at
        FROM pamasmma_contacts
        WHERE user_id=:user_id AND archived_at IS NULL
          AND (display_name ILIKE :pattern OR email ILIKE :pattern
               OR phone ILIKE :pattern OR organization ILIKE :pattern)
        ORDER BY display_name ASC LIMIT :limit
    """), {"user_id": user["user_id"], "q": q, "pattern": f"%{q}%" if q else "%",
           "limit": limit})).mappings().all()
    return {"contacts": [dict(row) for row in rows], "count": len(rows)}


@contacts_router.get("/{contact_id}")
async def get_contact(contact_id: uuid.UUID, user: CurrentUser, db: Database) -> dict:
    session = _require_db(db)
    row = (await session.execute(text("""
        SELECT id,display_name,email,phone,organization,notes,tags,created_at,updated_at
        FROM pamasmma_contacts WHERE id=:id AND user_id=:user_id AND archived_at IS NULL
    """), {"id": contact_id, "user_id": user["user_id"]})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Contact not found.")
    identities = (await session.execute(text("""
        SELECT id,provider,external_id,display_handle,metadata,created_at
        FROM pamasmma_contact_identities WHERE contact_id=:id AND user_id=:user_id
        ORDER BY provider
    """), {"id": contact_id, "user_id": user["user_id"]})).mappings().all()
    return {"contact": dict(row), "identities": [dict(item) for item in identities]}


@contacts_router.patch("/{contact_id}")
async def update_contact(contact_id: uuid.UUID, body: ContactUpdate,
                         user: CurrentUser, db: Database) -> dict:
    session = _require_db(db)
    values = body.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="No contact fields were supplied.")
    allowed = {"display_name", "email", "phone", "organization", "notes", "tags"}
    if set(values) - allowed:
        raise HTTPException(status_code=422, detail="Unsupported contact field.")
    current = (await session.execute(text("""
        SELECT id FROM pamasmma_contacts WHERE id=:id AND user_id=:user_id AND archived_at IS NULL
    """), {"id": contact_id, "user_id": user["user_id"]})).first()
    if not current:
        raise HTTPException(status_code=404, detail="Contact not found.")
    assignments = []
    params: dict = {"id": contact_id, "user_id": user["user_id"]}
    for key, value in values.items():
        if key == "display_name":
            if value is None:
                raise HTTPException(status_code=422, detail="Contact name cannot be null.")
            value = value.strip()
            if not value:
                raise HTTPException(status_code=422, detail="Contact name cannot be blank.")
        if key == "tags":
            params[key] = json.dumps(value or [])
            assignments.append("tags=CAST(:tags AS jsonb)")
        else:
            params[key] = value
            assignments.append(f"{key}=:{key}")
    assignments.append("updated_at=now()")
    row = (await session.execute(text(
        "UPDATE pamasmma_contacts SET " + ", ".join(assignments) +
        " WHERE id=:id AND user_id=:user_id "
        "RETURNING id,display_name,email,phone,organization,notes,tags,created_at,updated_at"
    ), params)).mappings().one()
    return {"contact": dict(row)}


@contacts_router.post("/{contact_id}/identities", status_code=status.HTTP_201_CREATED)
async def add_contact_identity(contact_id: uuid.UUID, body: IdentityCreate,
                               user: CurrentUser, db: Database) -> dict:
    session = _require_db(db)
    exists = (await session.execute(text("""
        SELECT id FROM pamasmma_contacts WHERE id=:id AND user_id=:user_id AND archived_at IS NULL
    """), {"id": contact_id, "user_id": user["user_id"]})).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Contact not found.")
    try:
        row = (await session.execute(text("""
            INSERT INTO pamasmma_contact_identities
              (id,user_id,contact_id,provider,external_id,display_handle,metadata)
            VALUES (:id,:user_id,:contact_id,:provider,:external_id,:handle,CAST(:metadata AS jsonb))
            RETURNING id,provider,external_id,display_handle,metadata,created_at
        """), {"id": uuid.uuid4(), "user_id": user["user_id"], "contact_id": contact_id,
               "provider": body.provider, "external_id": body.external_id,
               "handle": body.display_handle, "metadata": json.dumps(body.metadata)})).mappings().one()
    except Exception as exc:
        await session.rollback()
        if "uq_prime_contact_identity" in str(exc) or "unique" in str(exc).lower():
            raise HTTPException(status_code=409, detail="That provider identity is already linked.") from None
        raise
    return {"identity": dict(row)}


@communications_router.get("/inbox")
async def unified_inbox(user: CurrentUser, db: Database,
                        provider: str | None = Query(default=None, max_length=40),
                        limit: int = Query(default=50, ge=1, le=200)) -> dict:
    session = _require_db(db)
    rows = (await session.execute(text("""
        SELECT c.id,c.provider,c.external_conversation_id,c.title,c.status,c.unread_count,
               c.last_message_at,c.contact_id,p.display_name AS contact_name,
               m.body AS last_message,m.direction AS last_direction,m.delivery_status
        FROM pamasmma_conversations c
        LEFT JOIN pamasmma_contacts p ON p.id=c.contact_id AND p.user_id=c.user_id
        LEFT JOIN LATERAL (
          SELECT body,direction,delivery_status FROM pamasmma_messages
          WHERE conversation_id=c.id AND user_id=c.user_id
          ORDER BY created_at DESC LIMIT 1
        ) m ON true
        WHERE c.user_id=:user_id AND c.status <> 'archived'
          AND (:provider IS NULL OR c.provider=:provider)
        ORDER BY c.last_message_at DESC NULLS LAST,c.updated_at DESC LIMIT :limit
    """), {"user_id": user["user_id"], "provider": provider, "limit": limit})).mappings().all()
    return {"conversations": [dict(row) for row in rows], "count": len(rows)}


@communications_router.get("/{conversation_id}/messages")
async def conversation_messages(conversation_id: uuid.UUID, user: CurrentUser,
                                db: Database,
                                limit: int = Query(default=100, ge=1, le=300)) -> dict:
    session = _require_db(db)
    exists = (await session.execute(text("""
        SELECT id FROM pamasmma_conversations WHERE id=:id AND user_id=:user_id
    """), {"id": conversation_id, "user_id": user["user_id"]})).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    rows = (await session.execute(text("""
        SELECT id,direction,message_type,body,attachments,delivery_status,sent_at,created_at
        FROM pamasmma_messages WHERE conversation_id=:id AND user_id=:user_id
        ORDER BY created_at DESC LIMIT :limit
    """), {"id": conversation_id, "user_id": user["user_id"], "limit": limit})).mappings().all()
    return {"messages": [dict(row) for row in reversed(rows)]}


@communications_router.post("/{conversation_id}/drafts", status_code=status.HTTP_201_CREATED)
async def create_message_draft(conversation_id: uuid.UUID, body: MessageDraft,
                               user: CurrentUser, db: Database) -> dict:
    session = _require_db(db)
    exists = (await session.execute(text("""
        SELECT id FROM pamasmma_conversations WHERE id=:id AND user_id=:user_id
    """), {"id": conversation_id, "user_id": user["user_id"]})).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    row = (await session.execute(text("""
        INSERT INTO pamasmma_messages
          (id,user_id,conversation_id,direction,message_type,body,delivery_status)
        VALUES (:id,:user_id,:conversation_id,'outbound',:type,:body,'draft')
        RETURNING id,direction,message_type,body,delivery_status,created_at
    """), {"id": uuid.uuid4(), "user_id": user["user_id"],
           "conversation_id": conversation_id, "type": body.message_type,
           "body": body.body})).mappings().one()
    return {"draft": dict(row), "sent": False,
            "notice": "Saved as a draft. No message was sent to the external platform."}
