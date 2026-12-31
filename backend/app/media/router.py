"""API-first hosted video generation. Provider keys never leave the server."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from urllib.parse import quote, urlparse

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.asset_memory.service import register_asset
from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.database import AsyncSessionLocal
from app.storage.r2 import R2ObjectStorage

router = APIRouter(prefix="/media", tags=["Media Generation"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()
log = logging.getLogger(__name__)

FAL_QUEUE = "https://queue.fal.run"
PIXVERSE = "fal-ai/pixverse/v6/text-to-video"
VEO_FAST = "fal-ai/veo3.1/fast"
WAN_EDIT = "fal-ai/wan/v2.7/edit-video"
OUTPUT_HOSTS = {"fal.media", "v3b.fal.media", "storage.googleapis.com"}
MAX_R2_VIDEO_BYTES = 64 * 1024 * 1024
R2_TRANSFER_SEMAPHORE = asyncio.Semaphore(1)


class VideoEditCreate(BaseModel):
    prompt: str = Field(min_length=3, max_length=1800)
    max_cost_usd: Decimal = Field(ge=Decimal("0.01"), le=Decimal("10"), max_digits=8, decimal_places=4)
    confirmed: bool = False
    idempotency_key: str | None = Field(default=None, max_length=160)


class VideoJobCreate(BaseModel):
    model_id: Literal["fal-ai/pixverse/v6/text-to-video", "fal-ai/veo3.1/fast"]
    prompt: str = Field(min_length=10, max_length=1800)
    duration_seconds: int = Field(default=5, ge=1, le=15)
    resolution: Literal["360p", "540p", "720p", "1080p"] = "720p"
    aspect_ratio: Literal[
        "16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "2:3", "3:2"
    ] = "16:9"
    generate_audio: bool = False
    max_cost_usd: Decimal = Field(
        ge=Decimal("0.01"), le=Decimal("100"), max_digits=8, decimal_places=4
    )
    confirmed: bool = False
    idempotency_key: str | None = Field(default=None, max_length=160)


class MediaExecutorEnvelope(BaseModel):
    job_id: uuid.UUID
    kind: Literal["video", "edit"]
    owner_ref: str = Field(min_length=32, max_length=128)
    payload_ref: str = Field(min_length=1, max_length=128)


def _fal_key() -> str:
    value = (os.getenv("FAL_API_KEY") or os.getenv("FAL_KEY") or os.getenv("FAL_AI_KEY") or "").strip()
    if not value:
        raise HTTPException(
            503,
            "fal.ai is not configured. Add FAL_API_KEY to the API service secrets.",
        )
    return value


def _media_owner_ref(user_id: str) -> str:
    """Opaque queue owner reference; never place a user identifier in Cloudflare Queue."""
    return hmac.new(
        str(settings.secret_key or "").encode("utf-8"),
        user_id.encode("utf-8"),
        sha256,
    ).hexdigest()


async def _mark_media_submission_failed(
    job_id: uuid.UUID,
    user_id: str,
    error_code: str,
) -> None:
    async with _db() as db:
        await db.execute(
            text(
                """UPDATE pamasmma_media_generation_jobs
                   SET status='failed',error_code=:error_code,
                       completed_at=NOW(),updated_at=NOW()
                   WHERE id=:id AND user_id=:uid"""
            ),
            {"id": job_id, "uid": user_id, "error_code": error_code},
        )
        await db.commit()


def _db():
    if not settings.is_persistent or AsyncSessionLocal is None:
        raise HTTPException(503, "Video generation requires durable PostgreSQL.")
    return AsyncSessionLocal()


def _require_video_archive_storage() -> None:
    if not R2ObjectStorage(settings).enabled:
        raise HTTPException(
            503,
            "Private R2 storage must be configured before generating or editing videos. "
            "This prevents paid outputs from being lost when provider links expire.",
        )


def _estimate(payload: VideoJobCreate) -> Decimal:
    if payload.model_id == VEO_FAST:
        # Veo 3.1 Fast defaults to eight seconds at 720p/1080p.
        rate = Decimal("0.1500") if payload.generate_audio else Decimal("0.1000")
        return (rate * 8).quantize(Decimal("0.0001"))
    rates = {
        ("360p", False): Decimal("0.025"),
        ("360p", True): Decimal("0.035"),
        ("540p", False): Decimal("0.035"),
        ("540p", True): Decimal("0.045"),
        ("720p", False): Decimal("0.045"),
        ("720p", True): Decimal("0.060"),
        ("1080p", False): Decimal("0.090"),
        ("1080p", True): Decimal("0.115"),
    }
    return (
        rates[(payload.resolution, payload.generate_audio)]
        * payload.duration_seconds
    ).quantize(Decimal("0.0001"))


def _provider_input(payload: VideoJobCreate) -> dict:
    if payload.model_id == PIXVERSE:
        return {
            "prompt": payload.prompt,
            "aspect_ratio": payload.aspect_ratio,
            "resolution": payload.resolution,
            "duration": payload.duration_seconds,
            "generate_audio_switch": payload.generate_audio,
            "enable_safety_checker": True,
        }
    # Veo 3.1 Fast supports 4s, 6s or 8s; use the documented 8s default
    # so the provider request and estimate remain deterministic.
    return {
        "prompt": payload.prompt,
        "aspect_ratio": payload.aspect_ratio,
        "duration": "8s",
        "resolution": payload.resolution,
        "generate_audio": payload.generate_audio,
        "auto_fix": True,
        "safety_tolerance": "4",
    }


def _wan_edit_input(prompt: str, video_url: str, duration_seconds: int) -> dict:
    return {
        "prompt": prompt,
        "video_url": video_url,
        "resolution": "720p",
        "duration": duration_seconds,
        "enable_safety_checker": True,
    }


def _safe_output_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        return None
    if parsed.port not in (None, 443) or parsed.username or parsed.password:
        return None
    if host not in OUTPUT_HOSTS:
        return None
    return value


async def _store_output_in_r2(
    user_id: str,
    job_id: uuid.UUID,
    url: str,
) -> str | None:
    storage = R2ObjectStorage(settings)
    if not storage.enabled:
        raise RuntimeError("Private R2 storage is required to archive generated video output.")

    async with R2_TRANSFER_SEMAPHORE:
        data = bytearray()
        content_type = "video/mp4"
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(90),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                content_type = response.headers.get(
                    "content-type", "video/mp4"
                ).split(";", 1)[0].lower()
                if content_type not in {"video/mp4", "video/webm"}:
                    raise ValueError("provider_output_not_supported_video_type")
                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > MAX_R2_VIDEO_BYTES:
                        raise ValueError("provider_output_exceeds_r2_ingest_limit")
                    data.extend(chunk)

        if not data:
            raise ValueError("provider_output_empty")
        extension = "webm" if content_type == "video/webm" else "mp4"
        stored = await storage.upload(
            user_id=user_id,
            object_id=job_id,
            filename=f"generated.{extension}",
            data=bytes(data),
            content_type=content_type,
        )
        return stored.key


async def _present_job(item: dict) -> dict:
    object_key = item.pop("output_object_key", None)
    if object_key:
        try:
            item["output_url"] = await R2ObjectStorage(settings).presign_download(
                key=object_key,
                expires_seconds=300,
            )
        except Exception:
            log.exception("Could not sign generated R2 asset URL")
            item["output_url"] = None
    return item


def _serialize(row) -> dict:
    item = dict(row)
    for key in ("id", "created_at", "updated_at", "completed_at"):
        value = item.get(key)
        if value is not None and hasattr(value, "isoformat"):
            item[key] = value.isoformat()
    item["id"] = str(item["id"])
    item["estimated_cost_usd"] = str(item["estimated_cost_usd"])
    item["approved_max_cost_usd"] = str(item["approved_max_cost_usd"])
    input_payload = item.pop("input_payload", None) or {}
    duration = input_payload.get("duration", input_payload.get(
        "source_duration_seconds", input_payload.get("duration_seconds", 0)
    ))
    if isinstance(duration, str):
        duration = duration.lower().removesuffix("s")
    try:
        item["duration_seconds"] = int(float(duration))
    except (TypeError, ValueError):
        item["duration_seconds"] = None
    return item


@router.get("/providers")
async def providers(current_user: CurrentUser) -> dict:
    """Return provider readiness and model metadata without exposing secrets."""
    return {
        "providers": [
            {
                "id": "fal",
                "name": "fal.ai",
                "mode": "hosted_api",
                "configured": bool((os.getenv("FAL_API_KEY") or os.getenv("FAL_KEY") or os.getenv("FAL_AI_KEY") or "").strip()),
                "models": [
                    {
                        "id": PIXVERSE,
                        "name": "PixVerse V6",
                        "category": "social_and_cinematic",
                    },
                    {
                        "id": VEO_FAST,
                        "name": "Veo 3.1 Fast",
                        "category": "cinematic",
                    },
                    {
                        "id": WAN_EDIT,
                        "name": "Wan 2.7 Video Edit",
                        "category": "video_to_video_editing",
                        "max_input_seconds": 10,
                        "max_cost_per_output_second_usd": "0.10",
                    },
                ],
            },
            {
                "id": "open-generative-ai",
                "name": "Open Generative AI via MuAPI",
                "mode": "governed_mcp",
                "connection_path": "/integrations",
                "note": (
                    "Use the existing owner-authorized MCP connector; paid "
                    "calls remain individually approval-gated."
                ),
            },
        ]
    }


@router.post("/jobs", status_code=202)
async def create_job(
    payload: VideoJobCreate,
    current_user: CurrentUser,
) -> dict:
    """Submit one explicitly approved video-generation request to fal."""
    _require_video_archive_storage()
    if len(payload.prompt.encode("utf-8")) > 2048:
        raise HTTPException(422, "Prompt exceeds the provider's 2,048-byte limit.")
    if payload.model_id == VEO_FAST and payload.aspect_ratio not in {"16:9", "9:16"}:
        raise HTTPException(422, "Veo 3.1 Fast supports only 16:9 and 9:16 aspect ratios.")
    if not payload.confirmed:
        raise HTTPException(409, "Explicit per-job confirmation is required.")

    estimate = _estimate(payload)
    if payload.max_cost_usd < estimate:
        raise HTTPException(
            409,
            "Approved cost ceiling is below the conservative estimate.",
        )

    api_key = _fal_key()
    user_id = str(current_user["user_id"])
    job_id = uuid.uuid4()
    provider_input = _provider_input(payload)

    async with _db() as db:
        if payload.idempotency_key:
            await db.execute(
                text(
                    "SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"
                ),
                {"lock_key": user_id + ":" + payload.idempotency_key},
            )
            prior = await db.execute(
                text(
                    """SELECT id,status,provider_request_id,model_id,estimated_cost_usd,
                              approved_max_cost_usd,created_at,updated_at,completed_at,
                              output_url,output_object_key,error_code
                       FROM pamasmma_media_generation_jobs
                       WHERE user_id=:uid AND idempotency_key=:idem"""
                ),
                {"uid": user_id, "idem": "edit:" + payload.idempotency_key},
            )
            existing = prior.mappings().first()
            if existing:
                return {
                    "job": await _present_job(_serialize(existing)),
                    "reused": True,
                }

        await db.execute(
            text(
                """INSERT INTO pamasmma_media_generation_jobs
                   (id,user_id,provider,model_id,prompt,status,input_payload,
                    estimated_cost_usd,approved_max_cost_usd,idempotency_key)
                   VALUES (:id,:uid,'fal',:model,:prompt,'submitting',
                           CAST(:body AS jsonb),:estimate,:ceiling,:idem)"""
            ),
            {
                "id": job_id,
                "uid": user_id,
                "model": payload.model_id,
                "prompt": payload.prompt,
                "body": json.dumps(provider_input),
                "estimate": estimate,
                "ceiling": payload.max_cost_usd,
                "idem": "edit:" + payload.idempotency_key if payload.idempotency_key else None,
            },
        )
        await db.commit()

    if settings.media_gateway_url and settings.media_gateway_token and settings.media_executor_token:
        try:
            async with httpx.AsyncClient(
                timeout=12,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                gateway_response = await client.post(
                    settings.media_gateway_url,
                    headers={
                        "Authorization": f"Bearer {settings.media_gateway_token.get_secret_value()}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "job_id": str(job_id),
                        "kind": "video",
                        "owner_ref": _media_owner_ref(user_id),
                        "payload_ref": str(job_id),
                    },
                )
            if gateway_response.status_code == 202:
                async with _db() as db:
                    queued = await db.execute(
                        text(
                            """UPDATE pamasmma_media_generation_jobs
                               SET status='queued',updated_at=NOW()
                               WHERE id=:id AND user_id=:uid
                               RETURNING id,status,provider_request_id,model_id,estimated_cost_usd,
                                         approved_max_cost_usd,created_at,updated_at,completed_at,
                                         output_url,output_object_key,error_code"""
                        ),
                        {"id": job_id, "uid": user_id},
                    )
                    queued_row = queued.mappings().first()
                    await db.commit()
                if not queued_row:
                    raise HTTPException(500, "Queued media job ledger update failed.")
                return {"job": await _present_job(_serialize(queued_row)), "reused": False}
            # Known pre-enqueue configuration/auth failures are safe to fall back to direct Fal.
            if gateway_response.status_code not in {401, 404, 422, 503}:
                await _mark_media_submission_failed(job_id, user_id, "gateway_submission_ambiguous")
                raise HTTPException(502, "Media gateway submission could not be confirmed.")
            log.warning(
                "media gateway unavailable; using direct provider fallback",
                extra={"job_id": str(job_id), "status_code": gateway_response.status_code},
            )
        except HTTPException:
            raise
        except Exception as exc:
            await _mark_media_submission_failed(job_id, user_id, "gateway_submission_ambiguous")
            log.warning(
                "media gateway submission outcome is ambiguous",
                extra={"job_id": str(job_id), "error_type": type(exc).__name__},
            )
            raise HTTPException(502, "Media gateway submission could not be confirmed.") from exc

    try:
        async with httpx.AsyncClient(
            timeout=30,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response = await client.post(
                f"{FAL_QUEUE}/{quote(payload.model_id, safe='/')}",
                headers={
                    "Authorization": f"Key {api_key}",
                    "Content-Type": "application/json",
                },
                json=provider_input,
            )
            response.raise_for_status()
            request_id = response.json().get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("missing_provider_request_id")
    except Exception as exc:
        log.warning(
            "fal submission failed",
            extra={"job_id": str(job_id), "error_type": type(exc).__name__},
        )
        async with _db() as db:
            await db.execute(
                text(
                    """UPDATE pamasmma_media_generation_jobs
                       SET status='failed',error_code='provider_submission_failed',
                           completed_at=NOW(),updated_at=NOW()
                       WHERE id=:id AND user_id=:uid"""
                ),
                {"id": job_id, "uid": user_id},
            )
            await db.commit()
        raise HTTPException(502, "Video provider submission failed.") from exc

    async with _db() as db:
        result = await db.execute(
            text(
                """UPDATE pamasmma_media_generation_jobs
                   SET status='queued',provider_request_id=:rid,updated_at=NOW()
                   WHERE id=:id AND user_id=:uid
                   RETURNING id,status,provider_request_id,model_id,estimated_cost_usd,
                             approved_max_cost_usd,created_at,updated_at,completed_at,
                             output_url,output_object_key,error_code"""
            ),
            {"rid": request_id, "id": job_id, "uid": user_id},
        )
        row = result.mappings().first()
        await db.commit()

    if not row:
        raise HTTPException(500, "Submitted job ledger update failed.")
    return {"job": await _present_job(_serialize(row)), "reused": False}


@router.post("/internal/execute")
async def execute_gateway_media_job(
    payload: MediaExecutorEnvelope,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict:
    """Submit an already-approved, owner-scoped video job from the Cloudflare queue."""
    configured = settings.media_executor_token
    if configured is None or not configured.get_secret_value():
        raise HTTPException(503, "Media executor is not configured.")
    expected = f"Bearer {configured.get_secret_value()}"
    if not authorization or not hmac.compare_digest(authorization, expected):
        raise HTTPException(401, "Invalid media executor credential.")
    if payload.payload_ref != str(payload.job_id):
        raise HTTPException(422, "Invalid media job reference.")

    async with _db() as db:
        result = await db.execute(
            text(
                """SELECT id,user_id,status,provider_request_id,model_id,input_payload,updated_at
                   FROM pamasmma_media_generation_jobs
                   WHERE id=:id
                   FOR UPDATE"""
            ),
            {"id": payload.job_id},
        )
        row = result.mappings().first()
        if not row:
            return {"status": "missing"}
        user_id = str(row["user_id"])
        if not hmac.compare_digest(payload.owner_ref, _media_owner_ref(user_id)):
            raise HTTPException(404, "Media job not found.")
        if row["provider_request_id"]:
            return {"status": "already_submitted"}
        if row["status"] not in {"queued", "submitting"}:
            return {"status": "not_queued"}
        if payload.kind == "edit" and str(row["model_id"]) != WAN_EDIT:
            raise HTTPException(422, "Media job kind does not match its model.")
        if payload.kind == "video" and str(row["model_id"]) == WAN_EDIT:
            raise HTTPException(422, "Media job kind does not match its model.")

        if row["status"] == "submitting":
            updated_at = row["updated_at"]
            if updated_at and updated_at > datetime.now(UTC) - timedelta(minutes=2):
                raise HTTPException(503, "Media job submission is already in progress.")
            await db.execute(
                text(
                    """UPDATE pamasmma_media_generation_jobs
                       SET status='failed',error_code='provider_submission_ambiguous',
                           completed_at=NOW(),updated_at=NOW()
                       WHERE id=:id"""
                ),
                {"id": payload.job_id},
            )
            await db.commit()
            return {"status": "ambiguous"}
        await db.execute(
            text(
                """UPDATE pamasmma_media_generation_jobs
                   SET status='submitting',updated_at=NOW()
                   WHERE id=:id"""
            ),
            {"id": payload.job_id},
        )
        model_id = str(row["model_id"])
        provider_input = row["input_payload"]
        await db.commit()

    if isinstance(provider_input, str):
        provider_input = json.loads(provider_input)
    if payload.kind == "edit":
        try:
            source_job_id = uuid.UUID(str(provider_input["source_job_id"]))
            source_duration = int(provider_input["source_duration_seconds"])
            edit_prompt = str(provider_input["edit_prompt"])
            if not 2 <= source_duration <= 10 or not edit_prompt:
                raise ValueError("invalid_edit_source")
            async with _db() as db:
                source_result = await db.execute(
                    text(
                        """SELECT output_url,output_object_key
                           FROM pamasmma_media_generation_jobs
                           WHERE id=:id AND user_id=:uid AND status='completed'"""
                    ),
                    {"id": source_job_id, "uid": user_id},
                )
                source = source_result.mappings().first()
            if not source:
                raise ValueError("source_video_not_found")
            if source["output_object_key"]:
                source_url = await R2ObjectStorage(settings).presign_download(
                    key=source["output_object_key"], expires_seconds=900
                )
            else:
                source_url = _safe_output_url(source["output_url"])
            if not source_url:
                raise ValueError("source_video_url_unavailable")
            provider_input = _wan_edit_input(edit_prompt, source_url, source_duration)
        except Exception as exc:
            await _mark_media_submission_failed(payload.job_id, user_id, "source_video_unavailable")
            log.warning(
                "queued video edit source could not be resolved",
                extra={"job_id": str(payload.job_id), "error_type": type(exc).__name__},
            )
            return {"status": "rejected"}
    api_key = _fal_key()
    try:
        async with httpx.AsyncClient(
            timeout=30,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response = await client.post(
                f"{FAL_QUEUE}/{quote(model_id, safe='/')}",
                headers={
                    "Authorization": f"Key {api_key}",
                    "Content-Type": "application/json",
                },
                json=provider_input,
            )
            response.raise_for_status()
            request_id = response.json().get("request_id")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429 or exc.response.status_code >= 500:
            async with _db() as db:
                await db.execute(
                    text(
                        """UPDATE pamasmma_media_generation_jobs
                           SET status='queued',updated_at=NOW()
                           WHERE id=:id"""
                    ),
                    {"id": payload.job_id},
                )
                await db.commit()
            raise HTTPException(503, "Video provider is temporarily unavailable.") from exc
        await _mark_media_submission_failed(payload.job_id, user_id, "provider_submission_rejected")
        return {"status": "rejected"}
    except Exception as exc:
        await _mark_media_submission_failed(payload.job_id, user_id, "provider_submission_ambiguous")
        log.warning(
            "media executor provider submission outcome is ambiguous",
            extra={"job_id": str(payload.job_id), "error_type": type(exc).__name__},
        )
        return {"status": "ambiguous"}

    if not isinstance(request_id, str) or not request_id:
        await _mark_media_submission_failed(payload.job_id, user_id, "provider_submission_ambiguous")
        return {"status": "ambiguous"}

    async with _db() as db:
        await db.execute(
            text(
                """UPDATE pamasmma_media_generation_jobs
                   SET status='queued',provider_request_id=:rid,updated_at=NOW()
                   WHERE id=:id AND user_id=:uid"""
            ),
            {"rid": request_id, "id": payload.job_id, "uid": user_id},
        )
        await db.commit()
    return {"status": "submitted", "job_id": str(payload.job_id)}


@router.post("/jobs/{source_job_id}/edit", status_code=202)
async def edit_video_job(
    source_job_id: uuid.UUID,
    payload: VideoEditCreate,
    current_user: CurrentUser,
) -> dict:
    """Apply an instruction-based Wan 2.7 edit to a completed, owned video."""
    _require_video_archive_storage()
    if not payload.confirmed:
        raise HTTPException(409, "Explicit per-edit cost confirmation is required.")
    api_key = _fal_key()
    user_id = str(current_user["user_id"])
    new_job_id = uuid.uuid4()

    async with _db() as db:
        if payload.idempotency_key:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": user_id + ":edit:" + payload.idempotency_key},
            )
            prior = await db.execute(
                text("""SELECT id,status,provider_request_id,model_id,estimated_cost_usd,
                               approved_max_cost_usd,created_at,updated_at,completed_at,
                               output_url,output_object_key,error_code,input_payload
                        FROM pamasmma_media_generation_jobs
                        WHERE user_id=:uid AND idempotency_key=:idem"""),
                {"uid": user_id, "idem": payload.idempotency_key},
            )
            existing = prior.mappings().first()
            if existing:
                return {"job": await _present_job(_serialize(existing)), "reused": True}
        result = await db.execute(
            text("""SELECT id,output_url,output_object_key,input_payload
                    FROM pamasmma_media_generation_jobs
                    WHERE id=:id AND user_id=:uid AND status='completed'"""),
            {"id": source_job_id, "uid": user_id},
        )
        source = result.mappings().first()
        if not source:
            raise HTTPException(404, "Completed source video not found.")
        source_input = source["input_payload"] or {}
        duration_value = source_input.get("duration", source_input.get("duration_seconds", 0))
        if isinstance(duration_value, str):
            duration_value = duration_value.lower().removesuffix("s")
        try:
            duration_seconds = int(float(duration_value))
        except (TypeError, ValueError):
            duration_seconds = 0
        if not 2 <= duration_seconds <= 10:
            raise HTTPException(422, "Wan 2.7 editing supports source clips from 2 to 10 seconds.")
        estimate = (Decimal("0.10") * duration_seconds).quantize(Decimal("0.0001"))
        if payload.max_cost_usd < estimate:
            raise HTTPException(409, f"Approved cost ceiling must be at least USD {estimate:.4f}.")
        source_url = source["output_url"]
        if source["output_object_key"]:
            try:
                source_url = await R2ObjectStorage(settings).presign_download(
                    key=source["output_object_key"], expires_seconds=900
                )
            except Exception as exc:
                raise HTTPException(503, "Private source video storage is unavailable.") from exc
        else:
            source_url = _safe_output_url(source_url)
        if not source_url:
            raise HTTPException(409, "The source video has no safe, accessible media URL.")
        provider_input = _wan_edit_input(payload.prompt, source_url, duration_seconds)
        await db.execute(
            text("""INSERT INTO pamasmma_media_generation_jobs
                    (id,user_id,provider,model_id,prompt,status,input_payload,
                     estimated_cost_usd,approved_max_cost_usd,idempotency_key)
                    VALUES (:id,:uid,'fal',:model,:prompt,'submitting',
                            CAST(:body AS jsonb),:estimate,:ceiling,:idem)"""),
            {
                "id": new_job_id,
                "uid": user_id,
                "model": WAN_EDIT,
                "prompt": payload.prompt,
                "body": json.dumps({
                    "source_job_id": str(source_job_id),
                    "source_duration_seconds": duration_seconds,
                    "edit_prompt": payload.prompt,
                }),
                "estimate": estimate,
                "ceiling": payload.max_cost_usd,
                "idem": payload.idempotency_key,
            },
        )
        await db.commit()

    if settings.media_gateway_url and settings.media_gateway_token and settings.media_executor_token:
        try:
            async with httpx.AsyncClient(
                timeout=12,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                gateway_response = await client.post(
                    settings.media_gateway_url,
                    headers={
                        "Authorization": f"Bearer {settings.media_gateway_token.get_secret_value()}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "job_id": str(new_job_id),
                        "kind": "edit",
                        "owner_ref": _media_owner_ref(user_id),
                        "payload_ref": str(new_job_id),
                    },
                )
            if gateway_response.status_code == 202:
                async with _db() as db:
                    queued = await db.execute(
                        text(
                            """UPDATE pamasmma_media_generation_jobs
                               SET status='queued',updated_at=NOW()
                               WHERE id=:id AND user_id=:uid
                               RETURNING id,status,provider_request_id,model_id,estimated_cost_usd,
                                         approved_max_cost_usd,created_at,updated_at,completed_at,
                                         output_url,output_object_key,error_code"""
                        ),
                        {"id": new_job_id, "uid": user_id},
                    )
                    queued_row = queued.mappings().first()
                    await db.commit()
                if not queued_row:
                    raise HTTPException(500, "Queued video edit ledger update failed.")
                return {"job": await _present_job(_serialize(queued_row)), "reused": False}
            if gateway_response.status_code not in {401, 404, 422, 503}:
                await _mark_media_submission_failed(new_job_id, user_id, "gateway_submission_ambiguous")
                raise HTTPException(502, "Media gateway submission could not be confirmed.")
            log.warning(
                "media gateway unavailable for video edit; using direct provider fallback",
                extra={"job_id": str(new_job_id), "status_code": gateway_response.status_code},
            )
        except HTTPException:
            raise
        except Exception as exc:
            await _mark_media_submission_failed(new_job_id, user_id, "gateway_submission_ambiguous")
            log.warning(
                "media gateway video edit submission outcome is ambiguous",
                extra={"job_id": str(new_job_id), "error_type": type(exc).__name__},
            )
            raise HTTPException(502, "Media gateway submission could not be confirmed.") from exc

    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
            response = await client.post(
                f"{FAL_QUEUE}/{quote(WAN_EDIT, safe='/')}",
                headers={"Authorization": f"Key {api_key}", "Content-Type": "application/json"},
                json=provider_input,
            )
            response.raise_for_status()
            request_id = response.json().get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("missing_provider_request_id")
    except Exception as exc:
        log.warning(
            "fal video edit submission failed",
            extra={"job_id": str(new_job_id), "error_type": type(exc).__name__},
        )
        async with _db() as db:
            await db.execute(
                text("""UPDATE pamasmma_media_generation_jobs
                        SET status='failed',error_code='provider_submission_failed',
                            completed_at=NOW(),updated_at=NOW()
                        WHERE id=:id AND user_id=:uid"""),
                {"id": new_job_id, "uid": user_id},
            )
            await db.commit()
        raise HTTPException(502, "Video editing provider submission failed.") from exc

    async with _db() as db:
        updated = await db.execute(
            text("""UPDATE pamasmma_media_generation_jobs
                    SET status='queued',provider_request_id=:rid,updated_at=NOW()
                    WHERE id=:id AND user_id=:uid
                    RETURNING id,status,provider_request_id,model_id,estimated_cost_usd,
                              approved_max_cost_usd,created_at,updated_at,completed_at,
                              output_url,output_object_key,error_code"""),
            {"rid": request_id, "id": new_job_id, "uid": user_id},
        )
        row = updated.mappings().first()
        await db.commit()
    if not row:
        raise HTTPException(500, "Video edit ledger update failed.")
    return {"job": await _present_job(_serialize(row)), "reused": False}


@router.get("/jobs")
async def list_jobs(
    current_user: CurrentUser,
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    async with _db() as db:
        result = await db.execute(
            text(
                """SELECT id,status,provider_request_id,model_id,estimated_cost_usd,
                          approved_max_cost_usd,created_at,updated_at,completed_at,
                          output_url,output_object_key,error_code,input_payload
                   FROM pamasmma_media_generation_jobs
                   WHERE user_id=:uid ORDER BY created_at DESC LIMIT :limit"""
            ),
            {"uid": str(current_user["user_id"]), "limit": limit},
        )
        rows = result.mappings().all()
    return {
        "jobs": [
            await _present_job(_serialize(row))
            for row in rows
        ]
    }


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: uuid.UUID,
    current_user: CurrentUser,
) -> dict:
    user_id = str(current_user["user_id"])
    async with _db() as db:
        result = await db.execute(
            text(
                """SELECT id,status,provider_request_id,model_id,estimated_cost_usd,
                          approved_max_cost_usd,created_at,updated_at,completed_at,
                          output_url,output_object_key,error_code,input_payload,prompt
                   FROM pamasmma_media_generation_jobs
                   WHERE id=:id AND user_id=:uid"""
            ),
            {"id": job_id, "uid": user_id},
        )
        row = result.mappings().first()

    if not row:
        raise HTTPException(404, "Video job not found.")
    job = _serialize(row)
    if (
        job["status"] not in {"queued", "in_progress"}
        or not job.get("provider_request_id")
    ):
        return {"job": await _present_job(job)}

    api_key = _fal_key()
    model_id = str(job["model_id"])
    request_id = str(job["provider_request_id"])
    base = (
        f"{FAL_QUEUE}/{quote(model_id, safe='/')}"
        f"/requests/{quote(request_id, safe='')}"
    )
    output = None
    object_key = None

    try:
        async with httpx.AsyncClient(
            timeout=20,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            status_response = await client.get(
                base + "/status",
                headers={"Authorization": f"Key {api_key}"},
            )
            status_response.raise_for_status()
            provider_status = str(
                status_response.json().get("status", "")
            ).upper()

            if provider_status == "COMPLETED":
                result_response = await client.get(
                    base,
                    headers={"Authorization": f"Key {api_key}"},
                )
                result_response.raise_for_status()
                result_payload = result_response.json()
                video = (
                    result_payload.get("video")
                    if isinstance(result_payload, dict)
                    else None
                )
                output = _safe_output_url(
                    video.get("url") if isinstance(video, dict) else None
                )
                if not output:
                    raise ValueError("unsafe_or_missing_video_url")
                try:
                    object_key = await _store_output_in_r2(
                        user_id,
                        job_id,
                        output,
                    )
                    if object_key:
                        output = None
                except Exception as storage_exc:
                    log.exception(
                        "R2 media persistence failed; refusing to mark video complete",
                        extra={"job_id": str(job_id)},
                    )
                    raise RuntimeError("Generated video could not be archived to private storage.") from storage_exc
    except Exception as exc:
        log.warning(
            "fal status refresh failed",
            extra={"job_id": str(job_id), "error_type": type(exc).__name__},
        )
        raise HTTPException(
            502,
            "Could not refresh video status; retry shortly.",
        ) from exc

    status_map = {
        "IN_QUEUE": "queued",
        "IN_PROGRESS": "in_progress",
        "COMPLETED": "completed",
        "FAILED": "failed",
    }
    normalized_status = status_map.get(provider_status)
    if not normalized_status:
        raise HTTPException(502, "Provider returned an unknown status.")

    async with _db() as db:
        updated = await db.execute(
            text(
                """UPDATE pamasmma_media_generation_jobs
                   SET status=:status,output_url=:url,output_object_key=:object_key,
                       error_code=CASE WHEN :status='failed'
                                       THEN 'provider_generation_failed' ELSE NULL END,
                       updated_at=NOW(),
                       completed_at=CASE WHEN :status IN ('completed','failed')
                                         THEN NOW() ELSE completed_at END
                   WHERE id=:id AND user_id=:uid
                   RETURNING id,status,provider_request_id,model_id,estimated_cost_usd,
                             approved_max_cost_usd,created_at,updated_at,completed_at,
                             output_url,output_object_key,error_code,input_payload"""
            ),
            {
                "status": normalized_status,
                "url": output,
                "object_key": object_key,
                "id": job_id,
                "uid": user_id,
            },
        )
        updated_row = updated.mappings().first()
        if updated_row and normalized_status == "completed":
            await register_asset(
                db, user_id=user_id, source_type="video", source_id=job_id,
                filename=f"generated-video-{job_id}.mp4", media_type="video/mp4",
                storage_key=object_key,
                storage_state="r2",
                prompt=str(job.get("prompt") or ""),
                metadata={"model_id": model_id, "provider": "fal",
                          "duration_seconds": job.get("duration_seconds")},
            )
        await db.commit()

    if not updated_row:
        return {"job": job}
    return {"job": await _present_job(_serialize(updated_row))}


async def reconcile_pending_media_jobs(limit: int = 10) -> dict:
    """Refresh a bounded batch of submitted provider jobs without a user page poll.

    A short PostgreSQL lease prevents duplicate workers from importing the same
    result concurrently. Stale leases are reclaimed automatically after a crash.
    """
    if not 1 <= limit <= 50:
        raise ValueError("media_reconcile_limit_out_of_range")
    async with _db() as db:
        claimed = await db.execute(
            text(
                """WITH candidates AS (
                       SELECT id FROM pamasmma_media_generation_jobs
                       WHERE status IN ('queued','in_progress')
                         AND provider_request_id IS NOT NULL
                         AND updated_at < NOW() - INTERVAL '60 seconds'
                       ORDER BY updated_at ASC
                       FOR UPDATE SKIP LOCKED
                       LIMIT :limit
                   )
                   UPDATE pamasmma_media_generation_jobs AS jobs
                   SET updated_at=NOW()
                   FROM candidates
                   WHERE jobs.id=candidates.id
                   RETURNING jobs.id,jobs.user_id"""
            ),
            {"limit": limit},
        )
        candidates = [dict(row) for row in claimed.mappings().all()]
        await db.commit()

    checked = completed = failed = 0
    for candidate in candidates:
        checked += 1
        try:
            result = await get_job(
                uuid.UUID(str(candidate["id"])),
                {"user_id": str(candidate["user_id"])},
            )
            state = result.get("job", {}).get("status")
            completed += state == "completed"
            failed += state == "failed"
        except Exception as exc:
            log.warning(
                "scheduled media status reconciliation failed",
                extra={"job_id": str(candidate["id"]), "error_type": type(exc).__name__},
            )
    return {"checked": checked, "completed": completed, "failed": failed}
