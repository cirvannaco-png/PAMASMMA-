"""Image Studio: durable user-owned assets, brand kits and approval records."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from app.auth.dependencies import get_current_user
from app.asset_memory.service import register_asset
from app.config import get_settings
from app.database import AsyncSessionLocal
from app.image_studio.gemini_provider import GeminiImageProvider
from app.storage.r2 import R2ObjectStorage

router = APIRouter(prefix="/image-studio", tags=["Image Studio"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()
logger = logging.getLogger(__name__)
MAX_ASSET_BYTES = 8 * 1024 * 1024
MAX_USER_STORAGE_BYTES = 100 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
MIME_SIGNATURES = (
    ("image/png", b"\x89PNG\r\n\x1a\n"),
    ("image/jpeg", b"\xff\xd8\xff"),
    ("image/gif", b"GIF87a"),
    ("image/gif", b"GIF89a"),
)


async def _ensure_storage_capacity(session, user_id: str, incoming_bytes: int) -> None:
    # Serialize quota reads and writes per account for the lifetime of the
    # surrounding transaction; concurrent uploads cannot both spend the same
    # remaining quota.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:uid, 0))"),
        {"uid": user_id},
    )
    result = await session.execute(
        text("SELECT COALESCE(SUM(size_bytes),0) FROM pamasmma_image_assets WHERE user_id=:uid"),
        {"uid": user_id},
    )
    used = int(result.scalar_one())
    if used + incoming_bytes > MAX_USER_STORAGE_BYTES:
        raise HTTPException(413, "This account has reached its 100 MiB Image Studio storage limit.")



async def _store_asset_data(
    *, user_id: str, asset_id: uuid.UUID, filename: str, mime: str, data: bytes
) -> tuple[bytes | None, str | None]:
    storage = R2ObjectStorage(settings)
    if not storage.enabled:
        # Local/test environments can operate without external object storage.
        return data, None
    try:
        stored = await storage.upload(
            user_id=user_id,
            object_id=asset_id,
            filename=filename,
            data=data,
            content_type=mime,
        )
    except Exception as exc:
        logger.exception("Image Studio R2 upload failed", extra={"asset_id": str(asset_id)})
        raise HTTPException(503, "Image object storage is unavailable.") from exc
    return None, stored.key


async def _load_asset_data(row) -> bytes:
    object_key = getattr(row, "object_key", None)
    if object_key:
        try:
            return await R2ObjectStorage(settings).download(key=object_key)
        except Exception as exc:
            logger.exception("Image Studio R2 download failed")
            raise HTTPException(503, "Image object storage is unavailable.") from exc
    content = getattr(row, "content", None)
    if content is None:
        raise HTTPException(503, "Image asset has no readable storage location.")
    return bytes(content)


async def _delete_asset_object(object_key: str | None) -> None:
    if not object_key:
        return
    try:
        await R2ObjectStorage(settings).delete(key=object_key)
    except Exception:
        # The database row is already removed. Log the orphan for later cleanup
        # rather than returning a failed delete after the user's metadata is gone.
        logger.exception("Image Studio R2 object cleanup failed")


def _db():
    if not settings.is_persistent or AsyncSessionLocal is None:
        raise HTTPException(503, "Image Studio requires durable PostgreSQL storage.")
    return AsyncSessionLocal()


def _image_mime(data: bytes) -> str:
    for mime, signature in MIME_SIGNATURES:
        if data.startswith(signature):
            return mime
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(415, "Only PNG, JPEG, GIF and WebP image files are accepted.")


def _convert_gif_to_png(data: bytes) -> bytes:
    with Image.open(BytesIO(data)) as image:
        converted = BytesIO()
        image.convert("RGB").save(converted, format="PNG")
        return converted.getvalue()


def _validate_image_payload(data: bytes, expected_mime: str) -> None:
    expected_formats = {"image/png": "PNG", "image/jpeg": "JPEG", "image/gif": "GIF", "image/webp": "WEBP"}
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format != expected_formats[expected_mime]:
                raise HTTPException(415, "Image content does not match its file signature.")
            if image.width < 1 or image.height < 1 or image.width * image.height > MAX_IMAGE_PIXELS:
                raise HTTPException(413, "Image dimensions exceed the 40-megapixel safety limit.")
            image.load()
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise HTTPException(415, "The uploaded file is not a valid decodable image.") from exc


class BrandKitInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    colors: list[str] = Field(default_factory=list, max_length=12)
    typography: dict[str, str] = Field(default_factory=dict)
    guidelines: str = Field(default="", max_length=5000)
    logo_asset_id: uuid.UUID | None = None

    @field_validator("colors")
    @classmethod
    def validate_colors(cls, values: list[str]) -> list[str]:
        if any(not re.fullmatch(r"#[0-9A-Fa-f]{6}", value) for value in values):
            raise ValueError("Brand colours must be six-digit hexadecimal values.")
        return values


class GenerateInput(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    approval_id: uuid.UUID
    brand_kit_id: uuid.UUID | None = None
    aspect_ratio: str = Field(default="1:1", pattern="^(1:1|3:2|2:3|4:3|3:4|16:9|9:16)$")


class EditInput(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    approval_id: uuid.UUID
    source_asset_id: uuid.UUID
    aspect_ratio: str = Field(default="1:1", pattern="^(1:1|3:2|2:3|4:3|3:4|16:9|9:16)$")


class ApprovalInput(BaseModel):
    action: str = Field(pattern="^(paid_generation|external_upload|schedule|publish)$")
    purpose: str = Field(min_length=3, max_length=500)
    estimated_cost: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(default="USD", pattern="^[A-Z]{3}$")
    expires_at: datetime | None = None
    metadata: dict = Field(default_factory=dict)


@router.post("/assets", status_code=201)
async def upload_asset(
    current_user: CurrentUser,
    file: UploadFile = File(...),
    prompt: str = Query(default="", max_length=4000),
    parent_asset_id: uuid.UUID | None = Query(default=None),
) -> dict:
    data = await file.read(MAX_ASSET_BYTES + 1)
    if not data:
        raise HTTPException(400, "The uploaded image is empty.")
    if len(data) > MAX_ASSET_BYTES:
        raise HTTPException(413, "Image assets are limited to 8 MiB each.")
    mime = _image_mime(data)
    await asyncio.to_thread(_validate_image_payload, data, mime)
    digest = hashlib.sha256(data).hexdigest()
    user_id = current_user["user_id"]
    asset_id = uuid.uuid4()
    filename = (file.filename or "image").replace("\\", "/").split("/")[-1][:255]
    async with _db() as session:
        await _ensure_storage_capacity(session, user_id, len(data))
        if parent_asset_id:
            parent = await session.execute(
                text("SELECT id FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
                {"id": parent_asset_id, "uid": user_id},
            )
            if not parent.first():
                raise HTTPException(404, "Parent image asset not found.")
        stored_content, object_key = await _store_asset_data(
            user_id=user_id, asset_id=asset_id, filename=filename, mime=mime, data=data
        )
        result = await session.execute(
            text("""INSERT INTO pamasmma_image_assets
                (id,user_id,filename,mime_type,size_bytes,content_hash,content,object_key,
                 prompt,parent_asset_id,created_at)
                VALUES (:id,:uid,:filename,:mime,:size,:hash,:content,:object_key,:prompt,:parent,NOW())
                RETURNING id,filename,mime_type,size_bytes,content_hash,prompt,parent_asset_id,created_at"""),
            {"id": asset_id, "uid": user_id, "filename": filename, "mime": mime,
             "size": len(data), "hash": digest, "content": stored_content,
             "object_key": object_key, "prompt": prompt, "parent": parent_asset_id},
        )
        await register_asset(
            session, user_id=user_id, source_type="image", source_id=asset_id,
            filename=filename, media_type=mime, size_bytes=len(data),
            content_hash=digest, storage_key=object_key,
            storage_state="r2" if object_key else "database",
            prompt=prompt, metadata={"origin": "upload"},
        )
        await session.commit()
        row = dict(result.fetchone()._mapping)
    row["id"] = str(row["id"])
    row["parent_asset_id"] = str(row["parent_asset_id"]) if row["parent_asset_id"] else None
    return {"asset": row}


@router.get("/assets")
async def list_assets(
    current_user: CurrentUser,
    limit: int = Query(default=50, ge=1, le=100),
    search: str = Query(default="", max_length=120),
) -> dict:
    async with _db() as session:
        result = await session.execute(
            text("""SELECT id,filename,mime_type,size_bytes,content_hash,prompt,
                    parent_asset_id,created_at FROM pamasmma_image_assets
                    WHERE user_id=:uid AND (:search='' OR filename ILIKE :pattern OR prompt ILIKE :pattern)
                    ORDER BY created_at DESC LIMIT :limit"""),
            {"uid": current_user["user_id"], "search": search,
             "pattern": f"%{search}%", "limit": limit},
        )
        rows = [dict(row._mapping) for row in result.fetchall()]
    for row in rows:
        row["id"] = str(row["id"])
        row["parent_asset_id"] = str(row["parent_asset_id"]) if row["parent_asset_id"] else None
    return {"assets": rows, "count": len(rows)}


@router.get("/assets/{asset_id}/content")
async def asset_content(asset_id: uuid.UUID, current_user: CurrentUser) -> Response:
    async with _db() as session:
        result = await session.execute(
            text("SELECT mime_type,content,object_key FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
            {"id": asset_id, "uid": current_user["user_id"]},
        )
        row = result.fetchone()
    if not row:
        raise HTTPException(404, "Image asset not found.")
    asset_bytes = await _load_asset_data(row)
    return Response(content=asset_bytes, media_type=row.mime_type,
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.delete("/assets/{asset_id}")
async def delete_asset(asset_id: uuid.UUID, current_user: CurrentUser) -> dict:
    user_id = current_user["user_id"]
    object_key = None
    async with _db() as session:
        asset_result = await session.execute(
            text("SELECT object_key FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
            {"id": asset_id, "uid": user_id},
        )
        asset_row = asset_result.fetchone()
        if not asset_row:
            raise HTTPException(404, "Image asset not found.")
        object_key = asset_row.object_key
        kits_result = await session.execute(
            text("""SELECT id,name,colors,typography,guidelines,version
                    FROM pamasmma_brand_kits
                    WHERE logo_asset_id=:asset_id AND user_id=:uid
                    FOR UPDATE"""),
            {"asset_id": asset_id, "uid": user_id},
        )
        affected_kits = [dict(row._mapping) for row in kits_result.fetchall()]
        await session.execute(
            text("""
                DELETE FROM pamasmma_asset_memory
                WHERE user_id=:uid AND source_type='image' AND source_id=:id
            """),
            {"uid": user_id, "id": asset_id},
        )
        result = await session.execute(
            text("DELETE FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid RETURNING id"),
            {"id": asset_id, "uid": user_id},
        )
        deleted = result.fetchone()
        if not deleted:
            raise HTTPException(404, "Image asset not found.")
        # Keep the live kit and immutable revision history in lockstep when
        # PostgreSQL clears a logo reference through ON DELETE SET NULL.
        for kit in affected_kits:
            updated = await session.execute(
                text("""UPDATE pamasmma_brand_kits
                        SET logo_asset_id=NULL,version=version+1,updated_at=NOW()
                        WHERE id=:id AND user_id=:uid
                        RETURNING version"""),
                {"id": kit["id"], "uid": user_id},
            )
            version_row = updated.fetchone()
            if version_row:
                snapshot = {
                    "name": kit["name"],
                    "colors": kit["colors"],
                    "typography": kit["typography"],
                    "guidelines": kit["guidelines"],
                    "logo_asset_id": None,
                }
                await session.execute(
                    text("""INSERT INTO pamasmma_brand_kit_revisions
                            (id,brand_kit_id,user_id,version,snapshot,created_at)
                            VALUES (:id,:kit,:uid,:version,CAST(:snapshot AS jsonb),NOW())"""),
                    {"id": uuid.uuid4(), "kit": kit["id"], "uid": user_id,
                     "version": version_row.version, "snapshot": json.dumps(snapshot)},
                )
        await session.commit()
    await _delete_asset_object(object_key)
    return {"status": "deleted", "asset_id": str(asset_id)}


@router.post("/brand-kits", status_code=201)
async def create_brand_kit(payload: BrandKitInput, current_user: CurrentUser) -> dict:
    user_id = current_user["user_id"]
    kit_id = uuid.uuid4()
    async with _db() as session:
        if payload.logo_asset_id:
            logo = await session.execute(
                text("SELECT id FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
                {"id": payload.logo_asset_id, "uid": user_id},
            )
            if not logo.first():
                raise HTTPException(404, "Logo asset not found in this account.")
        result = await session.execute(
            text("""INSERT INTO pamasmma_brand_kits
                (id,user_id,name,colors,typography,guidelines,logo_asset_id,version,created_at,updated_at)
                VALUES (:id,:uid,:name,CAST(:colors AS jsonb),CAST(:typography AS jsonb),
                        :guidelines,:logo,1,NOW(),NOW())
                RETURNING id,name,colors,typography,guidelines,logo_asset_id,version,created_at,updated_at"""),
            {"id": kit_id, "uid": user_id, "name": payload.name,
             "colors": json.dumps(payload.colors), "typography": json.dumps(payload.typography),
             "guidelines": payload.guidelines, "logo": payload.logo_asset_id},
        )
        row = dict(result.fetchone()._mapping)
        await session.execute(
            text("""INSERT INTO pamasmma_brand_kit_revisions
                (id,brand_kit_id,user_id,version,snapshot,created_at)
                VALUES (:id,:kit,:uid,1,CAST(:snapshot AS jsonb),NOW())"""),
            {"id": uuid.uuid4(), "kit": kit_id, "uid": user_id,
             "snapshot": json.dumps({"name": row["name"], "colors": row["colors"],
                 "typography": row["typography"], "guidelines": row["guidelines"],
                 "logo_asset_id": str(row["logo_asset_id"]) if row["logo_asset_id"] else None})},
        )
        await session.commit()
    row["id"] = str(row["id"])
    row["logo_asset_id"] = str(row["logo_asset_id"]) if row["logo_asset_id"] else None
    return {"brand_kit": row}


@router.put("/brand-kits/{kit_id}")
async def update_brand_kit(kit_id: uuid.UUID, payload: BrandKitInput, current_user: CurrentUser) -> dict:
    user_id = current_user["user_id"]
    async with _db() as session:
        if payload.logo_asset_id:
            logo = await session.execute(
                text("SELECT id FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
                {"id": payload.logo_asset_id, "uid": user_id},
            )
            if not logo.first():
                raise HTTPException(404, "Logo asset not found in this account.")
        result = await session.execute(
            text("""UPDATE pamasmma_brand_kits SET name=:name,colors=CAST(:colors AS jsonb),
                    typography=CAST(:typography AS jsonb),guidelines=:guidelines,
                    logo_asset_id=:logo,version=version+1,updated_at=NOW()
                    WHERE id=:id AND user_id=:uid
                    RETURNING id,name,colors,typography,guidelines,logo_asset_id,version,created_at,updated_at"""),
            {"id": kit_id, "uid": user_id, "name": payload.name,
             "colors": json.dumps(payload.colors), "typography": json.dumps(payload.typography),
             "guidelines": payload.guidelines, "logo": payload.logo_asset_id},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(404, "Brand kit not found.")
        kit = dict(row._mapping)
        await session.execute(
            text("""INSERT INTO pamasmma_brand_kit_revisions
                    (id,brand_kit_id,user_id,version,snapshot,created_at)
                    VALUES (:id,:kit,:uid,:version,CAST(:snapshot AS jsonb),NOW())"""),
            {"id": uuid.uuid4(), "kit": kit_id, "uid": user_id,
             "version": kit["version"], "snapshot": json.dumps({
                 "name": kit["name"], "colors": kit["colors"], "typography": kit["typography"],
                 "guidelines": kit["guidelines"],
                 "logo_asset_id": str(kit["logo_asset_id"]) if kit["logo_asset_id"] else None})},
        )
        await session.commit()
    kit["id"] = str(kit["id"])
    kit["logo_asset_id"] = str(kit["logo_asset_id"]) if kit["logo_asset_id"] else None
    return {"brand_kit": kit}


@router.get("/brand-kits/{kit_id}/revisions")
async def brand_kit_revisions(kit_id: uuid.UUID, current_user: CurrentUser) -> dict:
    async with _db() as session:
        result = await session.execute(
            text("""SELECT version,snapshot,created_at FROM pamasmma_brand_kit_revisions
                    WHERE brand_kit_id=:id AND user_id=:uid ORDER BY version DESC"""),
            {"id": kit_id, "uid": current_user["user_id"]},
        )
        rows = [dict(row._mapping) for row in result.fetchall()]
    if not rows:
        raise HTTPException(404, "Brand kit not found.")
    return {"revisions": rows, "count": len(rows)}


@router.get("/brand-kits")
async def list_brand_kits(current_user: CurrentUser) -> dict:
    async with _db() as session:
        result = await session.execute(
            text("""SELECT id,name,colors,typography,guidelines,logo_asset_id,version,created_at,updated_at
                    FROM pamasmma_brand_kits WHERE user_id=:uid ORDER BY updated_at DESC"""),
            {"uid": current_user["user_id"]},
        )
        rows = [dict(row._mapping) for row in result.fetchall()]
    for row in rows:
        row["id"] = str(row["id"])
        row["logo_asset_id"] = str(row["logo_asset_id"]) if row["logo_asset_id"] else None
    return {"brand_kits": rows, "count": len(rows)}


@router.post("/approvals", status_code=201)
async def request_approval(payload: ApprovalInput, current_user: CurrentUser) -> dict:
    approval_id = uuid.uuid4()
    if payload.action == "paid_generation" and payload.estimated_cost <= 0:
        raise HTTPException(422, "Paid generation approval must include a positive cost estimate.")
    if payload.expires_at and payload.expires_at.tzinfo is None:
        raise HTTPException(422, "Approval expiry must include a timezone.")
    if payload.expires_at and payload.expires_at <= datetime.now(UTC):
        raise HTTPException(422, "Approval expiry must be in the future.")
    expires_at = payload.expires_at or datetime.now(UTC) + timedelta(minutes=30)
    async with _db() as session:
        result = await session.execute(
            text("""INSERT INTO pamasmma_image_approvals
                (id,user_id,action,purpose,estimated_cost,currency,status,expires_at,metadata,created_at)
                VALUES (:id,:uid,:action,:purpose,:cost,:currency,'pending',:expires,CAST(:metadata AS jsonb),NOW())
                RETURNING id,action,purpose,estimated_cost,currency,status,expires_at,metadata,created_at"""),
            {"id": approval_id, "uid": current_user["user_id"], "action": payload.action,
             "purpose": payload.purpose, "cost": payload.estimated_cost, "currency": payload.currency,
             "expires": expires_at, "metadata": json.dumps(payload.metadata)},
        )
        await session.commit()
        row = dict(result.fetchone()._mapping)
    row["id"] = str(row["id"])
    return {"approval": row}


@router.get("/approvals")
async def list_approvals(
    current_user: CurrentUser,
    status_filter: str | None = Query(default=None, alias="status", pattern="^(pending|approved|rejected|expired|consumed)$"),
) -> dict:
    async with _db() as session:
        await session.execute(
            text("""UPDATE pamasmma_image_approvals SET status='expired'
                    WHERE user_id=:uid AND status IN ('pending','approved')
                    AND expires_at IS NOT NULL AND expires_at<=NOW()"""),
            {"uid": current_user["user_id"]},
        )
        await session.commit()
        result = await session.execute(
            text("""SELECT id,action,purpose,estimated_cost,currency,status,expires_at,metadata,created_at,decided_at
                    FROM pamasmma_image_approvals WHERE user_id=:uid
                    AND (:status IS NULL OR status=:status) ORDER BY created_at DESC LIMIT 100"""),
            {"uid": current_user["user_id"], "status": status_filter},
        )
        rows = [dict(row._mapping) for row in result.fetchall()]
    for row in rows:
        row["id"] = str(row["id"])
    return {"approvals": rows, "count": len(rows)}


async def _consume_generation_approval(session, user_id: str, approval_id: uuid.UUID) -> None:
    result = await session.execute(
        text("""UPDATE pamasmma_image_approvals
                SET status='consumed',consumed_at=NOW()
                WHERE id=:id AND user_id=:uid AND action='paid_generation'
                AND status='approved' AND (expires_at IS NULL OR expires_at>NOW())
                AND estimated_cost>0
                RETURNING id"""),
        {"id": approval_id, "uid": user_id},
    )
    if not result.fetchone():
        raise HTTPException(409, "A valid, unexpired, approved paid-generation approval is required.")


async def _brand_prompt(
    session, user_id: str, brand_kit_id: uuid.UUID | None, prompt: str
) -> tuple[str, list[tuple[bytes, str]]]:
    if not brand_kit_id:
        return prompt, []
    result = await session.execute(
        text("""SELECT name,colors,guidelines,typography,logo_asset_id FROM pamasmma_brand_kits
                WHERE id=:id AND user_id=:uid"""),
        {"id": brand_kit_id, "uid": user_id},
    )
    kit = result.fetchone()
    if not kit:
        raise HTTPException(404, "Brand kit not found.")
    references: list[tuple[bytes, str]] = []
    if kit.logo_asset_id:
        logo = await session.execute(
            text("SELECT content,object_key,mime_type FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
            {"id": kit.logo_asset_id, "uid": user_id},
        )
        logo_row = logo.fetchone()
        if logo_row:
            logo_bytes = await _load_asset_data(logo_row)
            logo_mime = logo_row.mime_type
            if logo_mime == "image/gif":
                logo_bytes = await asyncio.to_thread(_convert_gif_to_png, logo_bytes)
                logo_mime = "image/png"
            references.append((logo_bytes, logo_mime))
    enriched_prompt = (
        f"{prompt}\n\nBrand identity: {kit.name}. "
        f"Approved colours: {json.dumps(kit.colors)}. "
        f"Typography: {json.dumps(kit.typography)}. "
        f"Creative guidelines: {kit.guidelines}. "
        "Use the supplied brand logo reference faithfully where appropriate; do not invent or alter its lettering."
    )
    return enriched_prompt, references


async def _save_generated_asset(
    session,
    *,
    user_id: str,
    generated,
    prompt: str,
    approval_id: uuid.UUID,
    parent_asset_id: uuid.UUID | None,
    aspect_ratio: str,
) -> dict:
    data = generated.data
    if not data or len(data) > MAX_ASSET_BYTES:
        raise HTTPException(413, "Generated image is empty or exceeds the 8 MiB asset limit.")
    mime = _image_mime(data)
    if mime != generated.mime_type:
        raise HTTPException(415, "Gemini image MIME type does not match its content.")
    await asyncio.to_thread(_validate_image_payload, data, mime)
    await _ensure_storage_capacity(session, user_id, len(data))
    asset_id = uuid.uuid4()
    suffix = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]
    filename = f"gemini-{asset_id}.{suffix}"
    stored_content, object_key = await _store_asset_data(
        user_id=user_id, asset_id=asset_id, filename=filename, mime=mime, data=data
    )
    result = await session.execute(
        text("""INSERT INTO pamasmma_image_assets
                (id,user_id,filename,mime_type,size_bytes,content_hash,content,object_key,prompt,
                 parent_asset_id,provider,model,generation_metadata,created_at)
                VALUES (:id,:uid,:filename,:mime,:size,:hash,:content,:object_key,:prompt,:parent,
                        'gemini',:model,CAST(:metadata AS jsonb),NOW())
                RETURNING id,filename,mime_type,size_bytes,content_hash,prompt,parent_asset_id,
                          provider,model,generation_metadata,created_at"""),
        {"id": asset_id, "uid": user_id, "filename": filename,
         "mime": mime, "size": len(data), "hash": hashlib.sha256(data).hexdigest(),
         "content": stored_content, "object_key": object_key, "prompt": prompt,
         "parent": parent_asset_id,
         "model": generated.model,
         "metadata": json.dumps({"approval_id": str(approval_id), "aspect_ratio": aspect_ratio,
                                 "response_text": generated.response_text})},
    )
    row = dict(result.fetchone()._mapping)
    await register_asset(
        session, user_id=user_id, source_type="image", source_id=asset_id,
        filename=filename, media_type=mime, size_bytes=len(data),
        content_hash=hashlib.sha256(data).hexdigest(), storage_key=object_key,
        storage_state="r2" if object_key else "database",
        prompt=prompt, metadata={"origin": "generation", "model": generated.model,
                                 "parent_asset_id": str(parent_asset_id) if parent_asset_id else None,
                                 "aspect_ratio": aspect_ratio},
    )
    row["id"] = str(row["id"])
    row["parent_asset_id"] = str(row["parent_asset_id"]) if row["parent_asset_id"] else None
    return row


@router.post("/generate", status_code=201)
async def generate_image(payload: GenerateInput, current_user: CurrentUser) -> dict:
    try:
        provider = GeminiImageProvider()
    except RuntimeError as exc:
        raise HTTPException(503, "Gemini image generation is not configured.") from exc
    user_id = current_user["user_id"]
    async with _db() as session:
        await _ensure_storage_capacity(session, user_id, MAX_ASSET_BYTES)
        prompt, reference_images = await _brand_prompt(session, user_id, payload.brand_kit_id, payload.prompt)
        await _consume_generation_approval(session, user_id, payload.approval_id)
        await session.commit()
    try:
        generated = await provider.generate(prompt, reference_images=reference_images, aspect_ratio=payload.aspect_ratio)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, str(exc)) from exc
    async with _db() as session:
        asset = await _save_generated_asset(
            session, user_id=user_id, generated=generated, prompt=prompt,
            approval_id=payload.approval_id, parent_asset_id=None,
            aspect_ratio=payload.aspect_ratio,
        )
        await session.commit()
    return {"asset": asset, "provider": "gemini", "model": generated.model}


@router.post("/edit", status_code=201)
async def edit_image(payload: EditInput, current_user: CurrentUser) -> dict:
    try:
        provider = GeminiImageProvider()
    except RuntimeError as exc:
        raise HTTPException(503, "Gemini image editing is not configured.") from exc
    user_id = current_user["user_id"]
    async with _db() as session:
        source = await session.execute(
            text("""SELECT content,object_key,mime_type FROM pamasmma_image_assets
                    WHERE id=:id AND user_id=:uid"""),
            {"id": payload.source_asset_id, "uid": user_id},
        )
        await _ensure_storage_capacity(session, user_id, MAX_ASSET_BYTES)
        source_row = source.fetchone()
        if not source_row:
            raise HTTPException(404, "Source image asset not found.")
        await _consume_generation_approval(session, user_id, payload.approval_id)
        await session.commit()
        source_bytes = await _load_asset_data(source_row)
        source_mime = source_row.mime_type
        if source_mime == "image/gif":
            source_bytes = await asyncio.to_thread(_convert_gif_to_png, source_bytes)
            source_mime = "image/png"
    try:
        generated = await provider.generate(
            payload.prompt, source_image=source_bytes,
            source_mime=source_mime, aspect_ratio=payload.aspect_ratio,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, str(exc)) from exc
    async with _db() as session:
        asset = await _save_generated_asset(
            session, user_id=user_id, generated=generated, prompt=payload.prompt,
            approval_id=payload.approval_id, parent_asset_id=payload.source_asset_id,
            aspect_ratio=payload.aspect_ratio,
        )
        await session.commit()
    return {"asset": asset, "provider": "gemini", "model": generated.model}


@router.post("/approvals/{approval_id}/decision")
async def decide_approval(
    approval_id: uuid.UUID,
    current_user: CurrentUser,
    decision: str = Query(pattern="^(approved|rejected)$"),
) -> dict:
    async with _db() as session:
        await session.execute(
            text("""UPDATE pamasmma_image_approvals
                    SET status='expired'
                    WHERE id=:id AND user_id=:uid AND status='pending'
                    AND expires_at IS NOT NULL AND expires_at<=NOW()"""),
            {"id": approval_id, "uid": current_user["user_id"]},
        )
        result = await session.execute(
            text("""UPDATE pamasmma_image_approvals
                    SET status=:decision,decided_at=NOW(),decided_by=:uid
                    WHERE id=:id AND user_id=:uid AND status='pending'
                    AND (expires_at IS NULL OR expires_at>NOW())
                    RETURNING id,status,decided_at"""),
            {"id": approval_id, "uid": current_user["user_id"], "decision": decision},
        )
        row = result.fetchone()
        await session.commit()
    if not row:
        raise HTTPException(409, "Approval is unavailable, expired, or already decided.")
    return {"approval": {"id": str(row.id), "status": row.status, "decided_at": row.decided_at}}
