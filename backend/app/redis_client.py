"""PostgreSQL-backed session and short-lived state facade.

The public helper API is retained so auth, OAuth, MCP and middleware callers
keep their existing behavior while Redis is no longer a required service.
"""
import json
import time
from typing import Any, cast

from app import postgres_state as state
from app.config import get_settings
from app.runtime import memory_store

settings = get_settings()
# Compatibility sentinel for legacy tests/integrations; no Redis connection is created.
redis_client = None


async def set_session(session_id: str, data: dict, ttl: int | None = None) -> None:
    if ttl is None:
        # A refresh token must never outlive its server-side session.
        ttl = max(
            settings.redis_session_ttl_seconds,
            settings.jwt_refresh_token_expire_days * 24 * 60 * 60,
        )
    if not settings.is_persistent:
        memory_store.sessions[session_id] = dict(data)
        return
    await state.put("session", session_id, json.dumps(data), ttl)


async def get_session(session_id: str) -> dict | None:
    if not settings.is_persistent:
        return memory_store.sessions.get(session_id)
    raw = await state.get("session", session_id)
    return cast(dict | None, json.loads(raw) if raw else None)


async def consume_session(session_id: str) -> dict | None:
    """Atomically consume a live session, preventing concurrent token rotation."""
    if not settings.is_persistent:
        return memory_store.sessions.pop(session_id, None)
    raw = await state.take("session", session_id)
    return cast(dict | None, json.loads(raw) if raw else None)


async def delete_session(session_id: str) -> None:
    if not settings.is_persistent:
        memory_store.sessions.pop(session_id, None)
        return
    await state.delete("session", session_id)


async def refresh_session(session_id: str) -> bool:
    if not settings.is_persistent:
        return session_id in memory_store.sessions
    return await state.refresh_ttl("session", session_id, settings.redis_session_ttl_seconds)


async def store_webauthn_challenge(user_id: str, challenge: str, ttl: int = 120) -> None:
    if not settings.is_persistent:
        memory_store.webauthn_challenges[user_id] = challenge
        return
    await state.put("webauthn_challenge", user_id, challenge, ttl)


async def pop_webauthn_challenge(user_id: str) -> str | None:
    if not settings.is_persistent:
        return memory_store.webauthn_challenges.pop(user_id, None)
    return await state.take("webauthn_challenge", user_id)


async def store_webauthn_credential(user_id: str, credential: dict) -> None:
    if not settings.is_persistent:
        memory_store.webauthn_credentials[user_id] = dict(credential)
        return
    await state.put("webauthn_credential", user_id, json.dumps(credential))


async def get_webauthn_credential(user_id: str) -> dict | None:
    if not settings.is_persistent:
        credential = memory_store.webauthn_credentials.get(user_id)
        return dict(credential) if credential else None
    raw = await state.get("webauthn_credential", user_id)
    return cast(dict | None, json.loads(raw) if raw else None)


async def check_rate_limit(identifier: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
    if not settings.is_persistent:
        now = time.monotonic()
        count, reset_at = memory_store.rate_limits[identifier]
        if now >= reset_at:
            count, reset_at = 0, now + window_seconds
        count += 1
        memory_store.rate_limits[identifier] = (count, reset_at)
    else:
        count = await state.increment_window("rate_limit", identifier, window_seconds)
    return count <= limit, max(0, limit - count)


async def mark_totp_used(user_id: str, code: str) -> bool:
    key = f"{user_id}:{code}"
    if not settings.is_persistent:
        if key in memory_store.totp_used:
            return False
        memory_store.totp_used.add(key)
        return True
    # valid_window=1 accepts a code across three adjacent TOTP steps.
    # Retain the replay claim for that entire acceptance interval.
    status = await state.claim("totp_used", key, "used", settings.totp_interval * 3)
    return status == "claimed"


async def cache_set(key: str, value: Any, ttl: int | None = None) -> None:
    ttl = ttl or settings.redis_cache_ttl_seconds
    if not settings.is_persistent:
        memory_store.sessions[f"cache:{key}"] = {"value": value, "expires_at": time.monotonic() + ttl}
        return
    await state.put("cache", key, json.dumps(value), ttl)


async def cache_get(key: str) -> Any | None:
    if not settings.is_persistent:
        item = memory_store.sessions.get(f"cache:{key}")
        if not item or item["expires_at"] < time.monotonic():
            memory_store.sessions.pop(f"cache:{key}", None)
            return None
        return item["value"]
    raw = await state.get("cache", key)
    return json.loads(raw) if raw else None


async def cache_pop(key: str) -> Any | None:
    if not settings.is_persistent:
        item = memory_store.sessions.pop(f"cache:{key}", None)
        if not item or item["expires_at"] < time.monotonic():
            return None
        return item["value"]
    raw = await state.take("cache", key)
    return json.loads(raw) if raw else None


async def cache_invalidate(key: str) -> None:
    if not settings.is_persistent:
        memory_store.sessions.pop(f"cache:{key}", None)
        return
    await state.delete("cache", key)


async def redis_ping() -> bool:
    if not settings.is_persistent:
        return True
    try:
        return await state.ping()
    except Exception:
        return False


async def close_redis() -> None:
    # Kept as a compatibility hook for existing lifecycle callers.
    return None
