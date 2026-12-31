"""Owner-scoped searchable index of uploaded and generated assets."""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import text

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.database import AsyncSessionLocal
from app.storage.r2 import R2ObjectStorage

router = APIRouter(prefix="/asset-memory", tags=["Asset Memory"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()


def _db():
    if not settings.is_persistent or AsyncSessionLocal is None:
        from fastapi import HTTPException
        raise HTTPException(503, "Asset Memory requires durable PostgreSQL storage.")
    return AsyncSessionLocal()


@router.get("")
async def list_assets(
    current_user: CurrentUser,
    query: str = Query(default="", max_length=160),
    source_type: str | None = Query(default=None, pattern="^(image|video|knowledge)$"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
) -> dict:
    """Search only the caller's asset metadata; bytes remain in private storage."""
    uid = current_user["user_id"]
    pattern = f"%{query.strip()}%"
    async with _db() as session:
        result = await session.execute(
            text("""
                SELECT id,source_type,source_id,filename,media_type,size_bytes,
                       content_hash,storage_state,prompt,metadata,created_at,updated_at
                FROM pamasmma_asset_memory
                WHERE user_id=:uid
                  AND (:kind IS NULL OR source_type=:kind)
                  AND (:query='' OR filename ILIKE :pattern OR prompt ILIKE :pattern
                       OR metadata::text ILIKE :pattern)
                ORDER BY created_at DESC
                LIMIT :limit OFFSET :offset
            """),
            {"uid": uid, "kind": source_type, "query": query.strip(),
             "pattern": pattern, "limit": limit, "offset": offset},
        )
        rows = [dict(row._mapping) for row in result.fetchall()]
        count_result = await session.execute(
            text("""
                SELECT COUNT(*) FROM pamasmma_asset_memory
                WHERE user_id=:uid
                  AND (:kind IS NULL OR source_type=:kind)
                  AND (:query='' OR filename ILIKE :pattern OR prompt ILIKE :pattern
                       OR metadata::text ILIKE :pattern)
            """),
            {"uid": uid, "kind": source_type, "query": query.strip(),
             "pattern": pattern},
        )
        count = int(count_result.scalar_one())
    for row in rows:
        for key in ("id", "source_id"):
            row[key] = str(row[key])
        for key in ("created_at", "updated_at"):
            if row[key] is not None:
                row[key] = row[key].isoformat()
        # Never expose object keys or provider URLs to browser clients.
        row.pop("storage_key", None)
    return {"assets": rows, "count": count, "limit": limit, "offset": offset}


@router.get("/{source_type}/{source_id}/content")
async def get_asset_content(
    source_type: str,
    source_id: str,
    current_user: CurrentUser,
):
    """Serve a retained asset only after checking the authenticated owner."""
    if source_type not in {"image", "video", "knowledge"}:
        raise HTTPException(404, "Asset not found.")
    try:
        asset_uuid = uuid.UUID(source_id)
    except ValueError as exc:
        raise HTTPException(404, "Asset not found.") from exc
    async with _db() as session:
        result = await session.execute(
            text("""
                SELECT storage_key,content,media_type,storage_state
                FROM pamasmma_asset_memory
                WHERE user_id=:uid AND source_type=:kind AND source_id=:source_id
            """),
            {"uid": current_user["user_id"], "kind": source_type,
             "source_id": asset_uuid},
        )
        row = result.mappings().first()
    if not row:
        raise HTTPException(404, "Asset not found.")
    if source_type == "image":
        # The Image Studio endpoint performs its own owner check and reads
        # the canonical image row, avoiding a second copy of image bytes.
        return RedirectResponse(
            url=f"/api/v1/image-studio/assets/{asset_uuid}/content",
            status_code=307,
        )
    if row["storage_key"]:
        try:
            data = await R2ObjectStorage(settings).download(key=row["storage_key"])
        except Exception as exc:
            raise HTTPException(503, "Private asset storage is unavailable.") from exc
        return Response(
            content=data, media_type=row["media_type"],
            headers={"Cache-Control": "private, no-store",
                     "X-Content-Type-Options": "nosniff"},
        )
    if row["content"] is not None:
        return Response(
            content=bytes(row["content"]), media_type=row["media_type"],
            headers={"Cache-Control": "private, no-store",
                     "X-Content-Type-Options": "nosniff"},
        )
    raise HTTPException(
        409,
        "This asset has no durable file copy. It must be archived before download.",
    )
