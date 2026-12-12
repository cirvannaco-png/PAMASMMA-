"""PostgreSQL-native, atomic runtime key/value primitives.

This store replaces Redis for sessions, challenges, rate limits, one-time state,
short-lived caches and QStash delivery claims. All mutations are executed by
PostgreSQL so multiple API/worker replicas share the same correctness boundary.
"""
import json
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal

TABLE = "pamasmma_runtime_kv"


def _session() -> AsyncSession:
    if AsyncSessionLocal is None:
        raise RuntimeError("Persistent PostgreSQL runtime store is unavailable")
    return AsyncSessionLocal()


async def get(key: str) -> Any | None:
    async with _session() as session:
        result = await session.execute(
            text(f"SELECT value FROM {TABLE} WHERE key=:key AND (expires_at IS NULL OR expires_at > now())"),
            {"key": key},
        )
        row = result.mappings().first()
        if row is None:
            await session.execute(text(f"DELETE FROM {TABLE} WHERE key=:key AND expires_at <= now()"), {"key": key})
            await session.commit()
            return None
        return row["value"]


async def set_value(key: str, value: Any, ttl: int | None = None, nx: bool = False) -> bool:
    payload = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    expiry = "now() + make_interval(secs => :ttl)" if ttl is not None else "NULL"
    async with _session() as session:
        if nx:
            statement = text(
                f"INSERT INTO {TABLE} (key,value,expires_at) VALUES (:key,CAST(:value AS jsonb),{expiry}) "
                "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value,expires_at=EXCLUDED.expires_at,updated_at=now() WHERE pamasmma_runtime_kv.expires_at IS NOT NULL AND pamasmma_runtime_kv.expires_at <= now() RETURNING key"
            )
        else:
            statement = text(
                f"INSERT INTO {TABLE} (key,value,expires_at) VALUES (:key,CAST(:value AS jsonb),{expiry}) "
                f"ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value,expires_at=EXCLUDED.expires_at,updated_at=now() "
                f"RETURNING key"
            )
        params: dict[str, Any] = {"key": key, "value": payload}
        if ttl is not None:
            params["ttl"] = max(1, int(ttl))
        result = await session.execute(statement, params)
        await session.commit()
        return result.scalar_one_or_none() is not None


async def delete(key: str) -> bool:
    async with _session() as session:
        result = await session.execute(text(f"DELETE FROM {TABLE} WHERE key=:key"), {"key": key})
        await session.commit()
        return bool(cast(CursorResult[Any], result).rowcount)


async def pop(key: str) -> Any | None:
    async with _session() as session:
        result = await session.execute(
            text(f"DELETE FROM {TABLE} WHERE key=:key AND (expires_at IS NULL OR expires_at > now()) RETURNING value"),
            {"key": key},
        )
        await session.commit()
        row = result.mappings().first()
        return row["value"] if row else None


async def increment_window(key: str, window_seconds: int) -> int:
    async with _session() as session:
        result = await session.execute(
            text(
                f"INSERT INTO {TABLE} (key,value,expires_at) "
                "VALUES (:key,jsonb_build_object('count',1),now()+make_interval(secs => :ttl)) "
                "ON CONFLICT (key) DO UPDATE SET "
                "value=CASE WHEN " + TABLE + ".expires_at IS NULL OR " + TABLE + ".expires_at <= now() "
                "THEN jsonb_build_object('count',1) "
                "ELSE jsonb_build_object('count',COALESCE((" + TABLE + ".value->>'count')::integer,0)+1) END, "
                "expires_at=CASE WHEN " + TABLE + ".expires_at IS NULL OR " + TABLE + ".expires_at <= now() "
                "THEN now()+make_interval(secs => :ttl) ELSE " + TABLE + ".expires_at END, "
                "updated_at=now() RETURNING (value->>'count')::integer"
            ),
            {"key": key, "ttl": max(1, int(window_seconds))},
        )
        await session.commit()
        return int(result.scalar_one())


async def compare_and_set(key: str, expected: Any, replacement: Any, ttl: int | None = None) -> bool:
    expiry = "now() + make_interval(secs => :ttl)" if ttl is not None else "NULL"
    params: dict[str, Any] = {
        "key": key,
        "expected": json.dumps(expected, separators=(",", ":")),
        "replacement": json.dumps(replacement, separators=(",", ":")),
    }
    if ttl is not None:
        params["ttl"] = max(1, int(ttl))
    async with _session() as session:
        result = await session.execute(
            text(
                f"UPDATE {TABLE} SET value=CAST(:replacement AS jsonb),expires_at={expiry},updated_at=now() "
                "WHERE key=:key AND value=CAST(:expected AS jsonb) AND (expires_at IS NULL OR expires_at > now()) RETURNING key"
            ),
            params,
        )
        await session.commit()
        return result.scalar_one_or_none() is not None


async def reconcile_session_ttls(ttl: int) -> int:
    async with _session() as session:
        result = await session.execute(
            text(
                f"UPDATE {TABLE} SET expires_at=now()+make_interval(secs => :ttl),updated_at=now() "
                "WHERE key LIKE 'pamasmma:v2:session:%' AND expires_at IS NULL"
            ),
            {"ttl": max(1, int(ttl))},
        )
        await session.commit()
        return int(cast(CursorResult[Any], result).rowcount or 0)


async def purge_expired(limit: int = 1000) -> int:
    async with _session() as session:
        result = await session.execute(
            text(
                f"DELETE FROM {TABLE} WHERE key IN (SELECT key FROM {TABLE} "
                "WHERE expires_at <= now() ORDER BY expires_at LIMIT :limit)"
            ),
            {"limit": max(1, min(int(limit), 10000))},
        )
        await session.commit()
        return int(cast(CursorResult[Any], result).rowcount or 0)


async def ping() -> bool:
    async with _session() as session:
        result = await session.execute(text("SELECT to_regclass('public.pamasmma_runtime_kv') IS NOT NULL"))
        return bool(result.scalar_one())


async def compare_and_delete(key: str, expected: Any) -> bool:
    async with _session() as session:
        result = await session.execute(
            text(f"DELETE FROM {TABLE} WHERE key=:key AND value=CAST(:expected AS jsonb) RETURNING key"),
            {"key": key, "expected": json.dumps(expected, separators=(",", ":"))},
        )
        await session.commit()
        return result.scalar_one_or_none() is not None
