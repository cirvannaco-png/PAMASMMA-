"""PostgreSQL repository for WhatsApp ingestion and unified inbox projection."""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def _message_body(message_type: str, payload: dict[str, Any]) -> str:
    if message_type == "text":
        return str((payload.get("text") or {}).get("body") or "")
    if message_type == "image":
        return str((payload.get("image") or {}).get("caption") or "[Image]")
    if message_type == "video":
        return str((payload.get("video") or {}).get("caption") or "[Video]")
    if message_type == "document":
        document = payload.get("document") or {}
        return str(document.get("caption") or document.get("filename") or "[Document]")
    if message_type == "audio":
        return "[Audio message]"
    if message_type == "interactive":
        interactive = payload.get("interactive") or {}
        reply = interactive.get("button_reply") or interactive.get("list_reply") or {}
        return str(reply.get("title") or "[Interactive message]")
    return f"[{message_type or 'Unsupported'} message]"


async def persist_inbound_messages(
    db: AsyncSession,
    messages: list[dict[str, Any]],
) -> tuple[int, int]:
    """Persist webhook messages and project connected accounts into unified inbox."""
    inserted = 0
    for item in messages:
        result = await db.execute(
            text("""
                INSERT INTO pamasmma_whatsapp_inbox
                (
                    id, provider_message_id, phone_number_id, sender_wa_id,
                    message_type, provider_timestamp, message_payload
                )
                VALUES
                (
                    :id, :provider_message_id, :phone_number_id, :sender_wa_id,
                    :message_type, :provider_timestamp, CAST(:message_payload AS jsonb)
                )
                ON CONFLICT (provider_message_id) DO NOTHING
                RETURNING id
            """),
            {
                "id": uuid.uuid4(),
                **{
                    key: item[key]
                    for key in (
                        "provider_message_id",
                        "phone_number_id",
                        "sender_wa_id",
                        "message_type",
                        "provider_timestamp",
                    )
                },
                "message_payload": json.dumps(item["message_payload"]),
            },
        )
        inserted_id = result.scalar_one_or_none()
        if inserted_id is None:
            continue
        inserted += 1

        # Resolve the webhook's phone-number ID to the owner's connected
        # WhatsApp account. Unmapped numbers remain in the raw webhook inbox.
        account = (await db.execute(text("""
            SELECT user_id FROM pamasmma_social_accounts
            WHERE platform='whatsapp' AND external_account_id=:phone_number_id
              AND status='active'
            LIMIT 1
        """), {"phone_number_id": item["phone_number_id"]})).mappings().first()
        if not account:
            continue
        user_id = str(account["user_id"])
        sender_id = str(item["sender_wa_id"])
        contact = (await db.execute(text("""
            SELECT c.id FROM pamasmma_contact_identities i
            JOIN pamasmma_contacts c ON c.id=i.contact_id AND c.user_id=i.user_id
            WHERE i.user_id=:user_id AND i.provider='whatsapp' AND i.external_id=:sender_id
              AND c.archived_at IS NULL
            LIMIT 1
        """), {"user_id": user_id, "sender_id": sender_id})).first()
        contact_id = contact[0] if contact else None
        if contact_id is None:
            contact_id = uuid.uuid4()
            await db.execute(text("""
                INSERT INTO pamasmma_contacts (id,user_id,display_name,phone,metadata)
                VALUES (:id,:user_id,:display_name,:phone,CAST(:metadata AS jsonb))
            """), {"id": contact_id, "user_id": user_id, "display_name": sender_id,
                   "phone": sender_id, "metadata": json.dumps({"source": "whatsapp_webhook"})})
            await db.execute(text("""
                INSERT INTO pamasmma_contact_identities
                  (id,user_id,contact_id,provider,external_id,display_handle)
                VALUES (:id,:user_id,:contact_id,'whatsapp',:external_id,:display_handle)
                ON CONFLICT (user_id,provider,external_id) DO NOTHING
            """), {"id": uuid.uuid4(), "user_id": user_id, "contact_id": contact_id,
                   "external_id": sender_id, "display_handle": sender_id})

        timestamp = item.get("provider_timestamp")
        try:
            sent_at = datetime.fromtimestamp(float(timestamp), UTC) if timestamp else datetime.now(UTC)
        except (TypeError, ValueError, OverflowError):
            sent_at = datetime.now(UTC)
        payload = item.get("message_payload") or {}
        message_type = str(item.get("message_type") or "text")
        conversation_id = (await db.execute(text("""
            INSERT INTO pamasmma_conversations
              (id,user_id,contact_id,provider,external_conversation_id,title,last_message_at,metadata)
            VALUES (:id,:user_id,:contact_id,'whatsapp',:external_id,:title,:sent_at,
                    CAST(:metadata AS jsonb))
            ON CONFLICT (user_id,provider,external_conversation_id)
            DO UPDATE SET last_message_at=GREATEST(pamasmma_conversations.last_message_at,EXCLUDED.last_message_at),
                          updated_at=now(),contact_id=COALESCE(pamasmma_conversations.contact_id,EXCLUDED.contact_id)
            RETURNING id
        """), {"id": uuid.uuid4(), "user_id": user_id, "contact_id": contact_id,
               "external_id": f"{item['phone_number_id']}:{sender_id}",
               "title": sender_id, "sent_at": sent_at,
               "metadata": json.dumps({"phone_number_id": item["phone_number_id"],
                                       "sender_wa_id": sender_id})})).scalar_one()
        message_inserted = await db.scalar(text("""
            INSERT INTO pamasmma_messages
              (id,user_id,conversation_id,provider_message_id,direction,message_type,body,
               delivery_status,metadata,sent_at)
            VALUES (:id,:user_id,:conversation_id,:provider_message_id,'inbound',:message_type,:body,
                    'received',CAST(:metadata AS jsonb),:sent_at)
            ON CONFLICT (user_id,conversation_id,provider_message_id) DO NOTHING
            RETURNING id
        """), {"id": uuid.uuid4(), "user_id": user_id, "conversation_id": conversation_id,
               "provider_message_id": str(item["provider_message_id"]),
               "message_type": message_type[:32], "body": _message_body(message_type, payload)[:30000],
               "metadata": json.dumps({"phone_number_id": item["phone_number_id"],
                                       "sender_wa_id": sender_id}),
               "sent_at": sent_at})
        if message_inserted:
            await db.execute(text("""
                UPDATE pamasmma_conversations SET unread_count=unread_count+1
                WHERE id=:id AND user_id=:user_id
            """), {"id": conversation_id, "user_id": user_id})

    await db.commit()
    return len(messages), inserted
