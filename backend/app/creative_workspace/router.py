"""Unified creative workspace links for project and social-media assets."""
from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.database import AsyncSessionLocal
from app.storage.r2 import R2ObjectStorage

router = APIRouter(prefix="/creative-workspace", tags=["Creative Workspace"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()


class CreativeAssetLinkInput(BaseModel):
    source_type: Literal["image", "video"]
    source_id: uuid.UUID
    project_id: uuid.UUID | None = None
    social_account_id: uuid.UUID | None = None
    campaign_name: str | None = Field(default=None, max_length=160)
    role: Literal["concept", "draft", "approved", "scheduled", "published", "archive"] = "draft"
    brief: str = Field(default="", max_length=4000)
    metadata: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_context(self):
        if not (self.project_id or self.social_account_id or (self.campaign_name or "").strip()):
            raise ValueError("Attach the asset to a project, social account, or named campaign.")
        if self.campaign_name is not None:
            self.campaign_name = self.campaign_name.strip() or None
        return self


def _db():
    if not settings.is_persistent or AsyncSessionLocal is None:
        raise HTTPException(503, "Creative Workspace requires durable PostgreSQL storage.")
    return AsyncSessionLocal()


@router.get("/links")
async def list_links(
    current_user: CurrentUser,
    project_id: uuid.UUID | None = Query(default=None),
    social_account_id: uuid.UUID | None = Query(default=None),
) -> dict:
    uid = current_user["user_id"]
    async with _db() as session:
        result = await session.execute(
            text("""
                SELECT l.id,l.source_type,l.source_id,l.project_id,l.social_account_id,
                       l.campaign_name,l.role,l.brief,l.metadata,l.created_at,l.updated_at,
                       p.name AS project_name,a.platform AS social_platform,
                       a.display_name AS social_account_name,
                       CASE WHEN l.source_type='image' THEN i.filename
                            ELSE 'Video · ' || LEFT(COALESCE(v.prompt,''),90) END AS asset_name,
                       CASE WHEN l.source_type='image' THEN i.mime_type
                            ELSE 'video' END AS media_type,
                       CASE WHEN l.source_type='image' THEN i.prompt
                            ELSE v.prompt END AS source_prompt,
                       CASE WHEN l.source_type='image' THEN i.id::text
                            ELSE v.id::text END AS source_ref,
                       v.status AS video_status,v.output_url AS video_url,
                       v.output_object_key AS video_object_key
                FROM pamasmma_creative_asset_links l
                LEFT JOIN pamasmma_projects p ON p.id=l.project_id AND p.user_id=l.user_id
                LEFT JOIN pamasmma_social_accounts a ON a.id=l.social_account_id AND a.user_id=l.user_id
                LEFT JOIN pamasmma_image_assets i ON l.source_type='image' AND i.id=l.source_id AND i.user_id=l.user_id
                LEFT JOIN pamasmma_media_generation_jobs v ON l.source_type='video' AND v.id=l.source_id AND v.user_id=l.user_id
                WHERE l.user_id=:uid
                  AND (:project_id IS NULL OR l.project_id=:project_id)
                  AND (:social_account_id IS NULL OR l.social_account_id=:social_account_id)
                ORDER BY l.updated_at DESC LIMIT 200
            """),
            {"uid": uid, "project_id": project_id, "social_account_id": social_account_id},
        )
        rows = [dict(row) for row in result.mappings().all()]
    storage = R2ObjectStorage(settings)
    for row in rows:
        if row["source_type"] == "video":
            object_key = row.pop("video_object_key", None)
            if object_key:
                try:
                    row["video_url"] = await storage.presign_download(key=object_key, expires_seconds=300)
                except Exception:
                    row["video_url"] = None
        else:
            row.pop("video_object_key", None)
        for key in ("id", "source_id", "project_id", "social_account_id"):
            if row.get(key) is not None:
                row[key] = str(row[key])
        for key in ("created_at", "updated_at"):
            if row.get(key) is not None:
                row[key] = row[key].isoformat()
        if row["source_type"] == "image":
            row["content_path"] = f"/api/v1/image-studio/assets/{row['source_id']}/content"
    return {"links": rows, "count": len(rows)}


@router.post("/links", status_code=201)
async def create_link(payload: CreativeAssetLinkInput, current_user: CurrentUser) -> dict:
    uid = current_user["user_id"]
    async with _db() as session:
        if payload.source_type == "image":
            source = await session.execute(
                text("SELECT id FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
                {"id": payload.source_id, "uid": uid},
            )
        else:
            source = await session.execute(
                text("SELECT id FROM pamasmma_media_generation_jobs WHERE id=:id AND user_id=:uid AND status='completed'"),
                {"id": payload.source_id, "uid": uid},
            )
        if not source.first():
            raise HTTPException(404, "The selected image or video is not owned by this account.")
        if payload.project_id:
            project = await session.execute(
                text("SELECT id FROM pamasmma_projects WHERE id=:id AND user_id=:uid"),
                {"id": payload.project_id, "uid": uid},
            )
            if not project.first():
                raise HTTPException(404, "Project not found in this account.")
        if payload.social_account_id:
            account = await session.execute(
                text("SELECT id FROM pamasmma_social_accounts WHERE id=:id AND user_id=:uid AND status='active'"),
                {"id": payload.social_account_id, "uid": uid},
            )
            if not account.first():
                raise HTTPException(404, "Active social account not found in this account.")
        existing = await session.execute(
            text("""
                SELECT id FROM pamasmma_creative_asset_links
                WHERE user_id=:uid AND source_type=:source_type AND source_id=:source_id
                  AND project_id IS NOT DISTINCT FROM :project_id
                  AND social_account_id IS NOT DISTINCT FROM :social_account_id
                  AND campaign_name IS NOT DISTINCT FROM :campaign_name
                  AND role=:role
            """),
            {"uid": uid, "source_type": payload.source_type, "source_id": payload.source_id,
             "project_id": payload.project_id, "social_account_id": payload.social_account_id,
             "campaign_name": payload.campaign_name, "role": payload.role},
        )
        prior = existing.first()
        if prior:
            return {"link_id": str(prior.id), "reused": True}
        link_id = uuid.uuid4()
        await session.execute(
            text("""
                INSERT INTO pamasmma_creative_asset_links
                (id,user_id,source_type,source_id,project_id,social_account_id,
                 campaign_name,role,brief,metadata,created_at,updated_at)
                VALUES (:id,:uid,:source_type,:source_id,:project_id,:social_account_id,
                        :campaign_name,:role,:brief,CAST(:metadata AS jsonb),NOW(),NOW())
            """),
            {"id": link_id, "uid": uid, **payload.model_dump(exclude={"metadata"}),
             "metadata": __import__("json").dumps(payload.metadata)},
        )
        await session.commit()
    return {"link_id": str(link_id), "reused": False}


@router.delete("/links/{link_id}")
async def delete_link(link_id: uuid.UUID, current_user: CurrentUser) -> dict:
    async with _db() as session:
        result = await session.execute(
            text("DELETE FROM pamasmma_creative_asset_links WHERE id=:id AND user_id=:uid RETURNING id"),
            {"id": link_id, "uid": current_user["user_id"]},
        )
        if not result.first():
            raise HTTPException(404, "Creative workspace link not found.")
        await session.commit()
    return {"status": "deleted", "link_id": str(link_id)}
