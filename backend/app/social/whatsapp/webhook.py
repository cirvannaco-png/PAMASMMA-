"""Unauthenticated Meta webhook boundary with signature verification and durable inbox."""
from __future__ import annotations

import json
import logging
import secrets
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.social.whatsapp.security import (
    extract_inbound_messages,
    parse_webhook_json,
    verify_meta_signature,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks/whatsapp", tags=["WhatsApp Webhooks"])
DbSession = Annotated[AsyncSession | None, Depends(get_db)]


@router.get("", response_class=PlainTextResponse)
async def verify_whatsapp_webhook(
    mode: str | None = Query(default=None, alias="hub.mode"),
    verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    challenge: str | None = Query(default=None, alias="hub.challenge"),
) -> PlainTextResponse:
    """Complete Meta's webhook subscription challenge."""
    configured = get_settings().social_whatsapp_webhook_verify_token
    if configured is None or not configured.get_secret_value():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp webhook verification is not configured.",
        )
    expected = configured.get_secret_value()
    if mode != "subscribe" or not verify_token or not secrets.compare_digest(
        verify_token, expected
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Webhook verification failed.")
    if challenge is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Webhook challenge is missing.")
    return PlainTextResponse(challenge)


@router.post("")
async def receive_whatsapp_webhook(
    request: Request,
    db: DbSession,
    signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> dict:
    """Verify and persist inbound message events before acknowledging Meta."""
    settings = get_settings()
    app_secret = settings.social_whatsapp_app_secret
    if app_secret is None or not app_secret.get_secret_value():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp webhook signature verification is not configured.",
        )
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp webhook ingestion requires durable PostgreSQL.",
        )

    body_chunks: list[bytes] = []
    body_size = 0
    async for chunk in request.stream():
        body_size += len(chunk)
        if body_size > 1_048_576:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Webhook payload is too large.",
            )
        body_chunks.append(chunk)
    raw_body = b"".join(body_chunks)
    if not verify_meta_signature(raw_body, signature, app_secret.get_secret_value()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature.")

    try:
        payload = parse_webhook_json(raw_body)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if payload.get("object") != "whatsapp_business_account":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unexpected webhook object.")

    messages = extract_inbound_messages(payload)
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
                    :message_type, :provider_timestamp,
                    CAST(:message_payload AS jsonb)
                )
                ON CONFLICT (provider_message_id) DO NOTHING
                """
            ),
            {
                "id": uuid.uuid4(),
                **{key: item[key] for key in (
                    "provider_message_id", "phone_number_id", "sender_wa_id",
                    "message_type", "provider_timestamp",
                )},
                "message_payload": json.dumps(item["message_payload"]),
            },
        )
        inserted += max(result.rowcount or 0, 0)

    # Commit the durable inbox before acknowledging Meta. A successful HTTP
    # response must never race ahead of the PostgreSQL transaction.
    await db.commit()

    log.info(
        "WhatsApp webhook accepted",
        extra={"message_count": len(messages), "inserted_count": inserted},
    )
    return {
        "status": "accepted",
        "received_messages": len(messages),
        "new_messages": inserted,
        "duplicates": len(messages) - inserted,
    }
