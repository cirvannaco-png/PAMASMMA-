"""PostgreSQL-backed ephemeral state primitives.

This replaces the Redis dependency for PAMASMMA's sessions, one-time auth
challenges, rate limits, cache entries and QStash delivery claims. Operations
are single-statement/transactional so multi-instance deployments retain atomic
claim, consume and increment semantics. PostgreSQL is already the durable
system of record for the rest of the application.
"""
from __future__ import annotations

from typing import cast

from sqlalchemy import text

from app.database import engine

TABLE = "pamasmma_runtime_state"


def _engine():
    if engine is None:
        raise RuntimeError("PostgreSQL runtime state requires a database engine")
    return engine


async def put(namespace: str, key: str, value: str, ttl: int | None = None) -> None:
    async with _engine().begin() as conn:
        if ttl is None:
            await conn.execute(text(f"""
                INSERT INTO {TABLE} (namespace, state_key, value, expires_at, updated_at)
                VALUES (:namespace, :key, :value, NULL, now())
                ON CONFLICT (namespace, state_key) DO UPDATE
                SET value=EXCLUDED.value, expires_at=NULL, updated_at=now()
            """), {"namespace": namespace, "key": key, "value": value})
        else:
            await conn.execute(text(f"""
                INSERT INTO {TABLE} (namespace, state_key, value, expires_at, updated_at)
                VALUES (:namespace, :key, :value,
                        now() + (CAST(:ttl AS integer) * interval '1 second'), now())
                ON CONFLICT (namespace, state_key) DO UPDATE
                SET value=EXCLUDED.value, expires_at=EXCLUDED.expires_at,
                    updated_at=now()
            """), {"namespace": namespace, "key": key, "value": value, "ttl": ttl})

async def get(namespace: str, key: str) -> str | None:
    async with _engine().begin() as conn:
        result = await conn.scalar(text(f"""
            SELECT value FROM {TABLE}
            WHERE namespace=:namespace AND state_key=:key
              AND (expires_at IS NULL OR expires_at > now())
        """), {"namespace": namespace, "key": key})
        return cast(str | None, result)


async def refresh_ttl(namespace: str, key: str, ttl: int) -> bool:
    async with _engine().begin() as conn:
        result = await conn.execute(text(f"""
            UPDATE {TABLE} SET expires_at=now() + (:ttl * interval '1 second'), updated_at=now()
            WHERE namespace=:namespace AND state_key=:key
              AND (expires_at IS NULL OR expires_at > now())
        """), {"namespace": namespace, "key": key, "ttl": ttl})
        return bool(result.rowcount)


async def delete(namespace: str, key: str) -> bool:
    async with _engine().begin() as conn:
        result = await conn.execute(text(f"""
            DELETE FROM {TABLE} WHERE namespace=:namespace AND state_key=:key
        """), {"namespace": namespace, "key": key})
        return bool(result.rowcount)


async def take(namespace: str, key: str) -> str | None:
    """Atomically consume a value once, ignoring expired entries."""
    async with _engine().begin() as conn:
        result = await conn.scalar(text(f"""
            DELETE FROM {TABLE}
            WHERE namespace=:namespace AND state_key=:key
              AND (expires_at IS NULL OR expires_at > now())
            RETURNING value
        """), {"namespace": namespace, "key": key})
        return cast(str | None, result)


async def take_if_value(namespace: str, key: str, expected_value: str) -> bool:
    """Atomically consume a live value only when its stored hash matches."""
    async with _engine().begin() as conn:
        result = await conn.execute(text(f"""
            DELETE FROM {TABLE}
            WHERE namespace=:namespace AND state_key=:key AND value=:value
              AND (expires_at IS NULL OR expires_at > now())
        """), {"namespace": namespace, "key": key, "value": expected_value})
        return bool(result.rowcount)


async def increment_window(namespace: str, key: str, window_seconds: int) -> int:
    """Atomic fixed-window counter; first request establishes the window."""
    async with _engine().begin() as conn:
        value = await conn.scalar(text(f"""
            INSERT INTO {TABLE} (namespace, state_key, value, expires_at, updated_at)
            VALUES (:namespace, :key, '1', now() + (:ttl * interval '1 second'), now())
            ON CONFLICT (namespace, state_key) DO UPDATE
            SET value = CASE
                    WHEN {TABLE}.expires_at IS NULL OR {TABLE}.expires_at <= now()
                    THEN '1' ELSE (({TABLE}.value)::bigint + 1)::text END,
                expires_at = CASE
                    WHEN pamasmma_runtime_state.expires_at IS NULL
                      OR pamasmma_runtime_state.expires_at <= now()
                    THEN now() + (:ttl * interval '1 second')
                    ELSE pamasmma_runtime_state.expires_at
                END,
                updated_at = now()
            RETURNING value
        """), {"namespace": namespace, "key": key, "ttl": window_seconds})
        return int(value)


async def claim(namespace: str, key: str, token: str, lease_seconds: int) -> str:
    """Claim an idempotency key, reclaiming only an expired lease."""
    async with _engine().begin() as conn:
        inserted = await conn.scalar(text(f"""
            INSERT INTO {TABLE} (namespace, state_key, value, expires_at, updated_at)
            VALUES (:namespace, :key, :value,
                    now() + (:ttl * interval '1 second'), now())
            ON CONFLICT (namespace, state_key) DO UPDATE
            SET value=EXCLUDED.value, expires_at=EXCLUDED.expires_at, updated_at=now()
            WHERE {TABLE}.expires_at IS NOT NULL AND {TABLE}.expires_at <= now()
            RETURNING value
        """), {"namespace": namespace, "key": key,
               "value": f"running:{token}", "ttl": lease_seconds})
        if inserted is not None:
            return "claimed"
        existing = await conn.scalar(text(f"""
            SELECT value FROM {TABLE}
            WHERE namespace=:namespace AND state_key=:key
              AND (expires_at IS NULL OR expires_at > now())
        """), {"namespace": namespace, "key": key})
        if existing == "completed":
            return "completed"
        return "running"


async def release_claim(namespace: str, key: str, token: str) -> bool:
    async with _engine().begin() as conn:
        result = await conn.execute(text(f"""
            DELETE FROM {TABLE}
            WHERE namespace=:namespace AND state_key=:key AND value=:value
        """), {"namespace": namespace, "key": key, "value": f"running:{token}"})
        return bool(result.rowcount)


async def complete_claim(namespace: str, key: str, token: str, retention_seconds: int) -> bool:
    async with _engine().begin() as conn:
        result = await conn.execute(text(f"""
            UPDATE {TABLE}
            SET value='completed',
                expires_at=now() + (:ttl * interval '1 second'), updated_at=now()
            WHERE namespace=:namespace AND state_key=:key AND value=:value
        """), {"namespace": namespace, "key": key, "value": f"running:{token}",
               "ttl": retention_seconds})
        return bool(result.rowcount)


async def reconcile_session_ttls(default_ttl: int) -> int:
    async with _engine().begin() as conn:
        result = await conn.execute(text(f"""
            UPDATE {TABLE}
            SET expires_at=now() + (:ttl * interval '1 second'), updated_at=now()
            WHERE namespace='session' AND expires_at IS NULL
        """), {"ttl": default_ttl})
        return int(result.rowcount or 0)


async def ping() -> bool:
    async with _engine().connect() as conn:
        await conn.execute(text("SELECT 1"))
    return True
