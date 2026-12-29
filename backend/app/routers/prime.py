"""Prime project intelligence, contacts, unified inbox and offline sync APIs."""
from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime
from decimal import Decimal
from email.utils import parseaddr
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.integrations.google import get_message as google_get_message, list_messages as google_list_messages
from app.integrations.store import google_access_token, list_integrations

router = APIRouter(prefix="/prime", tags=["PAMASMMA Prime"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
Database = Annotated[AsyncSession | None, Depends(get_db)]


class ProjectRecordCreate(BaseModel):
    kind: Literal["goal", "milestone", "budget", "decision", "risk", "dependency"]
    title: str = Field(min_length=1, max_length=180)
    description: str = Field(default="", max_length=8000)
    status: str = Field(default="open", max_length=24)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    target_date: datetime | None = None
    depends_on_id: uuid.UUID | None = None
    metadata: dict = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Title cannot be blank.")
        return value


class ProjectRecordPatch(BaseModel):
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=180)
    description: str | None = Field(default=None, max_length=8000)
    status: str | None = Field(default=None, max_length=24)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    target_date: datetime | None = None
    depends_on_id: uuid.UUID | None = None
    metadata: dict | None = None


class ContactCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=180)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    organisation: str | None = Field(default=None, max_length=180)
    notes: str = Field(default="", max_length=8000)
    metadata: dict = Field(default_factory=dict)


class CommunicationIngest(BaseModel):
    provider: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9_-]+$")
    external_thread_id: str | None = Field(default=None, max_length=255)
    external_message_id: str = Field(min_length=1, max_length=255)
    direction: Literal["inbound", "outbound"] = "inbound"
    subject: str | None = Field(default=None, max_length=500)
    body: str = Field(default="", max_length=30000)
    contact_id: uuid.UUID | None = None
    received_at: datetime | None = None
    metadata: dict = Field(default_factory=dict)


class OfflineMutation(BaseModel):
    idempotency_key: str = Field(min_length=12, max_length=160)
    entity_type: Literal["project_record"]
    entity_id: uuid.UUID
    operation: Literal["create", "update", "delete"]
    base_version: int = Field(ge=0)
    payload: dict = Field(default_factory=dict)


class OfflineSyncRequest(BaseModel):
    mutations: list[OfflineMutation] = Field(min_length=1, max_length=100)


def _record(row) -> dict:
    item = dict(row)
    for key in ("id", "project_id", "depends_on_id"):
        if item.get(key) is not None:
            item[key] = str(item[key])
    for key in ("created_at", "updated_at", "target_date"):
        if item.get(key) is not None:
            item[key] = item[key].isoformat()
    if item.get("amount") is not None:
        item["amount"] = str(item["amount"])
    return item


async def _dependency_would_cycle(db: AsyncSession, project_id: uuid.UUID,
                                    user_id: str, record_id: uuid.UUID,
                                    depends_on_id: uuid.UUID) -> bool:
    return bool(await db.scalar(text("""
        WITH RECURSIVE chain(id,depends_on_id,path) AS (
            SELECT id,depends_on_id,ARRAY[id]
            FROM pamasmma_project_intelligence
            WHERE id=:depends_on_id AND project_id=:project_id AND user_id=:user_id
          UNION ALL
            SELECT parent.id,parent.depends_on_id,chain.path || parent.id
            FROM pamasmma_project_intelligence parent
            JOIN chain ON parent.id=chain.depends_on_id
            WHERE parent.project_id=:project_id AND parent.user_id=:user_id
              AND NOT parent.id=ANY(chain.path)
        )
        SELECT EXISTS(SELECT 1 FROM chain WHERE id=:record_id)
    """), {"project_id": project_id, "user_id": user_id,
           "record_id": record_id, "depends_on_id": depends_on_id}))


@router.get("/projects/{project_id}/records")
async def list_project_records(project_id: uuid.UUID, user: CurrentUser, db: Database,
                               kind: str | None = Query(default=None)) -> dict:
    if db is None:
        raise HTTPException(503, "Persistent project intelligence storage is unavailable.")
    rows = (await db.execute(text("""
        SELECT r.* FROM pamasmma_project_intelligence r
        JOIN pamasmma_projects p ON p.id=r.project_id AND p.user_id=r.user_id
        WHERE r.project_id=:project_id AND r.user_id=:user_id
          AND (:kind IS NULL OR r.kind=:kind)
        ORDER BY r.updated_at DESC
    """), {"project_id": project_id, "user_id": user["user_id"], "kind": kind})).mappings().all()
    return {"records": [_record(row) for row in rows], "count": len(rows)}


@router.post("/projects/{project_id}/records", status_code=status.HTTP_201_CREATED)
async def create_project_record(project_id: uuid.UUID, body: ProjectRecordCreate,
                                user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(503, "Persistent project intelligence storage is unavailable.")
    owned = await db.scalar(text("SELECT id FROM pamasmma_projects WHERE id=:id AND user_id=:user_id"),
                            {"id": project_id, "user_id": user["user_id"]})
    if owned is None:
        raise HTTPException(404, "Project not found.")
    if body.kind == "budget" and (body.amount is None or body.currency is None):
        raise HTTPException(422, "Budget records require amount and ISO currency.")
    if body.depends_on_id:
        dependency = (await db.execute(text("""
            SELECT id FROM pamasmma_project_intelligence
            WHERE id=:id AND project_id=:project_id AND user_id=:user_id
        """), {"id": body.depends_on_id, "project_id": project_id, "user_id": user["user_id"]})).first()
        if not dependency:
            raise HTTPException(422, "Dependency must reference a record in this project.")
    row = (await db.execute(text("""
        INSERT INTO pamasmma_project_intelligence
          (id,project_id,user_id,kind,title,description,status,amount,currency,target_date,depends_on_id,metadata)
        VALUES (:id,:project_id,:user_id,:kind,:title,:description,:status,:amount,:currency,
                :target_date,:depends_on_id,CAST(:metadata AS jsonb))
        RETURNING *
    """), {"id": uuid.uuid4(), "project_id": project_id, "user_id": user["user_id"],
           **body.model_dump(exclude={"metadata"}),
           "metadata": json.dumps(body.metadata)})).mappings().one()
    return {"record": _record(row)}


@router.patch("/projects/{project_id}/records/{record_id}")
async def patch_project_record(project_id: uuid.UUID, record_id: uuid.UUID,
                               body: ProjectRecordPatch, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(503, "Persistent project intelligence storage is unavailable.")
    values = body.model_dump(exclude={"expected_version"}, exclude_unset=True)
    if values.get("metadata", {}) is None:
        values.pop("metadata", None)
    if "title" in values and values["title"] is not None:
        values["title"] = values["title"].strip()
    if "metadata" in values and values["metadata"] is not None:
        values["metadata"] = json.dumps(values["metadata"])
    if "depends_on_id" in values and values["depends_on_id"] is not None:
        dependency = (await db.execute(text("""
            SELECT id FROM pamasmma_project_intelligence
            WHERE id=:id AND project_id=:project_id AND user_id=:user_id AND id<>:record_id
        """), {"id": values["depends_on_id"], "project_id": project_id,
               "user_id": user["user_id"], "record_id": record_id})).first()
        if not dependency:
            raise HTTPException(422, "Dependency must reference another record in this project.")
        if await _dependency_would_cycle(db, project_id, user["user_id"], record_id, values["depends_on_id"]):
            raise HTTPException(422, "Dependency would create a project dependency cycle.")
    current = (await db.execute(text("""
        SELECT * FROM pamasmma_project_intelligence
        WHERE id=:id AND project_id=:project_id AND user_id=:user_id FOR UPDATE
    """), {"id": record_id, "project_id": project_id, "user_id": user["user_id"]})).mappings().first()
    if not current:
        raise HTTPException(404, "Project intelligence record not found.")
    if current["version"] != body.expected_version:
        raise HTTPException(409, detail={"code": "version_conflict", "current": _record(current)})
    if current["kind"] == "budget":
        next_amount = values.get("amount", current["amount"])
        next_currency = values.get("currency", current["currency"])
        if next_amount is None or next_currency is None:
            raise HTTPException(422, "Budget records require both amount and currency.")
    if not values:
        return {"record": _record(current)}
    assignments = []
    params = {"id": record_id, "project_id": project_id, "user_id": user["user_id"],
              "expected_version": body.expected_version}
    allowed = {"title", "description", "status", "amount", "currency", "target_date", "depends_on_id", "metadata"}
    for key, value in values.items():
        if key not in allowed:
            continue
        assignments.append(f"{key}=CAST(:{key} AS jsonb)" if key == "metadata" else f"{key}=:{key}")
        params[key] = value
    result = (await db.execute(text(f"""
        UPDATE pamasmma_project_intelligence SET {", ".join(assignments)},
            version=version+1,updated_at=now()
        WHERE id=:id AND project_id=:project_id AND user_id=:user_id AND version=:expected_version
        RETURNING *
    """), params)).mappings().first()
    if not result:
        raise HTTPException(409, "Project intelligence record changed during update.")
    return {"record": _record(result)}


@router.post("/offline/sync")
async def sync_offline_mutations(body: OfflineSyncRequest, user: CurrentUser, db: Database) -> dict:
    """Apply idempotent project-record mutations using optimistic version checks."""
    if db is None:
        raise HTTPException(503, "Persistent offline synchronisation is unavailable.")
    results = []
    for mutation in body.mutations:
        previous = (await db.execute(text("""
            SELECT status,result FROM pamasmma_offline_mutations
            WHERE user_id=:user_id AND idempotency_key=:key
        """), {"user_id": user["user_id"], "key": mutation.idempotency_key})).mappings().first()
        if previous:
            results.append({"idempotency_key": mutation.idempotency_key,
                            "status": previous["status"], "result": previous["result"], "replayed": True})
            continue
        await db.execute(text("""
            INSERT INTO pamasmma_offline_mutations
              (id,user_id,idempotency_key,entity_type,entity_id,operation,base_version,payload)
            VALUES (:id,:user_id,:key,:entity_type,:entity_id,:operation,:base_version,CAST(:payload AS jsonb))
        """), {"id": uuid.uuid4(), "user_id": user["user_id"], "key": mutation.idempotency_key,
               "entity_type": mutation.entity_type, "entity_id": mutation.entity_id,
               "operation": mutation.operation, "base_version": mutation.base_version,
               "payload": json.dumps(mutation.payload, default=str)})
        state, output = "rejected", {"code": "unsupported_mutation"}
        if mutation.operation == "create":
            try:
                project_id = uuid.UUID(str(mutation.payload["project_id"]))
                fields = ProjectRecordCreate.model_validate(mutation.payload)
                owned = await db.scalar(text("SELECT id FROM pamasmma_projects WHERE id=:id AND user_id=:user_id"),
                                        {"id": project_id, "user_id": user["user_id"]})
                if owned and mutation.base_version == 0:
                    if fields.kind == "budget" and (fields.amount is None or fields.currency is None):
                        raise ValueError("budget_requires_amount_and_currency")
                    if fields.depends_on_id:
                        dependency = await db.scalar(text("""
                            SELECT id FROM pamasmma_project_intelligence
                            WHERE id=:id AND project_id=:project_id AND user_id=:user_id
                        """), {"id": fields.depends_on_id, "project_id": project_id, "user_id": user["user_id"]})
                        if dependency is None:
                            raise ValueError("dependency_not_in_project")
                    row = (await db.execute(text("""
                        INSERT INTO pamasmma_project_intelligence
                          (id,project_id,user_id,kind,title,description,status,amount,currency,target_date,depends_on_id,metadata)
                        VALUES (:id,:project_id,:user_id,:kind,:title,:description,:status,:amount,:currency,
                                :target_date,:depends_on_id,CAST(:metadata AS jsonb))
                        ON CONFLICT (id) DO NOTHING RETURNING *
                    """), {"id": mutation.entity_id, "project_id": project_id, "user_id": user["user_id"],
                           **fields.model_dump(exclude={"metadata"}), "metadata": json.dumps(fields.metadata)})).mappings().first()
                    if row:
                        state, output = "applied", _record(row)
                    else:
                        state, output = "conflict", {"code": "entity_already_exists"}
            except (KeyError, ValueError, TypeError):
                state, output = "rejected", {"code": "invalid_create_payload"}
        else:
            current = (await db.execute(text("""
                SELECT * FROM pamasmma_project_intelligence
                WHERE id=:id AND user_id=:user_id FOR UPDATE
            """), {"id": mutation.entity_id, "user_id": user["user_id"]})).mappings().first()
            if not current:
                state, output = "conflict", {"code": "entity_missing"}
            elif int(current["version"]) != mutation.base_version:
                state, output = "conflict", {"code": "version_conflict", "current": _record(current)}
            elif mutation.operation == "delete":
                await db.execute(text("DELETE FROM pamasmma_project_intelligence WHERE id=:id AND user_id=:user_id"),
                                 {"id": mutation.entity_id, "user_id": user["user_id"]})
                state, output = "applied", {"deleted": str(mutation.entity_id)}
            else:
                try:
                    patch = ProjectRecordPatch.model_validate({**mutation.payload, "expected_version": mutation.base_version})
                    values = patch.model_dump(exclude={"expected_version"}, exclude_unset=True)
                    if current["kind"] == "budget":
                        next_amount = values.get("amount", current["amount"])
                        next_currency = values.get("currency", current["currency"])
                        if next_amount is None or next_currency is None:
                            raise ValueError("budget_requires_amount_and_currency")
                    if values.get("depends_on_id"):
                        dependency = await db.scalar(text("""
                            SELECT id FROM pamasmma_project_intelligence
                            WHERE id=:id AND project_id=:project_id AND user_id=:user_id
                        """), {"id": values["depends_on_id"], "project_id": current["project_id"],
                               "user_id": user["user_id"]})
                        if dependency is None:
                            raise ValueError("dependency_not_in_project")
                        if await _dependency_would_cycle(db, current["project_id"], user["user_id"],
                                                         mutation.entity_id, values["depends_on_id"]):
                            raise ValueError("dependency_cycle")
                    if values:
                        assignments, params = [], {"id": mutation.entity_id, "user_id": user["user_id"],
                                                    "base_version": mutation.base_version}
                        for key, value in values.items():
                            if key == "metadata":
                                assignments.append("metadata=metadata || CAST(:metadata AS jsonb)")
                                params[key] = json.dumps(value)
                            else:
                                assignments.append(f"{key}=:{key}")
                                params[key] = value
                        updated = (await db.execute(text(f"""
                            UPDATE pamasmma_project_intelligence SET {", ".join(assignments)},
                                version=version+1,updated_at=now()
                            WHERE id=:id AND user_id=:user_id AND version=:base_version RETURNING *
                        """), params)).mappings().first()
                        if updated:
                            state, output = "applied", _record(updated)
                        else:
                            state, output = "conflict", {"code": "concurrent_update"}
                    else:
                        state, output = "applied", _record(current)
                except (ValueError, TypeError):
                    state, output = "rejected", {"code": "invalid_or_unsafe_update"}
        await db.execute(text("""
            UPDATE pamasmma_offline_mutations SET status=:status,result=CAST(:result AS jsonb),
                applied_at=now() WHERE user_id=:user_id AND idempotency_key=:key
        """), {"status": state, "result": json.dumps(output, default=str),
               "user_id": user["user_id"], "key": mutation.idempotency_key})
        results.append({"idempotency_key": mutation.idempotency_key, "status": state, "result": output})
    return {"results": results, "applied": sum(item["status"] == "applied" for item in results),
            "conflicts": sum(item["status"] == "conflict" for item in results)}


@router.post("/contacts", status_code=status.HTTP_201_CREATED)
async def create_contact(body: ContactCreate, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(503, "Persistent contacts storage is unavailable.")
    row = (await db.execute(text("""
        INSERT INTO pamasmma_contacts (id,user_id,display_name,email,phone,organisation,notes,metadata)
        VALUES (:id,:user_id,:display_name,:email,:phone,:organisation,:notes,CAST(:metadata AS jsonb))
        RETURNING *
    """), {"id": uuid.uuid4(), "user_id": user["user_id"], **body.model_dump(exclude={"metadata"}),
           "metadata": json.dumps(body.metadata)})).mappings().one()
    item = dict(row)
    item["id"] = str(item["id"])
    for key in ("created_at", "updated_at"):
        item[key] = item[key].isoformat()
    return {"contact": item}


@router.get("/contacts")
async def list_contacts(user: CurrentUser, db: Database,
                        limit: int = Query(100, ge=1, le=300)) -> dict:
    if db is None:
        raise HTTPException(503, "Persistent contacts storage is unavailable.")
    rows = (await db.execute(text("""
        SELECT id,display_name,email,phone,organisation,notes,metadata,created_at,updated_at
        FROM pamasmma_contacts WHERE user_id=:user_id
        ORDER BY display_name LIMIT :limit
    """), {"user_id": user["user_id"], "limit": limit})).mappings().all()
    contacts = []
    for row in rows:
        item = dict(row)
        item["id"] = str(item["id"])
        item["created_at"] = item["created_at"].isoformat()
        item["updated_at"] = item["updated_at"].isoformat()
        contacts.append(item)
    return {"contacts": contacts, "count": len(contacts)}


def _gmail_plain_text(payload: dict) -> str:
    body = payload.get("body") or {}
    data = body.get("data")
    if data:
        try:
            encoded = str(data)
            encoded += "=" * (-len(encoded) % 4)
            return base64.urlsafe_b64decode(encoded).decode("utf-8", errors="replace")
        except (ValueError, TypeError):
            return ""
    for part in payload.get("parts") or []:
        if part.get("mimeType") == "text/plain":
            text_body = _gmail_plain_text(part)
            if text_body:
                return text_body
    for part in payload.get("parts") or []:
        text_body = _gmail_plain_text(part)
        if text_body:
            return text_body
    return ""


@router.post("/inbox/sync/gmail/{account_id}")
async def sync_gmail_inbox(account_id: str, user: CurrentUser, db: Database,
                           query: str | None = Query(default="in:anywhere -in:spam -in:trash", max_length=500),
                           max_results: int = Query(30, ge=1, le=100)) -> dict:
    """Synchronise a bounded Gmail window into the normalised owner-scoped inbox."""
    if db is None:
        raise HTTPException(503, "Persistent unified inbox storage is unavailable.")
    try:
        token = await google_access_token(user["user_id"], account_id)
        accounts = await list_integrations(user["user_id"])
        account = next((item for item in accounts if str(item.get("id")) == account_id), None)
        owner_email = str((account or {}).get("display_name") or "").lower()
        listing = await google_list_messages(token, query, max_results)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    items = listing.get("messages") or []
    inserted = 0
    for item in items:
        message_id = str(item.get("id") or "")
        if not message_id:
            continue
        message = await google_get_message(token, message_id)
        payload = message.get("payload") or {}
        headers = {str(h.get("name", "")).lower(): str(h.get("value", "")) for h in payload.get("headers", [])}
        sender = headers.get("from", "")
        recipient = headers.get("to", "")
        direction = "outbound" if owner_email and owner_email in sender.lower() else "inbound"
        peer_email = parseaddr(sender if direction == "inbound" else recipient)[1].lower()
        contact_id = await db.scalar(text("""
            SELECT id FROM pamasmma_contacts
            WHERE user_id=:user_id AND lower(email)=:email
            ORDER BY created_at LIMIT 1
        """), {"user_id": user["user_id"], "email": peer_email}) if peer_email else None
        subject = headers.get("subject")
        body_text = _gmail_plain_text(payload) or str(message.get("snippet") or "")
        result = await db.execute(text("""
            INSERT INTO pamasmma_communications
              (id,user_id,contact_id,provider,external_thread_id,external_message_id,direction,subject,body,received_at,metadata)
            VALUES (:id,:user_id,:contact_id,'gmail',:thread_id,:message_id,:direction,:subject,:body,
                    to_timestamp(CAST(:internal_date AS double precision)/1000.0),
                    CAST(:metadata AS jsonb))
            ON CONFLICT (user_id,provider,external_message_id) DO NOTHING
            RETURNING id
        """), {"id": uuid.uuid4(), "user_id": user["user_id"], "contact_id": contact_id,
               "thread_id": message.get("threadId"), "message_id": message_id,
               "direction": direction, "subject": subject, "body": body_text[:30000],
               "internal_date": message.get("internalDate") or 0,
               "metadata": json.dumps({"from": sender, "to": recipient, "labels": message.get("labelIds", [])})})
        inserted += 1 if result.scalar_one_or_none() else 0
    return {"provider": "gmail", "fetched": len(items), "inserted": inserted}


@router.get("/inbox")
async def unified_inbox(user: CurrentUser, db: Database,
                        limit: int = Query(100, ge=1, le=300)) -> dict:
    if db is None:
        raise HTTPException(503, "Persistent unified inbox storage is unavailable.")
    rows = (await db.execute(text("""
        SELECT m.id,m.provider,m.external_thread_id,m.external_message_id,m.direction,
               m.subject,m.body,m.status,m.received_at,m.metadata,
               c.id AS contact_id,c.display_name AS contact_name
        FROM pamasmma_communications m
        LEFT JOIN pamasmma_contacts c ON c.id=m.contact_id AND c.user_id=m.user_id
        WHERE m.user_id=:user_id ORDER BY m.received_at DESC LIMIT :limit
    """), {"user_id": user["user_id"], "limit": limit})).mappings().all()
    messages = []
    for row in rows:
        item = dict(row)
        item["id"] = str(item["id"])
        item["contact_id"] = str(item["contact_id"]) if item["contact_id"] else None
        item["received_at"] = item["received_at"].isoformat()
        messages.append(item)
    return {"messages": messages, "count": len(messages)}


@router.post("/inbox/ingest", status_code=status.HTTP_202_ACCEPTED)
async def ingest_communication(body: CommunicationIngest, user: CurrentUser, db: Database) -> dict:
    """Idempotent adapter boundary for authenticated provider connectors."""
    if db is None:
        raise HTTPException(503, "Persistent unified inbox storage is unavailable.")
    if body.contact_id:
        owned = await db.scalar(text("SELECT id FROM pamasmma_contacts WHERE id=:id AND user_id=:user_id"),
                                {"id": body.contact_id, "user_id": user["user_id"]})
        if owned is None:
            raise HTTPException(404, "Contact not found.")
    row = (await db.execute(text("""
        INSERT INTO pamasmma_communications
          (id,user_id,contact_id,provider,external_thread_id,external_message_id,direction,subject,body,received_at,metadata)
        VALUES (:id,:user_id,:contact_id,:provider,:thread_id,:message_id,:direction,:subject,:body,
                COALESCE(:received_at,now()),CAST(:metadata AS jsonb))
        ON CONFLICT (user_id,provider,external_message_id) DO NOTHING
        RETURNING id
    """), {"id": uuid.uuid4(), "user_id": user["user_id"], "contact_id": body.contact_id,
           "provider": body.provider, "thread_id": body.external_thread_id,
           "message_id": body.external_message_id, "direction": body.direction,
           "subject": body.subject, "body": body.body, "received_at": body.received_at,
           "metadata": json.dumps(body.metadata)})).scalar_one_or_none()
    return {"status": "ingested" if row else "duplicate", "message_id": str(row) if row else None}
