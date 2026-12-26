"""Authenticated HTTP interface for governed web search and page reading."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.web_intelligence.service import (
    WebAccessError,
    extract_public_pages,
    search_public_web,
)

router = APIRouter(prefix="/web", tags=["Web Intelligence"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()


def _require_founder(current_user: dict) -> None:
    if current_user.get("user_id") != settings.founder_user_id:
        raise HTTPException(
            status_code=403,
            detail="Web Intelligence is currently restricted to the founder account.",
        )


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class OpenPageRequest(BaseModel):
    url: str = Field(min_length=9, max_length=2048)


@router.post("/search")
async def search_web(body: SearchRequest, current_user: CurrentUser) -> dict:
    _require_founder(current_user)
    try:
        api_key = settings.tavily_api_key.get_secret_value() if settings.tavily_api_key else None
        return await search_public_web(body.query, api_key)
    except WebAccessError as exc:
        status_code = 503 if any(term in str(exc) for term in ("not configured", "unavailable")) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@router.post("/open")
async def open_webpage(body: OpenPageRequest, current_user: CurrentUser) -> dict:
    _require_founder(current_user)
    if not settings.tavily_api_key:
        raise HTTPException(
            status_code=503,
            detail="Web reading is not configured. Add TAVILY_API_KEY to the backend environment.",
        )
    try:
        extracted = await extract_public_pages(
            [body.url],
            body.url,
            settings.tavily_api_key.get_secret_value(),
        )
        if not extracted["results"]:
            raise WebAccessError("The page could not be extracted by the configured provider.")
        item = extracted["results"][0]
        return {
            "url": item["url"],
            "title": item["url"],
            "text": item["content"],
            "content_type": "text/markdown",
            "truncated": len(item["content"]) >= 8000,
        }
    except WebAccessError as exc:
        status_code = 503 if "unavailable" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        # Do not disclose transport exceptions, headers, or response bodies.
        raise HTTPException(
            status_code=502,
            detail="The webpage could not be retrieved safely.",
        ) from exc
