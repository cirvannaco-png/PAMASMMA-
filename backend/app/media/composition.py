"""Durable hosted composition jobs backed by provider adapters and private R2."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from decimal import Decimal
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text

from app.asset_memory.service import register_asset
from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.database import AsyncSessionLocal
from app.media import adapters
from app.storage.r2 import R2ObjectStorage

router = APIRouter(prefix="/media", tags=["Media Composition"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()
log = logging.getLogger(__name__)
_transfer_lock = asyncio.Semaphore(1)
_MAX_OUTPUT_BYTES = 64 * 1024 * 1024


class CompositionCreate(BaseModel):
    provider: Literal["json2video", "shotstack", "creatomate"]
    payload: dict
    estimated_cost_usd: Decimal = Field(ge=Decimal("0"), le=Decimal("100"), max_digits=8, decimal_places=4)
    max_cost_usd: Decimal = Field(ge=Decimal("0.01"), le=Decimal("100"), max_digits=8, decimal_places=4)
    confirmed: bool = False
    idempotency_key: str = Field(min_length=12, max_length=160)

    @model_validator(mode="after")
    def validate_provider_payload_and_spend(self):
        if self.max_cost_usd < self.estimated_cost_usd:
            raise ValueError("approved_max_cost_below_estimate")
        if self.provider == "json2video" and not isinstance(self.payload.get("scenes"), list):
            raise ValueError("json2video_requires_scenes_array")
        if self.provider == "shotstack":
            if not isinstance(self.payload.get("timeline"), dict) or not isinstance(self.payload.get("output"), dict):
                raise ValueError("shotstack_requires_timeline_and_output")
            if self.payload["output"].get("format") not in {"mp4", "webm"}:
                raise ValueError("shotstack_output_must_be_mp4_or_webm")
        if self.provider == "creatomate":
            if not (self.payload.get("template_id") or self.payload.get("source")):
                raise ValueError("creatomate_requires_template_id_or_source")
            if self.payload.get("output_format") not in {"mp4", "webm"}:
                raise ValueError("creatomate_output_must_be_mp4_or_webm")
        return self


def _db():
    if not settings.is_persistent or AsyncSessionLocal is None:
        raise HTTPException(503, "Media composition requires durable PostgreSQL.")
    return AsyncSessionLocal()


async def _present(row: dict) -> dict:
    item = dict(row)
    for field in ("id", "created_at", "updated_at", "completed_at"):
        value = item.get(field)
        if value is not None and hasattr(value, "isoformat"):
            item[field] = value.isoformat()
    item["id"] = str(item["id"])
    item["estimated_cost_usd"] = str(item["estimated_cost_usd"])
    item["approved_max_cost_usd"] = str(item["approved_max_cost_usd"])
    item.pop("input_payload", None)
    key = item.pop("output_object_key", None)
    if key:
        try:
            item["output_url"] = await R2ObjectStorage(settings).presign_download(key=key, expires_seconds=300)
        except Exception:
            log.exception("Could not sign composition output URL")
            item["output_url"] = None
    return item


async def _archive_output(user_id: str, job_id: uuid.UUID, provider: str, url: str) -> tuple[str, str]:
    safe_url = adapters._safe_output(provider, url)
    if not safe_url:
        raise ValueError("provider_output_url_not_allowlisted")
    data = bytearray()
    async with _transfer_lock:
        async with httpx.AsyncClient(timeout=httpx.Timeout(90), follow_redirects=False, trust_env=False) as client:
            async with client.stream("GET", safe_url) as response:
                response.raise_for_status()
                media_type = response.headers.get("content-type", "video/mp4").split(";", 1)[0].lower()
                if media_type not in {"video/mp4", "video/webm"}:
                    raise ValueError("provider_output_not_supported_video_type")
                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > _MAX_OUTPUT_BYTES:
                        raise ValueError("provider_output_exceeds_r2_ingest_limit")
                    data.extend(chunk)
    if not data:
        raise ValueError("provider_output_empty")
    extension = "webm" if media_type == "video/webm" else "mp4"
    stored = await R2ObjectStorage(settings).upload(
        user_id=user_id, object_id=job_id, filename=f"composition.{extension}",
        data=bytes(data), content_type=media_type,
    )
    return stored.key, media_type


async def _refresh(row: dict, user_id: str) -> dict:
    if row["status"] not in {"queued", "in_progress"} or not row.get("provider_request_id"):
        return await _present(row)
    provider = str(row["provider"])
    result = await adapters.status(provider, str(row["provider_request_id"]))
    status = result["status"]
    object_key = None
    error_code = result.get("error")
    media_type = None
    if status == "completed":
        output_url = result.get("output_url")
        if not output_url:
            status, error_code = "failed", "provider_output_url_untrusted_or_missing"
        else:
            try:
                object_key, media_type = await _archive_output(user_id, uuid.UUID(str(row["id"])), provider, output_url)
            except Exception as exc:
                log.warning("Composition result import failed", extra={"job_id": str(row["id"]), "error_type": type(exc).__name__})
                status, error_code = "failed", "provider_output_archive_failed"
    async with _db() as db:
        updated = await db.execute(
            text("""UPDATE pamasmma_media_generation_jobs
                    SET status=:status,output_url=NULL,
                        output_object_key=COALESCE(:object_key,output_object_key),
                        error_code=:error,updated_at=NOW(),
                        completed_at=CASE WHEN :status IN ('completed','failed') THEN NOW() ELSE completed_at END
                    WHERE id=:id AND user_id=:uid
                    RETURNING id,status,provider_request_id,provider,model_id,estimated_cost_usd,
                              approved_max_cost_usd,created_at,updated_at,completed_at,
                              output_url,output_object_key,error_code"""),
            {"status": status, "object_key": object_key, "error": error_code,
             "id": uuid.UUID(str(row["id"])), "uid": user_id},
        )
        saved = updated.mappings().first()
        if saved and status == "completed" and object_key:
            await register_asset(
                db, user_id=user_id, source_type="video", source_id=uuid.UUID(str(row["id"])),
                filename=f"composition-{row['id']}.mp4", media_type=media_type or "video/mp4",
                storage_key=object_key, storage_state="r2",
                prompt=str(row.get("prompt") or ""),
                metadata={"provider": provider, "model_id": "composition"},
            )
        await db.commit()
    return await _present(dict(saved)) if saved else await _present(row)


@router.post("/compositions", status_code=202)
async def create_composition(payload: CompositionCreate, current_user: CurrentUser) -> dict:
    user_id = str(current_user["user_id"])
    if not payload.confirmed:
        raise HTTPException(400, "Explicit provider-spend approval is required.")
    if payload.max_cost_usd < payload.estimated_cost_usd:
        raise HTTPException(400, "Approved cost ceiling is below the supplied estimate.")
    if len(json.dumps(payload.payload, separators=(",", ":")).encode("utf-8")) > 1024 * 1024:
        raise HTTPException(413, "Composition payload exceeds the 1 MiB limit.")
    if not R2ObjectStorage(settings).enabled:
        raise HTTPException(503, "Private R2 storage is required before paid composition jobs can run.")
    configured = {item["id"]: item["configured"] for item in adapters.provider_catalog()}
    if not configured.get(payload.provider):
        raise HTTPException(503, f"{payload.provider} is not configured on this API environment.")
    job_id = uuid.uuid4()
    async with _db() as db:
        idempotency_ref = "composition:" + hashlib.sha256(payload.idempotency_key.encode("utf-8")).hexdigest()
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                         {"key": user_id + ":" + idempotency_ref})
        prior = await db.execute(
            text("""SELECT id,status,provider_request_id,provider,model_id,estimated_cost_usd,
                           approved_max_cost_usd,created_at,updated_at,completed_at,
                           output_url,output_object_key,error_code
                    FROM pamasmma_media_generation_jobs
                    WHERE user_id=:uid AND idempotency_key=:idem"""),
            {"uid": user_id, "idem": idempotency_ref},
        )
        existing = prior.mappings().first()
        if existing:
            await db.commit()
            return {"job": await _present(dict(existing)), "reused": True}
        await db.execute(
            text("""INSERT INTO pamasmma_media_generation_jobs
                    (id,user_id,provider,model_id,prompt,status,input_payload,
                     estimated_cost_usd,approved_max_cost_usd,idempotency_key)
                    VALUES (:id,:uid,:provider,'composition',:prompt,'submitting',
                            CAST(:input AS jsonb),:estimate,:ceiling,:idem)"""),
            {"id": job_id, "uid": user_id, "provider": payload.provider,
             "prompt": str(payload.payload.get("prompt") or "Composition render")[:1800],
             "input": json.dumps(payload.payload), "estimate": payload.estimated_cost_usd,
             "ceiling": payload.max_cost_usd, "idem": idempotency_ref},
        )
        await db.commit()
    try:
        provider_id = await adapters.submit(payload.provider, payload.payload)
    except Exception as exc:
        async with _db() as db:
            await db.execute(
                text("""UPDATE pamasmma_media_generation_jobs
                        SET status='failed',error_code=:error,completed_at=NOW(),updated_at=NOW()
                        WHERE id=:id AND user_id=:uid"""),
                {"error": str(exc)[:80], "id": job_id, "uid": user_id},
            )
            await db.commit()
        raise HTTPException(502, "Composition provider rejected the job.") from exc
    async with _db() as db:
        result = await db.execute(
            text("""UPDATE pamasmma_media_generation_jobs
                    SET status='queued',provider_request_id=:rid,updated_at=NOW()
                    WHERE id=:id AND user_id=:uid
                    RETURNING id,status,provider_request_id,provider,model_id,estimated_cost_usd,
                              approved_max_cost_usd,created_at,updated_at,completed_at,
                              output_url,output_object_key,error_code"""),
            {"rid": provider_id, "id": job_id, "uid": user_id},
        )
        saved = result.mappings().first()
        await db.commit()
    if not saved:
        raise HTTPException(500, "Composition job ledger update failed.")
    return {"job": await _present(dict(saved)), "reused": False}


@router.get("/compositions")
async def list_compositions(current_user: CurrentUser) -> dict:
    async with _db() as db:
        result = await db.execute(
            text("""SELECT id,status,provider_request_id,provider,model_id,estimated_cost_usd,
                           approved_max_cost_usd,created_at,updated_at,completed_at,
                           output_url,output_object_key,error_code
                    FROM pamasmma_media_generation_jobs
                    WHERE user_id=:uid AND provider IN ('json2video','shotstack','creatomate')
                    ORDER BY created_at DESC LIMIT 50"""),
            {"uid": str(current_user["user_id"])},
        )
        rows = result.mappings().all()
    return {"jobs": [await _present(dict(row)) for row in rows]}


@router.get("/compositions/{job_id}")
async def get_composition(job_id: uuid.UUID, current_user: CurrentUser) -> dict:
    user_id = str(current_user["user_id"])
    async with _db() as db:
        result = await db.execute(
            text("""SELECT id,status,provider_request_id,provider,model_id,estimated_cost_usd,
                           approved_max_cost_usd,created_at,updated_at,completed_at,
                           output_url,output_object_key,error_code,prompt
                    FROM pamasmma_media_generation_jobs
                    WHERE id=:id AND user_id=:uid
                      AND provider IN ('json2video','shotstack','creatomate')"""),
            {"id": job_id, "uid": user_id},
        )
        row = result.mappings().first()
    if not row:
        raise HTTPException(404, "Composition job not found.")
    return {"job": await _refresh(dict(row), user_id)}


async def reconcile_pending_composition_jobs(limit: int = 10) -> dict:
    if not 1 <= limit <= 50:
        raise ValueError("composition_reconcile_limit_out_of_range")
    async with _db() as db:
        result = await db.execute(
            text("""WITH candidates AS (
                       SELECT id FROM pamasmma_media_generation_jobs
                       WHERE provider IN ('json2video','shotstack','creatomate')
                         AND status IN ('queued','in_progress')
                         AND provider_request_id IS NOT NULL
                         AND updated_at < NOW() - INTERVAL '60 seconds'
                       ORDER BY updated_at ASC
                       FOR UPDATE SKIP LOCKED LIMIT :limit
                    )
                    UPDATE pamasmma_media_generation_jobs AS jobs
                    SET updated_at=NOW()
                    FROM candidates WHERE jobs.id=candidates.id
                    RETURNING jobs.id,jobs.user_id"""),
            {"limit": limit},
        )
        rows = [dict(row) for row in result.mappings().all()]
        await db.commit()
    checked = completed = failed = 0
    for row in rows:
        checked += 1
        try:
            await get_composition(uuid.UUID(str(row["id"])), {"user_id": str(row["user_id"])})
            async with _db() as db:
                state = await db.execute(text("SELECT status FROM pamasmma_media_generation_jobs WHERE id=:id"),
                                         {"id": row["id"]})
                status = state.scalar_one_or_none()
            completed += status == "completed"
            failed += status == "failed"
        except Exception as exc:
            log.warning("Scheduled composition reconciliation failed",
                        extra={"job_id": str(row["id"]), "error_type": type(exc).__name__})
    return {"checked": checked, "completed": completed, "failed": failed}
