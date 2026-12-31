"""Provider-neutral persistence helpers for the unified communications inbox."""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

SUPPORTED_PROVIDERS = {
    "gmail", "outlook", "telegram", "whatsapp", "slack", "discord", "linkedin"
}


async def ingest_message(
    db: AsyncSession,
    *,
    user_id: str,
    provider: str,
    external_conversation_id: str,
    provider_message_id: str,
    direction: str,
    body: str,
    sent_at: datetime | None = None,
    contact_id: uuid.UUID | None = None,
    title: str = "",
    message_type: str = "text",
    attachments: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
) -> tuple[uuid.UUID, bool]:
    """Idempotently normalize a provider message into the user's inbox."""
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError("unsupported_provider")
    if direction not in {"inbound", "outbound"}:
        raise ValueError("invalid_message_direction")
    if not external_conversation_id or len(external_conversation_id) > 255:
        raise ValueError("invalid_conversation_id")
    if not provider_message_id or len(provider_message_id) > 255:
        raise ValueError("invalid_provider_message_id")
    if len(body) > 10000:
        raise ValueError("message_body_too_large")

    if contact_id is not None:
        owned = await db.scalar(text("""
            SELECT id FROM pamasmma_contacts
            WHERE id=:contact_id AND user_id=:user_id AND archived_at IS NULL
        """), {"contact_id": contact_id, "user_id": user_id})
        if owned is None:
            raise ValueError("contact_not_owned")

    conversation_id = await db.scalar(text("""
        INSERT INTO pamasmma_conversations
          (id,user_id,contact_id,provider,external_conversation_id,title,last_message_at)
        VALUES (:id,:user_id,:contact_id,:provider,:external_id,:title,:sent_at)
        ON CONFLICT (user_id,provider,external_conversation_id)
        DO UPDATE SET
          contact_id=COALESCE(EXCLUDED.contact_id,pamasmma_conversations.contact_id),
          title=CASE WHEN EXCLUDED.title <> '' THEN EXCLUDED.title ELSE pamasmma_conversations.title END,
          last_message_at=GREATEST(pamasmma_conversations.last_message_at,EXCLUDED.last_message_at),
          updated_at=now()
        RETURNING id
    """), {"id": uuid.uuid4(), "user_id": user_id, "contact_id": contact_id,
           "provider": provider, "external_id": external_conversation_id,
           "title": title[:255], "sent_at": sent_at or datetime.now(UTC)})
    message_id = uuid.uuid4()
    inserted = await db.scalar(text("""
        INSERT INTO pamasmma_messages
          (id,user_id,conversation_id,provider_message_id,direction,message_type,
           body,attachments,delivery_status,metadata,sent_at)
        VALUES (:id,:user_id,:conversation_id,:provider_message_id,:direction,:message_type,
                :body,CAST(:attachments AS jsonb),:delivery_status,CAST(:metadata AS jsonb),:sent_at)
        ON CONFLICT (user_id,conversation_id,provider_message_id) DO NOTHING
        RETURNING id
    """), {"id": message_id, "user_id": user_id, "conversation_id": conversation_id,
           "provider_message_id": provider_message_id, "direction": direction,
           "message_type": message_type[:32], "body": body,
           "attachments": json.dumps(attachments or []),
           "delivery_status": "received" if direction == "inbound" else "sent",
           "metadata": json.dumps(metadata or {}), "sent_at": sent_at or datetime.now(UTC)})
    if inserted is not None and direction == "inbound":
        await db.execute(text("""
            UPDATE pamasmma_conversations
            SET unread_count=unread_count+1,updated_at=now()
            WHERE id=:conversation_id AND user_id=:user_id
        """), {"conversation_id": conversation_id, "user_id": user_id})
    return conversation_id, inserted is not None
