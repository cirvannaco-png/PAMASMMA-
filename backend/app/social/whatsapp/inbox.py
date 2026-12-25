"""PostgreSQL repository for idempotent WhatsApp inbound message ingestion."""
from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def persist_inbound_messages(
    db: AsyncSession,
    messages: list[dict[str, Any]],
) -> tuple[int, int]:
    """Persist normalized messages and commit before the webhook is acknowledged."""
    inserted = 0
    for item in messages:
        result = await db.execute(
            text(
                """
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
                """
            ),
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
        inserted += 1 if result.scalar_one_or_none() is not None else 0

    await db.commit()
    return len(messages), inserted
