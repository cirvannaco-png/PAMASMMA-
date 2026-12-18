"""Image Studio: durable user-owned assets, brand kits and approval records."""
from __future__ import annotations

import hashlib
import json
from io import BytesIO
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from PIL import Image, UnidentifiedImageError
from sqlalchemy import text

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.database import AsyncSessionLocal

router = APIRouter(prefix="/image-studio", tags=["Image Studio"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()
MAX_ASSET_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
MIME_SIGNATURES = (
    ("image/png", b"\x89PNG\r\n\x1a\n"),
    ("image/jpeg", b"\xff\xd8\xff"),
    ("image/gif", b"GIF87a"),
    ("image/gif", b"GIF89a"),
)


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
    _validate_image_payload(data, mime)
    digest = hashlib.sha256(data).hexdigest()
    user_id = current_user["user_id"]
    asset_id = uuid.uuid4()
    filename = (file.filename or "image").replace("\\", "/").split("/")[-1][:255]
    async with _db() as session:
        if parent_asset_id:
            parent = await session.execute(
                text("SELECT id FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
                {"id": str(parent_asset_id), "uid": user_id},
            )
            if not parent.first():
                raise HTTPException(404, "Parent image asset not found.")
        result = await session.execute(
            text("""INSERT INTO pamasmma_image_assets
                (id,user_id,filename,mime_type,size_bytes,content_hash,content,
                 prompt,parent_asset_id,created_at)
                VALUES (:id,:uid,:filename,:mime,:size,:hash,:content,:prompt,:parent,NOW())
                RETURNING id,filename,mime_type,size_bytes,content_hash,prompt,parent_asset_id,created_at"""),
            {"id": str(asset_id), "uid": user_id, "filename": filename, "mime": mime,
             "size": len(data), "hash": digest, "content": data, "prompt": prompt,
             "parent": str(parent_asset_id) if parent_asset_id else None},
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
            text("SELECT mime_type,content FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
            {"id": str(asset_id), "uid": current_user["user_id"]},
        )
        row = result.fetchone()
    if not row:
        raise HTTPException(404, "Image asset not found.")
    return Response(content=bytes(row.content), media_type=row.mime_type,
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.delete("/assets/{asset_id}")
async def delete_asset(asset_id: uuid.UUID, current_user: CurrentUser) -> dict:
    async with _db() as session:
        result = await session.execute(
            text("DELETE FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid RETURNING id"),
            {"id": str(asset_id), "uid": current_user["user_id"]},
        )
        deleted = result.fetchone()
        await session.commit()
    if not deleted:
        raise HTTPException(404, "Image asset not found.")
    return {"status": "deleted", "asset_id": str(asset_id)}


@router.post("/brand-kits", status_code=201)
async def create_brand_kit(payload: BrandKitInput, current_user: CurrentUser) -> dict:
    user_id = current_user["user_id"]
    kit_id = uuid.uuid4()
    async with _db() as session:
        if payload.logo_asset_id:
            logo = await session.execute(
                text("SELECT id FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
                {"id": str(payload.logo_asset_id), "uid": user_id},
            )
            if not logo.first():
                raise HTTPException(404, "Logo asset not found in this account.")
        result = await session.execute(
            text("""INSERT INTO pamasmma_brand_kits
                (id,user_id,name,colors,typography,guidelines,logo_asset_id,version,created_at,updated_at)
                VALUES (:id,:uid,:name,CAST(:colors AS jsonb),CAST(:typography AS jsonb),
                        :guidelines,:logo,1,NOW(),NOW())
                RETURNING id,name,colors,typography,guidelines,logo_asset_id,version,created_at,updated_at"""),
            {"id": str(kit_id), "uid": user_id, "name": payload.name,
             "colors": json.dumps(payload.colors), "typography": json.dumps(payload.typography),
             "guidelines": payload.guidelines, "logo": str(payload.logo_asset_id) if payload.logo_asset_id else None},
        )
        row = dict(result.fetchone()._mapping)
        await session.execute(
            text("""INSERT INTO pamasmma_brand_kit_revisions
                (id,brand_kit_id,user_id,version,snapshot,created_at)
                VALUES (:id,:kit,:uid,1,CAST(:snapshot AS jsonb),NOW())"""),
            {"id": str(uuid.uuid4()), "kit": str(kit_id), "uid": user_id,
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
                {"id": str(payload.logo_asset_id), "uid": user_id},
            )
            if not logo.first():
                raise HTTPException(404, "Logo asset not found in this account.")
        result = await session.execute(
            text("""UPDATE pamasmma_brand_kits SET name=:name,colors=CAST(:colors AS jsonb),
                    typography=CAST(:typography AS jsonb),guidelines=:guidelines,
                    logo_asset_id=:logo,version=version+1,updated_at=NOW()
                    WHERE id=:id AND user_id=:uid
                    RETURNING id,name,colors,typography,guidelines,logo_asset_id,version,created_at,updated_at"""),
            {"id": str(kit_id), "uid": user_id, "name": payload.name,
             "colors": json.dumps(payload.colors), "typography": json.dumps(payload.typography),
             "guidelines": payload.guidelines, "logo": str(payload.logo_asset_id) if payload.logo_asset_id else None},
        )
        row = result.fetchone()
        if not row:
            raise HTTPException(404, "Brand kit not found.")
        kit = dict(row._mapping)
        await session.execute(
            text("""INSERT INTO pamasmma_brand_kit_revisions
                    (id,brand_kit_id,user_id,version,snapshot,created_at)
                    VALUES (:id,:kit,:uid,:version,CAST(:snapshot AS jsonb),NOW())"""),
            {"id": str(uuid.uuid4()), "kit": str(kit_id), "uid": user_id,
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
            {"id": str(kit_id), "uid": current_user["user_id"]},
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
    if payload.expires_at and payload.expires_at.tzinfo is None:
        raise HTTPException(422, "Approval expiry must include a timezone.")
    if payload.expires_at and payload.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(422, "Approval expiry must be in the future.")
    async with _db() as session:
        result = await session.execute(
            text("""INSERT INTO pamasmma_image_approvals
                (id,user_id,action,purpose,estimated_cost,currency,status,expires_at,metadata,created_at)
                VALUES (:id,:uid,:action,:purpose,:cost,:currency,'pending',:expires,CAST(:metadata AS jsonb),NOW())
                RETURNING id,action,purpose,estimated_cost,currency,status,expires_at,metadata,created_at"""),
            {"id": str(approval_id), "uid": current_user["user_id"], "action": payload.action,
             "purpose": payload.purpose, "cost": payload.estimated_cost, "currency": payload.currency,
             "expires": payload.expires_at, "metadata": json.dumps(payload.metadata)},
        )
        await session.commit()
        row = dict(result.fetchone()._mapping)
    row["id"] = str(row["id"])
    return {"approval": row}


@router.get("/approvals")
async def list_approvals(
    current_user: CurrentUser,
    status_filter: str | None = Query(default=None, alias="status", pattern="^(pending|approved|rejected|expired)$"),
) -> dict:
    async with _db() as session:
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


@router.post("/approvals/{approval_id}/decision")
async def decide_approval(
    approval_id: uuid.UUID,
    current_user: CurrentUser,
    decision: str = Query(pattern="^(approved|rejected)$"),
) -> dict:
    async with _db() as session:
        result = await session.execute(
            text("""UPDATE pamasmma_image_approvals
                    SET status=:decision,decided_at=NOW(),decided_by=:uid
                    WHERE id=:id AND user_id=:uid AND status='pending'
                    AND (expires_at IS NULL OR expires_at>NOW())
                    RETURNING id,status,decided_at"""),
            {"id": str(approval_id), "uid": current_user["user_id"], "decision": decision},
        )
        row = result.fetchone()
        await session.commit()
    if not row:
        raise HTTPException(409, "Approval is unavailable, expired, or already decided.")
    return {"approval": {"id": str(row.id), "status": row.status, "decided_at": row.decided_at}}
