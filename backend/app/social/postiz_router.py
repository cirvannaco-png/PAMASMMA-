"""PAMASMMA Postiz adapter and social content studio endpoints."""

import time
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.persona.router import load_persona_profile
from app.social.content import ContentBrief, build_template_post, generation_mode
from app.social.postiz import (
    PostizAPIError,
    PostizClient,
    PostizConfigurationError,
    PostizNotConfigured,
)

router = APIRouter(prefix="/postiz", tags=["Postiz"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()


class GenerateContentRequest(BaseModel):
    brand: str = Field(..., min_length=1, max_length=120)
    topic: str = Field(..., min_length=3, max_length=1200)
    audience: str = Field(..., min_length=2, max_length=300)
    objective: str = Field(
        default="awareness", pattern="^(awareness|engagement|leads|sales|community)$"
    )
    platform: str = Field(default="linkedin", min_length=2, max_length=40)
    tone: str = Field(default="clear and confident", min_length=2, max_length=100)
    call_to_action: str = Field(default="", max_length=300)
    key_points: str = Field(default="", max_length=2000)

    @field_validator("brand", "topic", "audience", "platform", "tone")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field cannot be blank.")
        return cleaned


class CreateDraftRequest(BaseModel):
    integration_ids: list[str] = Field(..., min_length=1, max_length=10)
    content: str = Field(..., min_length=1, max_length=10000)

    @field_validator("content")
    @classmethod
    def strip_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Post content cannot be blank.")
        return cleaned

    @field_validator("integration_ids")
    @classmethod
    def unique_channels(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned) or len(set(cleaned)) != len(cleaned):
            raise ValueError("Postiz channel IDs must be non-empty and unique.")
        return cleaned


def _require_owner(current_user: dict) -> None:
    if current_user.get("user_id") != settings.founder_user_id:
        raise HTTPException(
            status_code=403,
            detail="Postiz workspace administration is restricted to the workspace owner.",
        )


def _client() -> PostizClient:
    try:
        return PostizClient()
    except PostizNotConfigured:
        raise HTTPException(
            status_code=503,
            detail="Postiz is not configured. Add POSTIZ_API_KEY to the staging service environment.",
        ) from None
    except PostizConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/status")
async def postiz_status(current_user: CurrentUser) -> dict:
    _require_owner(current_user)
    try:
        client = PostizClient()
    except PostizNotConfigured:
        return {"configured": False, "connected": False, "mode": "api_key_required"}
    except PostizConfigurationError:
        return {"configured": True, "connected": False, "mode": "invalid_endpoint_configuration"}
    try:
        account = await client.me()
        return {
            "configured": True,
            "connected": True,
            "organization": (account.get("organization") or {}).get("name"),
        }
    except PostizAPIError as exc:
        return {"configured": True, "connected": False, "error_status": exc.status_code}


@router.get("/integrations")
async def postiz_integrations(current_user: CurrentUser) -> dict:
    _require_owner(current_user)
    try:
        items = await _client().integrations()
    except PostizAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"integrations": items, "count": len(items)}


@router.get("/posts")
async def postiz_posts(current_user: CurrentUser) -> dict:
    _require_owner(current_user)
    end = datetime.now(UTC) + timedelta(days=30)
    start = datetime.now(UTC) - timedelta(days=30)
    try:
        result = await _client().posts(start.isoformat(), end.isoformat())
    except PostizAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"result": result}


@router.post("/drafts")
async def create_postiz_draft(body: CreateDraftRequest, current_user: CurrentUser) -> dict:
    _require_owner(current_user)
    client = _client()
    try:
        integrations = await client.integrations()
        allowed = {item["id"] for item in integrations if not item["disabled"]}
        unknown = sorted(set(body.integration_ids) - allowed)
        if unknown:
            raise HTTPException(
                status_code=422,
                detail="One or more selected Postiz channels are unavailable or disabled.",
            )
        result = await client.create_draft(body.integration_ids, body.content)
    except PostizAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"status": "draft_created", "result": result}


@router.post("/content/generate")
async def generate_content(body: GenerateContentRequest, current_user: CurrentUser) -> dict:
    """Generate channel-ready copy; never schedules or publishes it."""
    profile = await load_persona_profile(current_user["user_id"])
    brand_profile = next(
        (
            item for item in profile.get("brands", [])
            if str(item.get("name", "")).strip().casefold() == body.brand.strip().casefold()
        ),
        None,
    )
    if brand_profile:
        voice_parts = [body.tone, brand_profile.get("voice", "")]
        values = brand_profile.get("values", [])
        if values:
            voice_parts.append("Brand values: " + ", ".join(values[:20]))
        body = body.model_copy(update={"tone": "; ".join(part for part in voice_parts if part)})
    brief = ContentBrief(**body.model_dump())
    mode = generation_mode()
    if mode == "template_fallback":
        return {
            "content": build_template_post(brief),
            "generation_mode": mode,
            "notice": "No generative model is configured. This is an editable template, not AI-generated copy.",
        }

    from app.intelligence.engine import CognitiveEngine
    from app.systems.base import CognitiveSystem

    class SocialContentSystem(CognitiveSystem):
        @property
        def system_id(self) -> str:
            return "S2"

        @property
        def system_name(self) -> str:
            return "Social Content Studio"

        @property
        def directive(self) -> str:
            return (
                "Create original, platform-native social media copy. Respect the brand brief, "
                "audience, objective and tone. Avoid invented claims, fake testimonials, "
                "unsupported statistics and manipulative urgency. Return only the finished post."
            )

    prompt = (
        f"Brand: {body.brand}\nTopic: {body.topic}\nAudience: {body.audience}\n"
        f"Objective: {body.objective}\nPlatform: {body.platform}\nTone: {body.tone}\n"
        f"Call to action: {body.call_to_action or 'Use a natural, low-pressure next step.'}\n"
        f"Required points: {body.key_points or 'None supplied.'}\n\n"
        "Write one polished post optimized for the selected platform. Use a strong opening, "
        "specific value, natural language and relevant hashtags. Do not invent product facts."
    )
    system = SocialContentSystem()
    engine = CognitiveEngine()
    started_at = time.perf_counter()
    result = await engine.run(
        system, [{"role": "user", "content": prompt}], current_user["user_id"]
    )
    await system._post_invoke(
        user_id=current_user["user_id"],
        query=prompt,
        response=result.response,
        latency_ms=(time.perf_counter() - started_at) * 1000,
        trace=result.trace.model_dump(mode="json"),
    )
    return {
        "content": result.response.strip(),
        "generation_mode": mode,
        "provider": result.trace.provider,
        "confidence": result.trace.confidence,
        "decision_id": result.trace.decision_id,
    }
