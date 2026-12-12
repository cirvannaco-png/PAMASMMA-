"""Provider-neutral runtime state API.

The historical module name is retained to avoid breaking internal imports, but
persistent state is now stored in PostgreSQL. No Redis service is required.
"""
import json
import logging
import time
from typing import Any

from app.config import get_settings
from app.runtime import memory_store
from app import runtime_store

log = logging.getLogger(__name__)
settings = get_settings()

NS_SESSION = "pamasmma:v2:session:"
NS_WEBAUTHN = "pamasmma:v2:webauthn:"
NS_RATE_LIMIT = "pamasmma:ratelimit:"
NS_CACHE = "pamasmma:cache:"
NS_TOTP = "pamasmma:v2:totp_used:"

# Compatibility sentinel for code that historically checked for a Redis client.
# Durable readiness is determined by PostgreSQL, not by this value.
redis_client = None


async def set_session(session_id: str, data: dict, ttl: int | None = None) -> None:
    ttl = ttl or settings.redis_session_ttl_seconds
    if not settings.is_persistent:
        memory_store.sessions[session_id] = {"value": dict(data), "expires_at": time.monotonic() + ttl}
        return
    await runtime_store.set_value(f"{NS_SESSION}{session_id}", data, ttl=ttl)


async def get_session(session_id: str) -> dict | None:
    if not settings.is_persistent:
        item = memory_store.sessions.get(session_id)
        if not item:
            return None
        if "expires_at" in item and item["expires_at"] <= time.monotonic():
            memory_store.sessions.pop(session_id, None)
            return None
        return item.get("value", item)
    value = await runtime_store.get(f"{NS_SESSION}{session_id}")
    return value if isinstance(value, dict) else None


async def delete_session(session_id: str) -> None:
    if not settings.is_persistent:
        memory_store.sessions.pop(session_id, None)
        return
    await runtime_store.delete(f"{NS_SESSION}{session_id}")


async def refresh_session(session_id: str) -> bool:
    if not settings.is_persistent:
        item = memory_store.sessions.get(session_id)
        if not item:
            return False
        item["expires_at"] = time.monotonic() + settings.redis_session_ttl_seconds
        return True
    value = await runtime_store.get(f"{NS_SESSION}{session_id}")
    if value is None:
        return False
    return await runtime_store.set_value(
        f"{NS_SESSION}{session_id}", value, ttl=settings.redis_session_ttl_seconds
    )


async def store_webauthn_challenge(user_id: str, challenge: str, ttl: int = 120) -> None:
    if not settings.is_persistent:
        memory_store.webauthn_challenges[user_id] = {"value": challenge, "expires_at": time.monotonic() + ttl}
        return
    await runtime_store.set_value(f"{NS_WEBAUTHN}challenge:{user_id}", challenge, ttl=ttl)


async def pop_webauthn_challenge(user_id: str) -> str | None:
    if not settings.is_persistent:
        item = memory_store.webauthn_challenges.pop(user_id, None)
        if isinstance(item, dict) and item.get("expires_at", 0) <= time.monotonic():
            return None
        return item.get("value") if isinstance(item, dict) else item
    value = await runtime_store.pop(f"{NS_WEBAUTHN}challenge:{user_id}")
    return value if isinstance(value, str) else None


async def store_webauthn_credential(user_id: str, credential: dict) -> None:
    if not settings.is_persistent:
        memory_store.webauthn_credentials[user_id] = dict(credential)
        return
    await runtime_store.set_value(f"{NS_WEBAUTHN}credential:{user_id}", credential)


async def get_webauthn_credential(user_id: str) -> dict | None:
    if not settings.is_persistent:
        credential = memory_store.webauthn_credentials.get(user_id)
        return dict(credential) if credential else None
    value = await runtime_store.get(f"{NS_WEBAUTHN}credential:{user_id}")
    return value if isinstance(value, dict) else None


async def check_rate_limit(
    identifier: str,
    limit: int,
    window_seconds: int = 60,
) -> tuple[bool, int]:
    if not settings.is_persistent:
        now = time.monotonic()
        count, reset_at = memory_store.rate_limits[identifier]
        if now >= reset_at:
            count, reset_at = 0, now + window_seconds
        count += 1
        memory_store.rate_limits[identifier] = (count, reset_at)
    else:
        count = await runtime_store.increment_window(f"{NS_RATE_LIMIT}{identifier}", window_seconds)
    return count <= limit, max(0, limit - count)


async def mark_totp_used(user_id: str, code: str) -> bool:
    key = f"{user_id}:{code}"
    if not settings.is_persistent:
        if key in memory_store.totp_used:
            return False
        memory_store.totp_used.add(key)
        return True
    return await runtime_store.set_value(
        f"{NS_TOTP}{key}", "1", ttl=settings.totp_interval * 2, nx=True
    )


async def cache_set(key: str, value: Any, ttl: int | None = None) -> None:
    ttl = ttl or settings.redis_cache_ttl_seconds
    if not settings.is_persistent:
        memory_store.sessions[f"cache:{key}"] = {"value": value, "expires_at": time.monotonic() + ttl}
        return
    await runtime_store.set_value(f"{NS_CACHE}{key}", value, ttl=ttl)


async def cache_get(key: str) -> Any | None:
    if not settings.is_persistent:
        item = memory_store.sessions.get(f"cache:{key}")
        if not item or item["expires_at"] <= time.monotonic():
            memory_store.sessions.pop(f"cache:{key}", None)
            return None
        return item["value"]
    return await runtime_store.get(f"{NS_CACHE}{key}")


async def cache_pop(key: str) -> Any | None:
    if not settings.is_persistent:
        item = memory_store.sessions.pop(f"cache:{key}", None)
        if not item or item["expires_at"] <= time.monotonic():
            return None
        return item["value"]
    return await runtime_store.pop(f"{NS_CACHE}{key}")


async def cache_invalidate(key: str) -> None:
    if not settings.is_persistent:
        memory_store.sessions.pop(f"cache:{key}", None)
        return
    await runtime_store.delete(f"{NS_CACHE}{key}")


async def redis_ping() -> bool:
    """Backward-compatible name; verifies the PostgreSQL runtime store."""
    if not settings.is_persistent:
        return True
    try:
        return await runtime_store.ping()
    except Exception as exc:
        log.error("PostgreSQL runtime store health check failed: %s", exc)
        return False


async def close_redis() -> None:
    """Backward-compatible no-op; PostgreSQL pool is closed by close_db()."""
    return None
