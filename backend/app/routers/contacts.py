"""Contacts and normalized multi-provider communications APIs."""
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.security.crypto import decrypt_secret
from app.social.contracts import Platform, PublishCommand, SocialProviderError
from app.social.providers.adapters import get_provider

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


class MessageSend(BaseModel):
    body: str = Field(min_length=1, max_length=10000)
    subject: str | None = Field(default=None, max_length=998)
    confirm_send: bool = False
    idempotency_key: str = Field(min_length=16, max_length=100)


class MessageReconcile(BaseModel):
    confirm_not_delivered: bool = False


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
               c.last_message_at,c.contact_id,p.display_name AS contact_name,p.email AS contact_email,p.phone AS contact_phone,
               c.metadata->>'from' AS sender_email,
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
        SELECT id,direction,message_type,body,attachments,delivery_status,metadata,sent_at,created_at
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


@communications_router.post("/{conversation_id}/send", status_code=status.HTTP_202_ACCEPTED)
async def send_conversation_message(
    conversation_id: uuid.UUID,
    body: MessageSend,
    user: CurrentUser,
    db: Database,
) -> dict:
    """Deliver one explicitly confirmed Gmail or WhatsApp text message.

    A queued row is committed before the provider call. Reusing its idempotency
    key never repeats an external send, including when the provider outcome is
    uncertain after a timeout or process restart.
    """
    session = _require_db(db)
    if not body.confirm_send:
        raise HTTPException(
            status_code=409,
            detail="Explicit confirmation is required before sending an external message.",
        )

    conversation = (await session.execute(text("""
        SELECT c.id,c.user_id,c.provider,c.external_conversation_id,c.title,c.contact_id,
               c.metadata,p.email,p.phone
        FROM pamasmma_conversations c
        LEFT JOIN pamasmma_contacts p ON p.id=c.contact_id AND p.user_id=c.user_id
        WHERE c.id=:id AND c.user_id=:user_id AND c.status <> 'archived'
        FOR UPDATE OF c
    """), {"id": conversation_id, "user_id": user["user_id"]})).mappings().first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    existing = (await session.execute(text("""
        SELECT id,delivery_status,provider_message_id,created_at
        FROM pamasmma_messages
        WHERE user_id=:user_id AND conversation_id=:conversation_id
          AND metadata->>'client_request_id'=:request_id
        LIMIT 1
    """), {"user_id": user["user_id"], "conversation_id": conversation_id,
           "request_id": body.idempotency_key})).mappings().first()
    if existing:
        if existing["delivery_status"] == "sent":
            return {"message": dict(existing), "duplicate": True, "status": "sent"}
        raise HTTPException(
            status_code=409,
            detail=(
                "This send request already exists with status "
                f"{existing['delivery_status']}. Do not resend with a new key until you "
                "have checked the provider and conversation history."
            ),
        )

    uncertain = (await session.execute(text("""
        SELECT id,created_at FROM pamasmma_messages
        WHERE user_id=:user_id AND conversation_id=:conversation_id
          AND direction='outbound' AND delivery_status='queued'
          AND metadata->>'delivery_state' IN ('sending','outcome_unknown')
        ORDER BY created_at DESC LIMIT 1
    """), {"user_id": user["user_id"], "conversation_id": conversation_id})).mappings().first()
    if uncertain:
        raise HTTPException(
            status_code=409,
            detail=(
                "A previous message has an uncertain delivery outcome. Check the provider, "
                "then explicitly reconcile it as not delivered before sending another message."
            ),
        )

    provider = str(conversation["provider"]).lower()
    external_id = str(conversation["external_conversation_id"] or "")
    if provider not in {"gmail", "whatsapp"}:
        raise HTTPException(
            status_code=422,
            detail=f"Outbound delivery is not enabled for {provider}. Save a draft instead.",
        )

    # Resolve and validate the owner-scoped account before persisting a queued send.
    gmail_token: str | None = None
    whatsapp_token: str | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_recipient: str | None = None
    provider_account_id: str | None = None
    whatsapp_account_id: str | None = None
    subject = (body.subject or str(conversation["title"] or "")).strip()
    if provider == "gmail":
        account_id = external_id.partition(":")[0]
        if not account_id:
            raise HTTPException(status_code=422, detail="Gmail conversation is missing its linked account.")
        recipient = str(conversation["email"] or (conversation["metadata"] or {}).get("from") or "").strip()
        if not recipient or "@" not in recipient:
            raise HTTPException(status_code=422, detail="Add a valid email address to the linked contact before sending.")
        if not subject:
            raise HTTPException(status_code=422, detail="An email subject is required.")
        provider_account_id = account_id
        try:
            from app.integrations.store import google_access_token
            gmail_token = await google_access_token(str(user["user_id"]), account_id)
        except Exception as exc:
            raise HTTPException(status_code=424, detail="The linked Gmail account is unavailable or requires reconnection.") from exc
        recipient_value = recipient
        message_type = "email"
    else:
        whatsapp_phone_number_id, separator, whatsapp_recipient = external_id.partition(":")
        if not separator or not whatsapp_phone_number_id or not whatsapp_recipient:
            raise HTTPException(status_code=422, detail="WhatsApp conversation is missing its phone-number or recipient identity.")
        last_inbound_at = await session.scalar(text("""
            SELECT sent_at FROM pamasmma_messages
            WHERE user_id=:user_id AND conversation_id=:conversation_id AND direction='inbound'
            ORDER BY sent_at DESC NULLS LAST,created_at DESC LIMIT 1
        """), {"user_id": user["user_id"], "conversation_id": conversation_id})
        if not last_inbound_at or last_inbound_at < datetime.now(UTC) - timedelta(hours=24):
            raise HTTPException(
                status_code=422,
                detail="The WhatsApp 24-hour customer-service window is closed. Approved template delivery is not enabled yet.",
            )
        account = (await session.execute(text("""
            SELECT id,external_account_id,access_token_enc,status
            FROM pamasmma_social_accounts
            WHERE user_id=:user_id AND platform='whatsapp'
              AND external_account_id=:phone_number_id AND status='active'
            LIMIT 1
        """), {"user_id": user["user_id"], "phone_number_id": whatsapp_phone_number_id})).mappings().first()
        if not account:
            raise HTTPException(status_code=424, detail="No active WhatsApp Business account is connected for this conversation.")
        whatsapp_token = decrypt_secret(str(account["access_token_enc"]))
        whatsapp_account_id = str(account["id"])
        provider_account_id = whatsapp_account_id
        recipient_value = whatsapp_recipient
        message_type = "text"

    message_id = uuid.uuid4()
    metadata = {
        "client_request_id": body.idempotency_key,
        "provider": provider,
        "delivery_state": "sending",
        "recipient": recipient_value,
        "account_id": provider_account_id,
    }
    (await session.execute(text("""
        INSERT INTO pamasmma_messages
          (id,user_id,conversation_id,direction,message_type,body,delivery_status,metadata)
        VALUES (:id,:user_id,:conversation_id,'outbound',:message_type,:body,'queued',CAST(:metadata AS jsonb))
        RETURNING id,direction,message_type,body,delivery_status,created_at
    """), {"id": message_id, "user_id": user["user_id"], "conversation_id": conversation_id,
           "message_type": message_type, "body": body.body,
           "metadata": json.dumps(metadata)})).mappings().one()
    await session.commit()

    try:
        if provider == "gmail":
            from app.integrations.google import send_message as google_send_message
            provider_result = await google_send_message(
                str(gmail_token),
                {"to": [recipient_value], "subject": subject, "body": body.body},
            )
            provider_message_id = str(provider_result.get("id") or "") or None
        else:
            provider_result = await get_provider(Platform.WHATSAPP).publish(
                str(whatsapp_token),
                PublishCommand(
                    account_id=str(whatsapp_account_id),
                    text=body.body,
                    platform_options={"to": recipient_value},
                ),
                str(whatsapp_phone_number_id),
            )
            messages = provider_result.get("messages") or []
            provider_message_id = str(messages[0].get("id") or "") if messages else None
            provider_message_id = provider_message_id or None
    except Exception as exc:
        status_code = getattr(exc, "status_code", None)
        definite_rejection = (
            isinstance(status_code, int)
            and 400 <= status_code < 500
            and status_code not in {408, 425, 429}
        ) or (
            isinstance(exc, SocialProviderError)
            and exc.code in {"api_version_not_configured", "recipient_required", "oauth_not_applicable"}
        )
        if definite_rejection:
            await session.execute(text("""
                UPDATE pamasmma_messages
                SET delivery_status='failed',
                    metadata=metadata || CAST(:metadata AS jsonb)
                WHERE id=:id AND user_id=:user_id
            """), {"id": message_id, "user_id": user["user_id"],
                   "metadata": json.dumps({"delivery_state": "rejected", "error_code": getattr(exc, "code", "provider_rejected")})})
            await session.commit()
            raise HTTPException(status_code=502, detail="The provider rejected the message. It was not marked as sent.") from exc
        await session.execute(text("""
            UPDATE pamasmma_messages
            SET metadata=metadata || CAST(:metadata AS jsonb)
            WHERE id=:id AND user_id=:user_id
        """), {"id": message_id, "user_id": user["user_id"],
               "metadata": json.dumps({"delivery_state": "outcome_unknown", "error_code": getattr(exc, "code", "provider_outcome_unknown")})})
        await session.commit()
        raise HTTPException(
            status_code=502,
            detail="The provider outcome is uncertain. PAMASMMA blocked automatic resend; check the provider before retrying.",
        ) from exc

    sent_at = datetime.now(UTC)
    row = (await session.execute(text("""
        UPDATE pamasmma_messages
        SET provider_message_id=:provider_message_id,delivery_status='sent',sent_at=:sent_at,
            metadata=metadata || CAST(:metadata AS jsonb)
        WHERE id=:id AND user_id=:user_id
        RETURNING id,direction,message_type,body,delivery_status,provider_message_id,sent_at,created_at
    """), {"provider_message_id": provider_message_id, "sent_at": sent_at,
           "metadata": json.dumps({"delivery_state": "accepted_by_provider"}), "id": message_id,
           "user_id": user["user_id"]})).mappings().one()
    await session.execute(text("""
        UPDATE pamasmma_conversations
        SET last_message_at=:sent_at,updated_at=now()
        WHERE id=:conversation_id AND user_id=:user_id
    """), {"sent_at": sent_at, "conversation_id": conversation_id, "user_id": user["user_id"]})
    await session.commit()
    return {"message": dict(row), "status": "sent", "duplicate": False}


@communications_router.post("/{conversation_id}/messages/{message_id}/reconcile")
async def reconcile_uncertain_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: MessageReconcile,
    user: CurrentUser,
    db: Database,
) -> dict:
    """Clear an uncertain send only after the owner confirms it was not delivered."""
    session = _require_db(db)
    if not body.confirm_not_delivered:
        raise HTTPException(
            status_code=409,
            detail="Explicit confirmation that the provider did not deliver this message is required.",
        )
    row = (await session.execute(text("""
        SELECT id,delivery_status,metadata
        FROM pamasmma_messages
        WHERE id=:message_id AND conversation_id=:conversation_id AND user_id=:user_id
          AND direction='outbound'
        FOR UPDATE
    """), {"message_id": message_id, "conversation_id": conversation_id,
           "user_id": user["user_id"]})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Outbound message not found.")
    metadata = row["metadata"] or {}
    if row["delivery_status"] != "queued" or metadata.get("delivery_state") not in {"sending", "outcome_unknown"}:
        raise HTTPException(status_code=409, detail="Only messages with an uncertain delivery outcome can be reconciled.")
    await session.execute(text("""
        UPDATE pamasmma_messages
        SET delivery_status='failed',
            metadata=metadata || CAST(:metadata AS jsonb)
        WHERE id=:message_id AND conversation_id=:conversation_id AND user_id=:user_id
    """), {"message_id": message_id, "conversation_id": conversation_id, "user_id": user["user_id"],
           "metadata": json.dumps({"delivery_state": "reconciled_not_delivered",
                                   "reconciled_at": datetime.now(UTC).isoformat()})})
    await session.commit()
    return {"message_id": str(message_id), "status": "failed", "reconciled": True}
