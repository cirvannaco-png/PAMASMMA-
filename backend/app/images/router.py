"""Governed Image Studio API. Every paid generation requires a separate approval."""
import base64
import hashlib
import json
import re
import uuid
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.database import AsyncSessionLocal

router = APIRouter(prefix="/images", tags=["Image Studio"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()
MAX_BYTES = 8 * 1024 * 1024
ALLOWED = {"image/png", "image/jpeg", "image/webp"}

class ImageRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=4000)
    brand_kit_id: str | None = None
    source_asset_id: str | None = None

class BrandKit(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    palette: list[str] = Field(default_factory=list, max_length=12)
    typography: dict[str, str] = Field(default_factory=dict)
    guidelines: str = Field(default="", max_length=4000)

def db():
    if AsyncSessionLocal is None:
        raise HTTPException(503, "Image Studio requires PostgreSQL persistence.")
    return AsyncSessionLocal

@router.get("/capabilities")
async def capabilities(user: CurrentUser):
    del user
    model = getattr(settings, "gemini_image_model", None)
    return {"provider":"gemini","configured":bool(settings.gemini_api_key and model),
            "model":model,"generation_requires_approval":True,"max_upload_bytes":MAX_BYTES}

@router.post("/requests", status_code=202)
async def create_request(body: ImageRequest, user: CurrentUser):
    model = getattr(settings, "gemini_image_model", None)
    if not settings.gemini_api_key or not model:
        raise HTTPException(503, "Configure GEMINI_IMAGE_MODEL only after verifying image-model access.")
    request_id = uuid.uuid4()
    async with db()() as session:
        if body.brand_kit_id:
            kit = (await session.execute(text("SELECT id FROM pamasmma_image_brand_kits WHERE id=:id AND user_id=:uid AND approved=true"),
                {"id":body.brand_kit_id,"uid":user["user_id"]})).first()
            if not kit:
                raise HTTPException(404, "Approved brand kit not found.")
        if body.source_asset_id:
            source = (await session.execute(text("SELECT id FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
                {"id":body.source_asset_id,"uid":user["user_id"]})).first()
            if not source:
                raise HTTPException(404, "Source image not found.")
        await session.execute(text("""INSERT INTO pamasmma_image_requests(id,user_id,prompt,model,brand_kit_id,source_asset_id)
            VALUES(:id,:uid,:prompt,:model,:kit,:source)"""),
            {"id":request_id,"uid":user["user_id"],"prompt":body.prompt,"model":model,"kit":body.brand_kit_id,"source":body.source_asset_id})
        await session.commit()
    return {"request_id":str(request_id),"status":"pending_approval","notice":"Approval authorizes one potentially billable generation."}

@router.post("/requests/{request_id}/approve")
async def approve_request(request_id: str, user: CurrentUser):
    async with db()() as session:
        row = (await session.execute(text("""SELECT r.*,k.palette,k.typography,k.guidelines,a.content AS source_content,a.mime_type AS source_mime
          FROM pamasmma_image_requests r LEFT JOIN pamasmma_image_brand_kits k ON k.id=r.brand_kit_id
          LEFT JOIN pamasmma_image_assets a ON a.id=r.source_asset_id AND a.user_id=r.user_id
          WHERE r.id=:id AND r.user_id=:uid FOR UPDATE OF r"""),
          {"id":request_id,"uid":user["user_id"]})).mappings().first()
        if not row:
            raise HTTPException(404, "Request not found.")
        if row["status"] != "pending_approval":
            raise HTTPException(409, "Request is not pending approval.")
        await session.execute(text("UPDATE pamasmma_image_requests SET status='processing',approved_at=now() WHERE id=:id"),{"id":request_id})
        await session.commit()
    prompt = row["prompt"]
    if row["brand_kit_id"]:
        prompt += "\nBrand palette: " + str(row["palette"]) + "\nTypography: " + str(row["typography"]) + "\nGuidelines: " + str(row["guidelines"])
    url = "https://generativelanguage.googleapis.com/v1beta/models/" + row["model"] + ":generateContent"
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(url,headers={"x-goog-api-key":settings.gemini_api_key.get_secret_value()},
              json={"contents":[{"parts":([{"text":prompt}] + ([{"inlineData":{"mimeType":row["source_mime"],"data":base64.b64encode(bytes(row["source_content"])).decode("ascii")}}] if row["source_content"] else []))}],"generationConfig":{"responseModalities":["IMAGE","TEXT"]}})
            response.raise_for_status()
        payload = response.json()
        part = next(p for c in payload.get("candidates",[]) for p in c.get("content",{}).get("parts",[]) if p.get("inlineData",{}).get("data"))
        image = base64.b64decode(part["inlineData"]["data"],validate=True)
        mime = part["inlineData"].get("mimeType","image/png")
        if mime not in ALLOWED or len(image) > MAX_BYTES:
            raise ValueError("Unsupported image output.")
        asset_id = uuid.uuid4()
        digest = hashlib.sha256(image).hexdigest()
        async with db()() as session:
            await session.execute(text("""INSERT INTO pamasmma_image_assets(id,user_id,request_id,filename,mime_type,content,content_sha256,prompt,model,parent_asset_id)
              VALUES(:id,:uid,:rid,:filename,:mime,:content,:sha,:prompt,:model,:parent)"""),
              {"id":asset_id,"uid":user["user_id"],"rid":request_id,"filename":"pamasmma-"+str(asset_id),"mime":mime,"content":image,"sha":digest,"prompt":row["prompt"],"model":row["model"],"parent":row["source_asset_id"]})
            await session.execute(text("UPDATE pamasmma_image_requests SET status='completed',completed_at=now() WHERE id=:id"),{"id":request_id})
            await session.commit()
        return {"asset_id":str(asset_id),"status":"completed","sha256":digest}
    except Exception as exc:
        async with db()() as session:
            await session.execute(text("UPDATE pamasmma_image_requests SET status='failed',error_code='provider_failure' WHERE id=:id"),{"id":request_id})
            await session.commit()
        raise HTTPException(502,"Generation failed; no automatic retry was attempted.") from exc

@router.post("/assets/upload",status_code=201)
async def upload_asset(user: CurrentUser,file: UploadFile=File(...)):
    if file.content_type not in ALLOWED:
        raise HTTPException(415, "PNG, JPEG and WebP only.")
    content=await file.read(MAX_BYTES+1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "Image exceeds 8 MiB.")
    valid={"image/png":content.startswith(b"\x89PNG\r\n\x1a\n"),
      "image/jpeg":content.startswith(b"\xff\xd8\xff"),
      "image/webp":len(content)>=12 and content[:4]==b"RIFF" and content[8:12]==b"WEBP"}
    if not valid[file.content_type]:
        raise HTTPException(415, "File signature does not match MIME type.")
    asset = uuid.uuid4()
    digest = hashlib.sha256(content).hexdigest()
    async with db()() as session:
        await session.execute(text("""INSERT INTO pamasmma_image_assets(id,user_id,filename,mime_type,content,content_sha256)
          VALUES(:id,:uid,:name,:mime,:content,:sha)"""),
          {"id":asset,"uid":user["user_id"],"name":(file.filename or "upload")[:255],"mime":file.content_type,"content":content,"sha":digest})
        await session.commit()
    return {"asset_id":str(asset),"sha256":digest,"status":"stored"}

@router.get("/assets")
async def list_assets(user: CurrentUser):
    async with db()() as session:
        rows=(await session.execute(text("""SELECT id::text AS id,filename,mime_type,content_sha256,prompt,model,created_at
          FROM pamasmma_image_assets WHERE user_id=:uid ORDER BY created_at DESC LIMIT 100"""),{"uid":user["user_id"]})).mappings().all()
    return {"assets":[dict(r) for r in rows],"count":len(rows)}

@router.get("/assets/{asset_id}")
async def get_asset(asset_id: str,user: CurrentUser):
    async with db()() as session:
        row=(await session.execute(text("SELECT content,mime_type FROM pamasmma_image_assets WHERE id=:id AND user_id=:uid"),
          {"id":asset_id,"uid":user["user_id"]})).first()
    if not row:
        raise HTTPException(404, "Asset not found.")
    return Response(content=bytes(row[0]),media_type=row[1],headers={"Cache-Control":"private,no-store","X-Content-Type-Options":"nosniff"})

@router.post("/brand-kits",status_code=201)
async def create_brand_kit(body: BrandKit,user: CurrentUser):
    if any(not re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in body.palette):
        raise HTTPException(422, "Palette must use six-digit hex colours.")
    kit=uuid.uuid4()
    async with db()() as session:
        await session.execute(text("""INSERT INTO pamasmma_image_brand_kits(id,user_id,name,palette,typography,guidelines)
          VALUES(:id,:uid,:name,CAST(:palette AS jsonb),CAST(:type AS jsonb),:guides)"""),
          {"id":kit,"uid":user["user_id"],"name":body.name,"palette":json.dumps(body.palette),"type":json.dumps(body.typography),"guides":body.guidelines})
        await session.commit()
    return {"brand_kit_id":str(kit),"status":"pending_approval"}

@router.post("/brand-kits/{kit_id}/approve")
async def approve_brand_kit(kit_id: str,user: CurrentUser):
    async with db()() as session:
        result=await session.execute(text("UPDATE pamasmma_image_brand_kits SET approved=true WHERE id=:id AND user_id=:uid"),{"id":kit_id,"uid":user["user_id"]})
        if result.rowcount != 1:
            raise HTTPException(404, "Brand kit not found.")
        await session.commit()
    return {"brand_kit_id":kit_id,"status":"approved"}

@router.get("/brand-kits")
async def list_brand_kits(user: CurrentUser):
    async with db()() as session:
        rows=(await session.execute(text("SELECT id::text AS id,name,palette,typography,guidelines,approved FROM pamasmma_image_brand_kits WHERE user_id=:uid ORDER BY name"),{"uid":user["user_id"]})).mappings().all()
    return {"brand_kits":[dict(r) for r in rows],"count":len(rows)}
