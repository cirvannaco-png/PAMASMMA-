"""Shared persistence index for files and generated media."""
from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text

from app.database import AsyncSessionLocal
from app.intelligence.contracts import MemoryItem, MemoryType


async def register_asset(
    session,
    *,
    user_id: str,
    source_type: str,
    source_id: uuid.UUID,
    filename: str,
    media_type: str,
    size_bytes: int | None = None,
    content_hash: str | None = None,
    storage_key: str | None = None,
    content_data: bytes | None = None,
    storage_state: str = "metadata_only",
    prompt: str = "",
    metadata: dict[str, Any] | None = None,
) -> None:
    """Idempotently index an owner-verified source asset in durable memory."""
    if source_type not in {"image", "video", "knowledge"}:
        raise ValueError("Unsupported asset memory source type.")
    if storage_state not in {"r2", "database", "provider_ephemeral", "metadata_only"}:
        raise ValueError("Unsupported asset storage state.")
    await session.execute(
        text("""
            INSERT INTO pamasmma_asset_memory
                (id,user_id,source_type,source_id,filename,media_type,size_bytes,
                 content_hash,storage_key,content,storage_state,prompt,metadata,created_at,updated_at)
            VALUES (:id,:uid,:kind,:source_id,:filename,:media_type,:size,
                    :hash,:storage_key,:content,:storage_state,:prompt,
                    CAST(:metadata AS jsonb),NOW(),NOW())
            ON CONFLICT (user_id,source_type,source_id) DO UPDATE SET
                filename=EXCLUDED.filename,media_type=EXCLUDED.media_type,
                size_bytes=EXCLUDED.size_bytes,content_hash=EXCLUDED.content_hash,
                storage_key=EXCLUDED.storage_key,content=EXCLUDED.content,
                storage_state=EXCLUDED.storage_state,prompt=EXCLUDED.prompt,
                metadata=EXCLUDED.metadata,updated_at=NOW()
        """),
        {
            "id": uuid.uuid4(), "uid": user_id, "kind": source_type,
            "source_id": source_id, "filename": filename[:255],
            "media_type": media_type[:127], "size": size_bytes,
            "hash": content_hash, "storage_key": storage_key,
            "content": content_data, "storage_state": storage_state,
            "prompt": prompt, "metadata": json.dumps(metadata or {}),
        },
    )


async def retrieve_asset_memories(
    query: str,
    user_id: str,
    limit: int = 5,
) -> list[MemoryItem]:
    """Return matching owner-scoped assets, including recent-asset requests."""
    if not query.strip() or AsyncSessionLocal is None:
        return []
    normalized = query.casefold()
    terms = [term for term in query.strip().split() if len(term) > 2][:8]
    recent_asset_intent = any(
        phrase in normalized
        for phrase in (
            "my asset", "my assets", "saved asset", "saved assets",
            "my image", "my images", "my video", "my videos",
            "my file", "my files", "what did i upload", "what have i uploaded",
            "what did i generate", "what have i generated", "recent upload",
            "recent uploads", "recently uploaded", "recently generated",
            "latest image", "latest video", "latest file",
        )
    )
    if not terms and not recent_asset_intent:
        return []

    source_type = None
    if "image" in normalized or "images" in normalized:
        source_type = "image"
    elif "video" in normalized or "videos" in normalized:
        source_type = "video"
    elif "document" in normalized or "documents" in normalized:
        source_type = "knowledge"

    params: dict[str, Any] = {
        "uid": user_id,
        "limit": max(1, min(limit, 20)),
        "kind": source_type,
    }
    clauses = ""
    if terms and not recent_asset_intent:
        clauses = " AND (" + " OR ".join(
            f"(filename ILIKE :term_{index} OR prompt ILIKE :term_{index} OR metadata::text ILIKE :term_{index})"
            for index, _ in enumerate(terms)
        ) + ")"
        params.update({f"term_{index}": f"%{term}%" for index, term in enumerate(terms)})
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(f"""
                SELECT source_type,source_id,filename,media_type,prompt,
                       storage_state,metadata,created_at
                FROM pamasmma_asset_memory
                WHERE user_id=:uid
                  AND (:kind IS NULL OR source_type=:kind){clauses}
                ORDER BY created_at DESC LIMIT :limit
            """),
            params,
        )
        rows = result.mappings().all()
    memories = []
    for row in rows:
        summary = (
            f"Saved {row['source_type']} asset: {row['filename']} "
            f"({row['media_type']}); storage={row['storage_state']}."
        )
        if row["prompt"]:
            summary += f" Prompt/context: {row['prompt'][:1200]}"
        memories.append(
            MemoryItem(
                content=summary,
                memory_type=MemoryType.SEMANTIC,
                similarity=0.65,
                recency=0.6,
                importance=0.65,
                reliability=0.9,
                outcome_relevance=0.5,
                contextual_fit=0.6,
                score=0.65,
                created_at=row["created_at"],
                metadata={
                    "source": "asset_memory",
                    "asset_type": row["source_type"],
                    "asset_id": str(row["source_id"]),
                    "filename": row["filename"],
                    "storage_state": row["storage_state"],
                },
            )
        )
    return memories
