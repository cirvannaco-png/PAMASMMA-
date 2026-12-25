"""Authenticated HTTP interface for governed web search and page reading."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.web_intelligence.service import WebAccessError, fetch_public_page, search_public_web

router = APIRouter(prefix="/web", tags=["Web Intelligence"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class OpenPageRequest(BaseModel):
    url: str = Field(min_length=9, max_length=2048)


@router.post("/search")
async def search_web(body: SearchRequest, current_user: CurrentUser) -> dict:
    try:
        return await search_public_web(body.query, settings.tavily_api_key.get_secret_value() if settings.tavily_api_key else None)
    except WebAccessError as exc:
        raise HTTPException(503 if "not configured" in str(exc) else 422, str(exc)) from exc


@router.post("/open")
async def open_webpage(body: OpenPageRequest, current_user: CurrentUser) -> dict:
    try:
        return await fetch_public_page(body.url)
    except WebAccessError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        # Do not disclose transport exceptions, headers, or response bodies.
        raise HTTPException(502, "The webpage could not be retrieved safely.") from exc
