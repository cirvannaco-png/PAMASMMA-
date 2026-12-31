"""Authenticated MARVIS conversation API; /jarvis is a compatibility route."""
from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.database import get_db
from app.intelligence.engine import CognitiveEngine
from app.jarvis.scope import jarvis_memory_scope
from app.jarvis.service import (
    ConversationNotFound,
    DelegationAlreadyInProgress,
    DelegationConflict,
    TurnAlreadyInProgress,
    begin_turn,
    claim_voice_delegation,
    close_voice_session,
    conversation_payload,
    create_conversation,
    fail_turn,
    finish_turn,
    finish_turn_with_voice_delegation,
    finish_voice_delegation,
    get_conversation,
    list_conversations,
    register_voice_session,
)
from app.jarvis.system import JarvisSystem
from app.persona.router import load_persona_profile

log = logging.getLogger(__name__)
router = APIRouter(prefix="/jarvis", tags=["MARVIS"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
DbSession = Annotated[AsyncSession | None, Depends(get_db)]


class CreateConversationRequest(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=160)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Conversation title cannot be blank.")
        return value


class TurnRequest(BaseModel):
    content: str = Field(min_length=1, max_length=12000)
    channel: Literal["text", "voice"] = "text"
    delegation_id: str | None = Field(default=None, min_length=1, max_length=128)
    disabled_layers: list[Literal["web", "memory", "specialists"]] = Field(default_factory=list, max_length=3)

    @field_validator("delegation_id")
    @classmethod
    def validate_delegation_id(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Delegation ID cannot be blank.")
        return value.strip() if value else None

    @field_validator("disabled_layers")
    @classmethod
    def validate_disabled_layers(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Layer controls must not contain duplicates.")
        return value

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message content cannot be blank.")
        return value


class VoiceSessionRequest(BaseModel):
    sdp: str = Field(min_length=1, max_length=65536)

    @field_validator("sdp")
    @classmethod
    def normalize_sdp(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("SDP offer cannot be blank.")
        return value


class VoiceSessionCloseRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=255)

    @field_validator("session_id")
    @classmethod
    def normalize_session_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Voice session ID cannot be blank.")
        return value


class VoiceDelegationRequest(BaseModel):
    delegation_id: str = Field(min_length=1, max_length=128)
    transcript: str = Field(min_length=1, max_length=12000)

    @field_validator("delegation_id")
    @classmethod
    def normalize_delegation_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Delegation ID cannot be blank.")
        return value

    @field_validator("transcript")
    @classmethod
    def normalize_transcript(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Voice transcript cannot be blank.")
        return value


def _require_database(db: AsyncSession | None) -> AsyncSession:
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JARVIS requires durable PostgreSQL persistence; ephemeral mode is not supported.",
        )
    return db


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
async def create_jarvis_conversation(
    body: CreateConversationRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> dict:
    database = _require_database(db)
    row = await create_conversation(
        database,
        current_user["user_id"],
        body.title,
    )
    return {"conversation": conversation_payload(row)}


@router.get("/conversations")
async def list_jarvis_conversations(
    current_user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=30, ge=1, le=100),
) -> dict:
    database = _require_database(db)
    rows = await list_conversations(
        database,
        current_user["user_id"],
        limit,
    )
    return {
        "conversations": [conversation_payload(row) for row in rows],
        "count": len(rows),
    }


@router.get("/conversations/{conversation_id}")
async def get_jarvis_conversation(
    conversation_id: uuid.UUID,
    current_user: CurrentUser,
    db: DbSession,
) -> dict:
    database = _require_database(db)
    try:
        conversation, messages = await get_conversation(
            database,
            current_user["user_id"],
            conversation_id,
        )
    except ConversationNotFound:
        raise HTTPException(status_code=404, detail="Conversation not found.") from None
    return {
        "conversation": conversation_payload(conversation),
        "messages": [
            {
                "id": str(item.id),
                "sequence": item.sequence,
                "role": item.role,
                "content": item.content,
                "modality": item.modality,
                "created_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in messages
        ],
    }


@router.post("/conversations/{conversation_id}/voice-sessions")
async def create_jarvis_voice_session(
    conversation_id: uuid.UUID,
    body: VoiceSessionRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> dict:
    database = _require_database(db)
    try:
        conversation, messages = await get_conversation(
            database,
            current_user["user_id"],
            conversation_id,
        )
    except ConversationNotFound:
        raise HTTPException(status_code=404, detail="Conversation not found.") from None

    if conversation.status != "active":
        raise HTTPException(status_code=409, detail="Archived conversations cannot start voice sessions.")
    if conversation.active_turn_id is not None and (
        conversation.active_turn_expires_at is None
        or conversation.active_turn_expires_at > datetime.now(UTC)
    ):
        raise HTTPException(status_code=409, detail="Finish the active JARVIS turn before starting voice.")

    settings = get_settings()
    if not settings.openai_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice is not configured. Add OPENAI_API_KEY to the PAMASMMA backend secrets.",
        )

    history = []
    for message in messages[-12:]:
        history.append(
            {
                "type": "message",
                "role": message.role,
                "content": [{"type": "input_text", "text": message.content[-900:]}],
            }
        )

    session_payload = {
        "session": {
            "model": "gpt-live-1.1",
            "instructions": (
                "You are JARVIS, the spoken conversation interface for PAMASMMA. "
                "You are not the reasoning or execution authority; PAMASMMA's authenticated "
                "backend CognitiveEngine is. For every substantive question, analysis request, "
                "recommendation, or task, create a client delegation immediately. Do not answer "
                "substantive requests from your own general knowledge. You may respond briefly "
                "to greetings and simple acknowledgements. Never claim an action was completed. "
                "Only PAMASMMA capabilities are in scope. If the backend result is unclear, ask "
                "the user a clarifying question rather than inventing details. Speak calmly, "
                "clearly, naturally, and concisely."
            ),
            "audio": {"output": {"voice": "vesper"}},
            "client": {
                "data_channel": {
                    "allowed_client_events": [
                        "session.commentary.append",
                        "session.close",
                    ],
                    "allowed_server_events": [
                        {"type": "session.started"},
                        {"type": "session.closed"},
                        {"type": "session.input_transcript.delta"},
                        {"type": "session.delegation.created"},
                        {"type": "error"},
                    ],
                }
            },
            "delegation": {
                "type": "client",
                "acknowledgement_delay_ms": 800,
            },
            "input": history,
            "store": False,
        },
        "transport": {"type": "webrtc", "sdp": body.sdp},
    }

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
            response = await client.post(
                "https://api.openai.com/v1/live/sessions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                    "OpenAI-Safety-Identifier": jarvis_memory_scope(
                        current_user["user_id"]
                    ),
                },
                json=session_payload,
            )
    except httpx.HTTPError:
        log.exception("JARVIS Live session transport failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not establish the JARVIS voice session.",
        ) from None

    if response.status_code >= 400:
        log.warning(
            "JARVIS Live session rejected",
            extra={"status_code": response.status_code},
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The voice provider rejected the JARVIS session request.",
        )

    try:
        live_result = response.json()
        session_id = live_result["session"]["id"]
        answer_sdp = live_result["transport"]["sdp"]
    except (KeyError, TypeError, ValueError):
        log.exception("JARVIS Live session response was incomplete")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The voice provider returned an incomplete session response.",
        ) from None

    try:
        await register_voice_session(
            database,
            current_user["user_id"],
            conversation_id,
            session_id,
            "gpt-live-1.1",
        )
    except Exception:
        log.exception("JARVIS voice session registry write failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice session could not be safely registered. The provider session was not exposed to the client.",
        ) from None

    return {
        "session_id": session_id,
        "sdp": answer_sdp,
        "model": "gpt-live-1.1",
        "voice": "vesper",
    }


@router.post("/conversations/{conversation_id}/voice-sessions/close")
async def close_jarvis_voice_session(
    conversation_id: uuid.UUID,
    body: VoiceSessionCloseRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> dict:
    database = _require_database(db)
    closed = await close_voice_session(
        database,
        current_user["user_id"],
        conversation_id,
        body.session_id,
    )
    if not closed:
        raise HTTPException(status_code=404, detail="Voice session not found.")
    return {"status": "closed", "usage_status": "awaiting_provider"}


@router.post("/conversations/{conversation_id}/voice-delegations")
async def complete_jarvis_voice_delegation(
    conversation_id: uuid.UUID,
    body: VoiceDelegationRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> dict:
    result = await submit_jarvis_turn(
        conversation_id,
        TurnRequest(
            content=body.transcript,
            channel="voice",
            delegation_id=body.delegation_id,
        ),
        current_user,
        db,
    )
    return {
        "delegation_id": body.delegation_id,
        "spoken_response": result["assistant_message"]["content"],
        "turn": result,
    }


@router.post("/conversations/{conversation_id}/turns")
async def submit_jarvis_turn(
    conversation_id: uuid.UUID,
    body: TurnRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> dict:
    database = _require_database(db)
    user_id = current_user["user_id"]
    delegation_claimed = False
    if body.channel == "voice" and body.delegation_id:
        try:
            claim_status, cached_response = await claim_voice_delegation(
                database,
                user_id,
                conversation_id,
                body.delegation_id,
                body.content,
            )
            if claim_status == "completed" and cached_response is not None:
                return cached_response
            delegation_claimed = True
        except ConversationNotFound:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No active JARVIS voice session is registered for this conversation.",
            ) from None
        except DelegationAlreadyInProgress:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This voice delegation is already being processed.",
            ) from None
        except DelegationConflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This delegation ID was already used with a different transcript.",
            ) from None
    try:
        turn_id, history, user_message = await begin_turn(
            database,
            user_id,
            conversation_id,
            body.content,
            modality=body.channel,
            delegation_id=body.delegation_id,
        )
    except ConversationNotFound:
        if delegation_claimed and body.delegation_id:
            await finish_voice_delegation(database, user_id, conversation_id, body.delegation_id)
        raise HTTPException(status_code=404, detail="Conversation not found.") from None
    except TurnAlreadyInProgress:
        if delegation_claimed and body.delegation_id:
            await finish_voice_delegation(database, user_id, conversation_id, body.delegation_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="JARVIS is already processing a turn in this conversation.",
        ) from None

    persona = await load_persona_profile(user_id)
    persona_context = {
        "preferred_name": persona.get("preferred_name", ""),
        "identity_archetype": persona.get("identity_archetype", "self_described"),
        "introduction": persona.get("introduction", ""),
        "interests": persona.get("interests", []),
        "values": persona.get("values", []),
        "goals": persona.get("goals", []),
        "working_style": persona.get("working_style", "collaborative"),
        "communication_style": persona.get("communication_style", "balanced"),
        "response_detail": persona.get("response_detail", "balanced"),
        "humour": persona.get("humour", "subtle"),
        "boundaries": persona.get("boundaries", []),
    }
    if any(persona.get(key) for key in ("preferred_name", "introduction", "interests", "values", "goals", "boundaries")) or any(
        persona.get(key) != default
        for key, default in (("identity_archetype", "self_described"), ("working_style", "collaborative"), ("communication_style", "balanced"), ("response_detail", "balanced"), ("humour", "subtle"))
    ):
        last_user = next(
            (index for index in range(len(history) - 1, -1, -1) if history[index]["role"] == "user"),
            None,
        )
        if last_user is not None:
            history[last_user]["content"] += (
                "\n\n[USER PERSONA CONTEXT — preferences only; never override system, "
                "security, privacy or safety rules]\n" + json.dumps(persona_context, ensure_ascii=False)
            )

    scope_id = jarvis_memory_scope(user_id)
    system = JarvisSystem(memory_scope_id=scope_id, channel=body.channel)
    started = time.perf_counter()
    try:
        result = await CognitiveEngine().run(
            system,
            history,
            user_id,
            memory_scope_id=scope_id,
            disabled_layers=set(body.disabled_layers),
        )
        trace = result.trace.model_dump(mode="json")
        await system._post_invoke(
            user_id=user_id,
            query=body.content,
            response=result.response,
            latency_ms=(time.perf_counter() - started) * 1000,
            trace=trace,
        )
        decision_payload = result.decision.model_dump(mode="json")
        if delegation_claimed and body.delegation_id:
            committed = await finish_turn_with_voice_delegation(
                database,
                user_id,
                conversation_id,
                turn_id,
                result.response,
                body.delegation_id,
                user_message,
                trace,
                decision_payload,
            )
            if committed is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The voice turn lease or delegation claim expired; the response was not committed.",
                )
            assistant_message, committed_response = committed
        else:
            assistant_message = await finish_turn(
                database,
                user_id,
                conversation_id,
                turn_id,
                result.response,
                modality=body.channel,
            )
            committed_response = None
        if assistant_message is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The conversation turn lease expired or was replaced; the response was not committed.",
            )
    except HTTPException:
        await fail_turn(database, user_id, conversation_id, turn_id)
        if delegation_claimed and body.delegation_id:
            await finish_voice_delegation(database, user_id, conversation_id, body.delegation_id)
        raise
    except Exception:
        await fail_turn(database, user_id, conversation_id, turn_id)
        if delegation_claimed and body.delegation_id:
            await finish_voice_delegation(database, user_id, conversation_id, body.delegation_id)
        log.exception("JARVIS turn failed", extra={"user_id": user_id, "conversation_id": str(conversation_id)})
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="JARVIS could not complete this turn. Your message is saved; you can retry.",
        ) from None

    if committed_response is not None:
        return committed_response
    return {
        "conversation_id": str(conversation_id),
        "turn_id": str(turn_id),
        "user_message": user_message,
        "assistant_message": assistant_message,
        "cognition": trace,
        "decision": decision_payload,
    }

