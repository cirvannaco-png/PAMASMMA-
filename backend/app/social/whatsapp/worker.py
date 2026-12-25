"""Durable, permissionless customer conversation processing for WhatsApp."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.intelligence.engine import CognitiveEngine
from app.jarvis.scope import jarvis_memory_scope
from app.jarvis.service import (
    begin_turn,
    create_conversation,
    finish_turn,
    list_conversations,
)
from app.jarvis.system import JarvisSystem
from app.models.jarvis import JarvisMessage
from app.social.contracts import PublishCommand
from app.social.providers.messaging import WhatsAppProvider
from app.social.whatsapp.customer import WhatsAppCustomerSystem
from app.social.whatsapp.identity import resolve_whatsapp_identity

log = logging.getLogger(__name__)
MAX_BATCH = 10
MAX_ATTEMPTS = 5


def _text_from_payload(message_type: str, payload: dict) -> str:
    if message_type == "text":
        text_value = (payload.get("text") or {}).get("body")
        if isinstance(text_value, str) and text_value.strip():
            return text_value.strip()[:12000]
    return (
        "Thanks for contacting us. I can currently read text messages. "
        "Please send your question as a text message."
    )


def _inside_customer_service_window(timestamp: str) -> bool:
    try:
        received = datetime.fromtimestamp(int(timestamp), tz=UTC)
    except (TypeError, ValueError, OverflowError):
        return False
    age = datetime.now(UTC) - received
    return timedelta(0) <= age <= timedelta(hours=24)


async def _claim_one() -> dict | None:
    if AsyncSessionLocal is None:
        raise RuntimeError("WhatsApp processing requires durable PostgreSQL.")
    async with AsyncSessionLocal() as session:
        await session.execute(
            text(
                """
                UPDATE pamasmma_whatsapp_inbox
                SET status = 'failed', lease_expires_at = NULL,
                    last_error = 'Processing lease expired too many times; manual inspection required.'
                WHERE status = 'processing' AND lease_expires_at < now()
                  AND attempts >= :max_attempts
                """
            ),
            {"max_attempts": MAX_ATTEMPTS},
        )
        await session.execute(
            text(
                """
                UPDATE pamasmma_whatsapp_inbox
                SET status = 'failed', lease_expires_at = NULL,
                    last_error = 'Outbound send lease expired; delivery outcome is ambiguous and was not replayed.'
                WHERE status = 'sending' AND lease_expires_at < now()
                """
            )
        )
        await session.execute(
            text(
                """
                UPDATE pamasmma_whatsapp_inbox
                SET status = 'failed', lease_expires_at = NULL,
                    last_error = 'Outbound delivery reached the retry limit; manual inspection required.'
                WHERE status = 'reply_ready' AND attempts >= :max_attempts
                """
            ),
            {"max_attempts": MAX_ATTEMPTS},
        )
        result = await session.execute(
            text(
                """
                WITH candidate AS (
                    SELECT id
                    FROM pamasmma_whatsapp_inbox
                    WHERE (
                        status = 'queued'
                        AND COALESCE(next_attempt_at, received_at) <= now()
                    ) OR (
                        status = 'reply_ready'
                        AND attempts < :max_attempts
                        AND COALESCE(next_attempt_at, received_at) <= now()
                    ) OR (
                        status = 'processing'
                        AND lease_expires_at < now()
                        AND attempts < :max_attempts
                    )
                    ORDER BY received_at
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE pamasmma_whatsapp_inbox AS inbox
                SET status = CASE
                        WHEN inbox.status = 'reply_ready' THEN 'sending'
                        ELSE 'processing'
                    END,
                    attempts = inbox.attempts + 1,
                    lease_expires_at = now() + interval '5 minutes',
                    next_attempt_at = NULL
                FROM candidate
                WHERE inbox.id = candidate.id
                RETURNING inbox.*
                """
            ),
            {"max_attempts": MAX_ATTEMPTS},
        )
        row = result.mappings().first()
        await session.commit()
        return dict(row) if row else None


async def _set_retry(row_id, attempts: int, error: str) -> None:
    if AsyncSessionLocal is None:
        return
    terminal = attempts >= MAX_ATTEMPTS
    delay = min(30 * (2 ** max(attempts - 1, 0)), 3600)
    async with AsyncSessionLocal() as session:
        await session.execute(
            text(
                """
                UPDATE pamasmma_whatsapp_inbox
                SET status = :status,
                    lease_expires_at = NULL,
                    next_attempt_at = CASE WHEN :terminal THEN NULL
                        ELSE now() + (:delay * interval '1 second') END,
                    last_error = :error
                WHERE id = :id AND status = 'processing'
                """
            ),
            {
                "id": row_id,
                "status": "failed" if terminal else "queued",
                "terminal": terminal,
                "delay": delay,
                "error": error[:2000],
            },
        )
        await session.commit()


async def _generate_customer_reply(row: dict) -> str:
    settings = get_settings()
    if (
        not settings.social_whatsapp_phone_number_id
        or row["phone_number_id"] != settings.social_whatsapp_phone_number_id
    ):
        raise ValueError("Inbound message belongs to an unconfigured WhatsApp number.")

    payload = row["message_payload"] or {}
    if not _inside_customer_service_window(row["provider_timestamp"]):
        if AsyncSessionLocal is not None:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    text(
                        """
                        UPDATE pamasmma_whatsapp_inbox
                        SET status = 'processed', lease_expires_at = NULL,
                            last_error = 'Outside the 24-hour customer service window; an approved template is required.'
                        WHERE id = :id AND status = 'processing'
                        """
                    ),
                    {"id": row["id"]},
                )
                await session.commit()
        return ""

    if row["message_type"] != "text":
        return _text_from_payload(row["message_type"], payload)
    user_text = _text_from_payload(row["message_type"], payload)

    identity = resolve_whatsapp_identity(
        phone_number_id=row["phone_number_id"],
        sender_wa_id=row["sender_wa_id"],
        founder_wa_id=settings.social_whatsapp_founder_wa_id,
        founder_user_id=settings.founder_user_id,
        authorized_users=settings.social_whatsapp_authorized_users,
        secret_key=settings.secret_key or "",
    )
    principal_id = identity.principal_id
    memory_scope = jarvis_memory_scope(principal_id)
    if AsyncSessionLocal is None:
        raise RuntimeError("WhatsApp processing requires durable PostgreSQL.")

    async with AsyncSessionLocal() as session:
        existing_user = await session.scalar(
            select(JarvisMessage).where(
                JarvisMessage.user_id == principal_id,
                JarvisMessage.metadata_["idempotency_key"].as_string()
                == row["provider_message_id"],
                JarvisMessage.role == "user",
            ).limit(1)
        )
        if existing_user is not None:
            existing_turn_id = (existing_user.metadata_ or {}).get("turn_id")
            if existing_turn_id:
                existing_assistant = await session.scalar(
                    select(JarvisMessage).where(
                        JarvisMessage.user_id == principal_id,
                        JarvisMessage.conversation_id == existing_user.conversation_id,
                        JarvisMessage.metadata_["turn_id"].as_string() == existing_turn_id,
                        JarvisMessage.role == "assistant",
                    ).limit(1)
                )
                if existing_assistant is not None:
                    return existing_assistant.content
        conversations = await list_conversations(session, principal_id, 1)
        conversation = (
            conversations[0]
            if conversations
            else await create_conversation(
                session,
                principal_id,
                "WhatsApp customer conversation",
            )
        )
        turn_id, history, _user_message = await begin_turn(
            session,
            principal_id,
            conversation.id,
            user_text,
            modality="text",
            idempotency_key=row["provider_message_id"],
        )

        system = (
            WhatsAppCustomerSystem(
                memory_scope_id=memory_scope,
                approved_business_context=settings.social_whatsapp_customer_context,
            )
            if identity.kind == "customer"
            else JarvisSystem(memory_scope_id=memory_scope)
        )
        started = datetime.now(UTC)
        result = await CognitiveEngine().run(
            system,
            history,
            principal_id,
            memory_scope_id=memory_scope,
        )
        latency_ms = (datetime.now(UTC) - started).total_seconds() * 1000
        trace = result.trace.model_dump(mode="json")
        await system._post_invoke(
            user_id=principal_id,
            query=user_text,
            response=result.response,
            latency_ms=latency_ms,
            trace=trace,
        )
        assistant_message = await finish_turn(
            session,
            principal_id,
            conversation.id,
            turn_id,
            result.response,
            modality="text",
        )
        if assistant_message is None:
            raise RuntimeError("WhatsApp customer conversation lease expired.")
        return result.response[:4000]


async def _save_reply(row_id, reply: str) -> None:
    if AsyncSessionLocal is None:
        raise RuntimeError("WhatsApp processing requires durable PostgreSQL.")
    async with AsyncSessionLocal() as session:
        await session.execute(
            text(
                """
                UPDATE pamasmma_whatsapp_inbox
                SET status = 'reply_ready', reply_text = :reply,
                    lease_expires_at = NULL, next_attempt_at = NULL,
                    last_error = NULL
                WHERE id = :id AND status = 'processing'
                """
            ),
            {"id": row_id, "reply": reply},
        )
        await session.commit()


async def _send_customer_reply(row: dict) -> None:
    settings = get_settings()
    if not settings.social_whatsapp_access_token or not settings.social_whatsapp_phone_number_id:
        if AsyncSessionLocal is not None:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    text(
                        """
                        UPDATE pamasmma_whatsapp_inbox
                        SET status = 'reply_ready', lease_expires_at = NULL,
                            next_attempt_at = now() + interval '5 minutes',
                            last_error = 'WhatsApp access token or phone number ID is not configured.'
                        WHERE id = :id AND status = 'sending'
                        """
                    ),
                    {"id": row["id"]},
                )
                await session.commit()
        return

    if row["phone_number_id"] != settings.social_whatsapp_phone_number_id:
        raise ValueError("Refusing to send from an unconfigured WhatsApp number.")

    command = PublishCommand(
        account_id=settings.social_whatsapp_phone_number_id,
        text=row["reply_text"] or "",
        platform_options={"to": row["sender_wa_id"]},
    )
    result = await WhatsAppProvider().publish(
        settings.social_whatsapp_access_token,
        command,
        settings.social_whatsapp_phone_number_id,
    )
    messages = result.get("messages") or []
    provider_message_id = (
        str(messages[0].get("id")) if messages and messages[0].get("id") else None
    )
    if AsyncSessionLocal is None:
        raise RuntimeError("WhatsApp processing requires durable PostgreSQL.")
    async with AsyncSessionLocal() as session:
        await session.execute(
            text(
                """
                UPDATE pamasmma_whatsapp_inbox
                SET status = 'processed', outbound_message_id = :outbound_id,
                    processed_at = now(), lease_expires_at = NULL, last_error = NULL
                WHERE id = :id AND status = 'sending'
                """
            ),
            {"id": row["id"], "outbound_id": provider_message_id},
        )
        await session.commit()


async def process_whatsapp_inbox(limit: int = MAX_BATCH) -> int:
    """Process a bounded batch. Expired sends are not replayed to avoid duplicate replies."""
    if not get_settings().is_persistent or AsyncSessionLocal is None:
        raise RuntimeError("WhatsApp inbox worker requires PostgreSQL.")
    processed = 0
    for _ in range(min(max(limit, 1), MAX_BATCH)):
        row = await _claim_one()
        if row is None:
            break
        if row["status"] == "processing":
            try:
                reply = await _generate_customer_reply(row)
                if reply:
                    await _save_reply(row["id"], reply)
            except Exception as exc:
                log.exception("WhatsApp customer reply generation failed")
                await _set_retry(row["id"], row["attempts"], str(exc))
        elif row["status"] == "sending":
            try:
                await _send_customer_reply(row)
            except Exception as exc:
                # The provider may have accepted a request before a network error.
                # Do not automatically replay a potentially delivered message.
                log.exception("WhatsApp outbound delivery outcome is ambiguous")
                if AsyncSessionLocal is not None:
                    async with AsyncSessionLocal() as session:
                        await session.execute(
                            text(
                                """
                                UPDATE pamasmma_whatsapp_inbox
                                SET status = 'failed', lease_expires_at = NULL,
                                    last_error = :error
                                WHERE id = :id AND status = 'sending'
                                """
                            ),
                            {
                                "id": row["id"],
                                "error": f"Ambiguous outbound delivery: {exc}"[:2000],
                            },
                        )
                        await session.commit()
        processed += 1
    return processed
