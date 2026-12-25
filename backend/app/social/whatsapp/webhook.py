"""Unauthenticated Meta webhook boundary with signature verification and durable inbox."""
from __future__ import annotations

import logging
import secrets
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.social.whatsapp.inbox import persist_inbound_messages
from app.social.whatsapp.security import (
    MAX_WEBHOOK_BYTES,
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
    background_tasks: BackgroundTasks,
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
    if not settings.social_whatsapp_phone_number_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp business phone number ID is not configured.",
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
        if body_size > MAX_WEBHOOK_BYTES:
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
    if any(
        item["phone_number_id"] != settings.social_whatsapp_phone_number_id
        for item in messages
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook event belongs to an unconfigured WhatsApp business number.",
        )
    received, inserted = await persist_inbound_messages(db, messages)
    if inserted:
        # The durable inbox is committed first; this best-effort fast path starts
        # the reply immediately after Meta receives its webhook acknowledgement.
        from app.social.whatsapp.worker import process_whatsapp_inbox

        background_tasks.add_task(
            process_whatsapp_inbox,
            limit=min(inserted, 10),
        )

    log.info(
        "WhatsApp webhook accepted",
        extra={"message_count": received, "inserted_count": inserted},
    )
    return {
        "status": "accepted",
        "received_messages": received,
        "new_messages": inserted,
        "duplicates": received - inserted,
    }
