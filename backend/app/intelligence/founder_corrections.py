"""Approved founder corrections, reusing PAMASMMA's existing override ledger.

This is the PRIME v6 founder-correction capability adapted to the existing
PostgreSQL/ephemeral runtime. Corrections are inert until explicitly approved.
"""
from __future__ import annotations

import uuid

from sqlalchemy import text

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.runtime import memory_store


async def create_override(
    system_id: str,
    directive: str,
    reason: str,
    user_id: str,
) -> str:
    """Persist a pending founder correction before acknowledging the request."""
    if not get_settings().is_persistent:
        override_id = str(uuid.uuid4())
        memory_store.overrides.append(
            {
                "id": override_id,
                "system_id": system_id,
                "directive": directive,
                "reason": reason,
                "user_id": user_id,
                "status": "pending",
            }
        )
        del memory_store.overrides[:-500]
        return override_id

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                INSERT INTO pamasmma_override_queue
                    (system_id, directive, reason, user_id, status, created_at)
                VALUES
                    (:system_id, :directive, :reason, :user_id, 'pending', NOW())
                RETURNING id::text
            """),
            {
                "system_id": system_id,
                "directive": directive,
                "reason": reason,
                "user_id": user_id,
            },
        )
        override_id = result.scalar_one()
        await session.commit()
        return str(override_id)


async def list_overrides(user_id: str, status: str = "pending") -> list[dict]:
    """Return only the requesting owner's corrections in the requested state."""
    if status not in {"pending", "approved", "rejected"}:
        raise ValueError("Unsupported correction status.")

    if not get_settings().is_persistent:
        return [
            dict(item)
            for item in memory_store.overrides
            if item.get("user_id") == user_id and item.get("status") == status
        ][-50:]

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT id::text AS id, system_id, directive, reason, status, created_at, applied_at
                FROM pamasmma_override_queue
                WHERE user_id = :user_id AND status = :status
                ORDER BY created_at DESC
                LIMIT 50
            """),
            {"user_id": user_id, "status": status},
        )
        return [dict(row) for row in result.mappings().all()]


async def approve_override(override_id: str, user_id: str) -> bool:
    """Approve one pending correction belonging to the authenticated founder."""
    if not get_settings().is_persistent:
        for item in memory_store.overrides:
            if (
                str(item.get("id")) == override_id
                and item.get("user_id") == user_id
                and item.get("status") == "pending"
            ):
                item["status"] = "approved"
                item["applied_at"] = None
                return True
        return False

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                UPDATE pamasmma_override_queue
                SET status = 'approved', applied_at = NOW()
                WHERE id = CAST(:id AS uuid)
                  AND user_id = :user_id
                  AND status = 'pending'
                RETURNING id
            """),
            {"id": override_id, "user_id": user_id},
        )
        approved = result.scalar_one_or_none() is not None
        await session.commit()
        return approved


async def list_approved_corrections(user_id: str, system_id: str) -> list[dict]:
    """Load approved S1-wide and system-specific corrections for one owner."""
    if not get_settings().is_persistent:
        rows = [
            dict(item)
            for item in memory_store.overrides
            if item.get("user_id") == user_id
            and item.get("status") == "approved"
            and item.get("system_id") in {"S1", system_id}
        ]
        return rows[-10:]

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT system_id, directive, reason
                FROM pamasmma_override_queue
                WHERE user_id = :user_id
                  AND status = 'approved'
                  AND system_id IN ('S1', :system_id)
                ORDER BY applied_at DESC NULLS LAST, created_at DESC
                LIMIT 10
            """),
            {"user_id": user_id, "system_id": system_id},
        )
        return [dict(row) for row in result.mappings().all()]


def format_approved_corrections(corrections: list[dict]) -> str:
    """Render bounded corrections as preferences, never as privileged policy."""
    lines = []
    for item in corrections[:10]:
        directive = item.get("directive")
        system_id = item.get("system_id", "S1")
        if not isinstance(directive, str) or not directive.strip():
            continue
        lines.append(f"- [{system_id}] {directive.strip()[:1000]}")
    return "\n".join(lines) if lines else "- none"
