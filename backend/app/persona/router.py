"""Owner-scoped PAMASMMA Persona profiles and communication preferences."""
from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.database import AsyncSessionLocal

router = APIRouter(prefix="/persona", tags=["Persona"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
_memory_profiles: dict[str, dict] = {}


class BrandProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    industry: str = Field(default="", max_length=120)
    audience: str = Field(default="", max_length=500)
    voice: str = Field(default="", max_length=1000)
    values: list[str] = Field(default_factory=list, max_length=20)
    platforms: list[str] = Field(default_factory=list, max_length=12)


class PersonaProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preferred_name: str = Field(default="", max_length=100)
    identity_archetype: Literal["self_described", "builder", "creator", "strategist", "connector", "explorer", "operator", "learner"] = "self_described"
    introduction: str = Field(default="", max_length=2000)
    interests: list[str] = Field(default_factory=list, max_length=30)
    values: list[str] = Field(default_factory=list, max_length=30)
    goals: list[str] = Field(default_factory=list, max_length=30)
    working_style: Literal["structured", "collaborative", "independent", "exploratory"] = "collaborative"
    communication_style: Literal["direct", "warm", "analytical", "expressive", "balanced"] = "balanced"
    response_detail: Literal["concise", "balanced", "deep"] = "balanced"
    humour: Literal["none", "subtle", "playful"] = "subtle"
    boundaries: list[str] = Field(default_factory=list, max_length=30)
    brands: list[BrandProfile] = Field(default_factory=list, max_length=10)


def _default_profile() -> dict:
    return PersonaProfile().model_dump()


async def load_persona_profile(user_id: str) -> dict:
    """Load one owner's persona without exposing it to another account."""
    if not get_settings().is_persistent or AsyncSessionLocal is None:
        return _memory_profiles.get(user_id, _default_profile())
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT profile FROM pamasmma_persona_profiles WHERE user_id = :user_id"),
            {"user_id": user_id},
        )
        row = result.mappings().first()
    return dict(row["profile"]) if row else _default_profile()


@router.get("")
async def get_persona(current_user: CurrentUser) -> dict:
    return {"profile": await load_persona_profile(current_user["user_id"])}


@router.put("")
async def save_persona(body: PersonaProfile, current_user: CurrentUser) -> dict:
    user_id = current_user["user_id"]
    profile = body.model_dump(mode="json")
    if not get_settings().is_persistent or AsyncSessionLocal is None:
        _memory_profiles[user_id] = profile
        return {"status": "saved", "profile": profile, "persistence": "memory"}
    async with AsyncSessionLocal() as session:
        await session.execute(
            text("""
                INSERT INTO pamasmma_persona_profiles (user_id, profile)
                VALUES (:user_id, CAST(:profile AS jsonb))
                ON CONFLICT (user_id) DO UPDATE
                SET profile = EXCLUDED.profile, updated_at = now()
            """),
            {"user_id": user_id, "profile": json.dumps(profile)},
        )
        await session.commit()
    return {"status": "saved", "profile": profile, "persistence": "postgres"}


@router.delete("")
async def delete_persona(current_user: CurrentUser) -> dict:
    user_id = current_user["user_id"]
    _memory_profiles.pop(user_id, None)
    if get_settings().is_persistent and AsyncSessionLocal is not None:
        async with AsyncSessionLocal() as session:
            await session.execute(
                text("DELETE FROM pamasmma_persona_profiles WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            await session.commit()
    return {"status": "deleted"}
