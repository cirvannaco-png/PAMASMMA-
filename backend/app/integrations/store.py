"""Persistence for external integrations using PAMASMMA's encrypted secret boundary."""
import asyncio
import hashlib
import ipaddress
import json
import socket
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import urlparse

from sqlalchemy import text
from sqlalchemy.engine import CursorResult

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.integrations.google import refresh_access_token
from app.integrations.mcp_provider_adapters import (
    is_google_workspace_mcp_endpoint,
    normalize_custom_mcp_headers,
)
from app.redis_client import cache_pop, cache_set
from app.security.crypto import decrypt_secret, encrypt_secret

settings = get_settings()
_refresh_locks: dict[str, asyncio.Lock] = {}


def _now() -> datetime:
    return datetime.now(UTC)


def _require_session_factory():
    if AsyncSessionLocal is None:
        raise RuntimeError("Database session factory is not initialized.")
    return AsyncSessionLocal


def _refresh_lock(account_id: str) -> asyncio.Lock:
    lock = _refresh_locks.get(account_id)
    if lock is None:
        lock = asyncio.Lock()
        _refresh_locks[account_id] = lock
    return lock


async def save_oauth_state(
    state: str,
    user_id: str,
    namespace: str = "google",
) -> None:
    await cache_set(
        f"integration:{namespace}:oauth:{state}",
        {"user_id": user_id},
        ttl=600,
    )


async def pop_oauth_state(
    state: str,
    namespace: str = "google",
) -> dict[str, Any] | None:
    return await cache_pop(f"integration:{namespace}:oauth:{state}")


async def save_google_account(
    user_id: str,
    token: dict[str, Any],
    identity: dict[str, Any],
    provider: str = "google",
) -> dict[str, Any]:
    access = str(token.get("access_token") or "")
    refresh = str(token.get("refresh_token") or "")
    if not access or not refresh:
        raise ValueError(
            "Google OAuth did not return the required access and refresh tokens."
        )

    account_id = uuid.uuid4()
    expires = int(token.get("expires_in") or 3600)
    record = {
        "id": account_id,
        "user_id": user_id,
        "provider": provider,
        "external_account_id": str(
            identity.get("sub") or identity.get("email") or account_id
        ),
        "display_name": identity.get("email") or identity.get("name"),
        "access_token_enc": encrypt_secret(access),
        "refresh_token_enc": encrypt_secret(refresh),
        "token_expires_at": _now() + timedelta(seconds=max(60, expires - 60)),
        "scopes": str(token.get("scope") or "").split(),
        "metadata": identity,
    }

    session_factory = _require_session_factory()
    async with session_factory() as session:
        await session.execute(
            text(
                """
                INSERT INTO pamasmma_integration_accounts
                (id,user_id,provider,external_account_id,display_name,
                 access_token_enc,refresh_token_enc,token_expires_at,scopes,
                 metadata,status)
                VALUES
                (:id,:user_id,:provider,:external_account_id,:display_name,
                 :access_token_enc,:refresh_token_enc,:token_expires_at,:scopes,
                 :metadata,'active')
                ON CONFLICT (user_id,provider,external_account_id)
                DO UPDATE SET
                  display_name=EXCLUDED.display_name,
                  access_token_enc=EXCLUDED.access_token_enc,
                  refresh_token_enc=EXCLUDED.refresh_token_enc,
                  token_expires_at=EXCLUDED.token_expires_at,
                  scopes=EXCLUDED.scopes,
                  metadata=EXCLUDED.metadata,
                  status='active',
                  updated_at=now()
                """
            ),
            record,
        )
        await session.commit()

    return {
        "id": str(account_id),
        "provider": provider,
        "external_account_id": record["external_account_id"],
        "display_name": record["display_name"],
        "scopes": record["scopes"],
        "status": "active",
    }


async def list_integrations(user_id: str) -> list[dict[str, Any]]:
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT id::text AS id, provider, external_account_id,
                       display_name, scopes, status, token_expires_at,
                       created_at, updated_at
                FROM pamasmma_integration_accounts
                WHERE user_id=:user_id
                ORDER BY created_at DESC
                """
            ),
            {"user_id": user_id},
        )
        return [dict(row) for row in result.mappings().all()]


async def get_integration(
    user_id: str,
    account_id: str,
) -> dict[str, Any] | None:
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT *
                FROM pamasmma_integration_accounts
                WHERE id=:id AND user_id=:user_id AND status='active'
                """
            ),
            {"id": account_id, "user_id": user_id},
        )
        row = result.mappings().first()
    return dict(row) if row else None


async def delete_integration_account(
    user_id: str,
    account_id: str,
    provider: str | None = None,
) -> dict[str, Any] | None:
    """Delete an owner-scoped integration account and return its row for best-effort token revoke."""
    session_factory = _require_session_factory()
    clause = "id=:id AND user_id=:user_id"
    params: dict[str, Any] = {"id": account_id, "user_id": user_id}
    if provider:
        clause += " AND provider=:provider"
        params["provider"] = provider
    async with session_factory() as session:
        result = await session.execute(
            text(f"SELECT * FROM pamasmma_integration_accounts WHERE {clause}"),
            params,
        )
        row = result.mappings().first()
        if not row:
            return None
        await session.execute(
            text(f"DELETE FROM pamasmma_integration_accounts WHERE {clause}"),
            params,
        )
        await session.commit()
    return dict(row)


async def google_access_token(user_id: str, account_id: str) -> str:
    account = await get_integration(user_id, account_id)
    if not account:
        raise ValueError("Google integration account not found.")

    access = decrypt_secret(account["access_token_enc"])
    expires = account.get("token_expires_at")
    if expires and expires > _now() + timedelta(seconds=30):
        return access

    async with _refresh_lock(account_id):
        # Re-read inside the lock so concurrent callers reuse the freshly stored token.
        refreshed = await get_integration(user_id, account_id)
        if not refreshed:
            raise ValueError("Google integration account not found.")
        refreshed_exp = refreshed.get("token_expires_at")
        if refreshed_exp and refreshed_exp > _now() + timedelta(seconds=30):
            return decrypt_secret(refreshed["access_token_enc"])

        token = await refresh_access_token(
            decrypt_secret(refreshed["refresh_token_enc"])
        )
        new_access = str(token.get("access_token") or "")
        if not new_access:
            raise ValueError("Google token refresh returned no access token.")

        new_exp = _now() + timedelta(
            seconds=max(60, int(token.get("expires_in") or 3600) - 60)
        )
        session_factory = _require_session_factory()
        async with session_factory() as session:
            await session.execute(
                text(
                    """
                    UPDATE pamasmma_integration_accounts
                    SET access_token_enc=:token,
                        token_expires_at=:expires,
                        updated_at=now()
                    WHERE id=:id AND user_id=:user_id
                    """
                ),
                {
                    "token": encrypt_secret(new_access),
                    "expires": new_exp,
                    "id": account_id,
                    "user_id": user_id,
                },
            )
            await session.commit()
        return new_access


async def upsert_health_snapshots(
    user_id: str,
    source: str,
    metrics: list[dict[str, Any]],
    *,
    device_label: str | None = None,
) -> int:
    """Persist normalized read-only health snapshots idempotently."""
    if source not in {"google_health_api", "android_health_connect"}:
        raise ValueError("Unsupported health snapshot source.")
    if not metrics:
        return 0
    session_factory = _require_session_factory()
    saved = 0
    async with session_factory() as session:
        for metric in metrics:
            start = datetime.fromisoformat(str(metric["window_start"]).replace("Z", "+00:00"))
            end = datetime.fromisoformat(str(metric["window_end"]).replace("Z", "+00:00"))
            await session.execute(
                text(
                    """
                    INSERT INTO pamasmma_health_snapshots
                    (id,user_id,source,metric_type,value,unit,window_start,window_end,
                     source_app,device_label,synced_at)
                    VALUES
                    (:id,:user_id,:source,:metric_type,:value,:unit,:window_start,:window_end,
                     :source_app,:device_label,now())
                    ON CONFLICT (user_id,source,metric_type,window_start,window_end)
                    DO UPDATE SET
                      value=EXCLUDED.value,
                      unit=EXCLUDED.unit,
                      source_app=COALESCE(EXCLUDED.source_app, pamasmma_health_snapshots.source_app),
                      device_label=COALESCE(EXCLUDED.device_label, pamasmma_health_snapshots.device_label),
                      synced_at=now()
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "user_id": user_id,
                    "source": source,
                    "metric_type": str(metric["metric_type"]),
                    "value": float(metric["value"]),
                    "unit": str(metric["unit"]),
                    "window_start": start,
                    "window_end": end,
                    "source_app": metric.get("source_app"),
                    "device_label": device_label,
                },
            )
            saved += 1
        await session.commit()
    return saved


async def list_health_snapshots(
    user_id: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    bounded = min(max(limit, 1), 200)
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT id::text AS id, source, metric_type, value, unit,
                       window_start, window_end, source_app, device_label, synced_at
                FROM pamasmma_health_snapshots
                WHERE user_id=:user_id
                ORDER BY window_end DESC, synced_at DESC
                LIMIT :limit
                """
            ),
            {"user_id": user_id, "limit": bounded},
        )
        return [dict(row) for row in result.mappings().all()]


def validate_mcp_endpoint(endpoint: str) -> str:
    """Validate remote MCP egress against transport and host policy."""
    parsed = urlparse(endpoint)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https":
        raise ValueError("MCP endpoints must use HTTPS.")
    if not host or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("MCP endpoint must be an HTTPS URL without embedded credentials or fragments.")
    if parsed.port not in (None, 443):
        raise ValueError("MCP endpoint must use the standard HTTPS port 443.")

    local_suffixes = (".localhost", ".local", ".internal", ".lan", ".home")
    if host in {"localhost", "metadata.google.internal"} or host.endswith(local_suffixes):
        raise ValueError("Local and internal MCP destinations are not permitted.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # Some URL/network stacks accept legacy IPv4 forms such as 127.1,
        # 2130706433, or 0x7f000001 and normalize them to loopback addresses.
        # Reject any host that inet_aton recognizes as an address but
        # ipaddress did not accept as a canonical IPv4/IPv6 literal.
        try:
            socket.inet_aton(host)
        except OSError:
            address = None
        else:
            raise ValueError("Non-canonical IP literal addresses are not permitted.")
    if address and (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    ):
        raise ValueError("Private, loopback, link-local and reserved IP destinations are not permitted.")

    # Any public HTTPS MCP host may be owner-registered. DNS resolution and IP pinning
    # are enforced by the outbound transport for the MCP endpoint and OAuth hosts.
    return host


async def save_mcp_connector(
    user_id: str,
    name: str,
    endpoint: str,
    bearer_token: str | None,
    enabled: bool,
    auth_mode: str = "bearer",
    custom_headers: dict[str, str] | None = None,
    oauth_scopes: str | None = None,
    oauth_client_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    validate_mcp_endpoint(endpoint)
    if auth_mode not in {"none", "bearer", "oauth", "custom_headers"}:
        raise ValueError("Unsupported MCP authentication mode.")
    if auth_mode == "custom_headers":
        custom_headers = normalize_custom_mcp_headers(custom_headers)
        if bearer_token:
            raise ValueError("Custom-header-only authentication cannot be combined with a bearer token.")
    elif auth_mode in {"bearer", "oauth"} and custom_headers:
        custom_headers = normalize_custom_mcp_headers(
            custom_headers,
            block_authorization=True,
        )
    elif custom_headers:
        raise ValueError("Public MCP connectors cannot include custom authentication headers.")
    if auth_mode == "none" and bearer_token:
        raise ValueError("Public MCP connectors cannot include a bearer token.")
    if auth_mode == "oauth" and bearer_token:
        raise ValueError("Do not supply a bearer token when auth_mode is 'oauth'.")

    session_factory = _require_session_factory()
    connector_id = uuid.uuid4()
    auth_status = (
        "disconnected"
        if auth_mode == "oauth"
        else ("public" if auth_mode == "none" else "configured")
    )
    client_info_enc = (
        encrypt_secret(json.dumps(oauth_client_info))
        if oauth_client_info and auth_mode == "oauth"
        else None
    )
    async with session_factory() as session:
        await session.execute(
            text(
                """
                INSERT INTO pamasmma_mcp_connectors
                (id,user_id,name,endpoint,bearer_token_enc,custom_headers_enc,
                 oauth_client_info_enc,enabled,auth_mode,auth_status,oauth_scopes)
                VALUES (:id,:user_id,:name,:endpoint,:token,:custom_headers,
                        :oauth_client_info_enc,:enabled,:auth_mode,:auth_status,:oauth_scopes)
                """
            ),
            {
                "id": connector_id,
                "user_id": user_id,
                "name": name,
                "endpoint": endpoint,
                "token": encrypt_secret(bearer_token) if bearer_token else None,
                "custom_headers": (
                    encrypt_secret(json.dumps(custom_headers))
                    if custom_headers else None
                ),
                "oauth_client_info_enc": client_info_enc,
                "enabled": enabled,
                "auth_mode": auth_mode,
                "auth_status": auth_status,
                "oauth_scopes": oauth_scopes,
            },
        )
        await session.commit()

    return {
        "id": str(connector_id),
        "name": name,
        "endpoint": endpoint,
        "enabled": enabled,
        "auth_mode": auth_mode,
        "auth_status": auth_status,
        "oauth_scopes": oauth_scopes,
        "has_bearer_token": bool(bearer_token),
        "has_custom_headers": bool(custom_headers),
        "has_oauth_client_info": bool(client_info_enc),
        "has_oauth_tokens": False,
        "supports_public_discovery": is_google_workspace_mcp_endpoint(endpoint),
        "consecutive_failures": 0,
    }


async def update_mcp_connector(
    user_id: str,
    connector_id: str,
    *,
    name: str | None = None,
    endpoint: str | None = None,
    auth_mode: str | None = None,
    bearer_token: str | None = None,
    clear_bearer_token: bool = False,
    custom_headers: dict[str, str] | None = None,
    clear_custom_headers: bool = False,
    oauth_scopes: str | None = None,
    oauth_client_info: dict[str, Any] | None = None,
    enabled: bool | None = None,
) -> dict[str, Any] | None:
    """Update an existing MCP connector in place; invalidate OAuth tokens on auth/endpoint changes."""
    session_factory = _require_session_factory()
    async with session_factory() as session:
        existing_result = await session.execute(
            text(
                """
                SELECT * FROM pamasmma_mcp_connectors
                WHERE id=:id AND user_id=:user_id
                """
            ),
            {"id": connector_id, "user_id": user_id},
        )
        existing_row = existing_result.mappings().first()
        if not existing_row:
            return None
        existing = dict(existing_row)

        next_endpoint = endpoint if endpoint is not None else str(existing["endpoint"])
        validate_mcp_endpoint(next_endpoint)
        next_auth_mode = auth_mode if auth_mode is not None else str(existing.get("auth_mode") or "bearer")
        if next_auth_mode not in {"none", "bearer", "oauth", "custom_headers"}:
            raise ValueError("Unsupported MCP authentication mode.")
        next_name = name if name is not None else str(existing["name"])
        next_enabled = enabled if enabled is not None else bool(existing.get("enabled", True))
        next_scopes = oauth_scopes if oauth_scopes is not None else existing.get("oauth_scopes")

        endpoint_changed = next_endpoint != str(existing["endpoint"])
        mode_changed = next_auth_mode != str(existing.get("auth_mode") or "bearer")
        scopes_changed = next_scopes != existing.get("oauth_scopes")
        invalidate_oauth = endpoint_changed or mode_changed or scopes_changed or (oauth_client_info is not None) or (not next_enabled)

        set_clauses = [
            "name=:name",
            "endpoint=:endpoint",
            "auth_mode=:auth_mode",
            "oauth_scopes=:oauth_scopes",
            "enabled=:enabled",
            "updated_at=now()",
        ]
        params: dict[str, Any] = {
            "id": connector_id,
            "user_id": user_id,
            "name": next_name,
            "endpoint": next_endpoint,
            "auth_mode": next_auth_mode,
            "oauth_scopes": next_scopes,
            "enabled": next_enabled,
        }

        if clear_bearer_token or next_auth_mode in {"none", "oauth", "custom_headers"}:
            set_clauses.append("bearer_token_enc=NULL")
        elif bearer_token is not None:
            set_clauses.append("bearer_token_enc=:bearer_token_enc")
            params["bearer_token_enc"] = encrypt_secret(bearer_token) if bearer_token else None

        if clear_custom_headers or next_auth_mode == "none":
            set_clauses.append("custom_headers_enc=NULL")
        elif custom_headers is not None:
            normalized = normalize_custom_mcp_headers(
                custom_headers,
                block_authorization=next_auth_mode in {"bearer", "oauth"},
            )
            set_clauses.append("custom_headers_enc=:custom_headers_enc")
            params["custom_headers_enc"] = encrypt_secret(json.dumps(normalized))

        if oauth_client_info is not None and next_auth_mode == "oauth":
            set_clauses.append("oauth_client_info_enc=:oauth_client_info_enc")
            params["oauth_client_info_enc"] = encrypt_secret(json.dumps(oauth_client_info))
        elif mode_changed and next_auth_mode != "oauth":
            set_clauses.append("oauth_client_info_enc=NULL")

        if invalidate_oauth:
            set_clauses.append("oauth_tokens_enc=NULL")
            set_clauses.append("oauth_token_expires_at=NULL")
            next_status = (
                "disconnected"
                if (not next_enabled or next_auth_mode == "oauth")
                else ("public" if next_auth_mode == "none" else "configured")
            )
            set_clauses.append("auth_status=:auth_status")
            params["auth_status"] = next_status
        elif not next_enabled:
            set_clauses.append("auth_status='disconnected'")

        if endpoint_changed or mode_changed:
            set_clauses.extend(
                [
                    "last_health_status=NULL",
                    "last_health_checked_at=NULL",
                    "last_latency_ms=NULL",
                    "last_error_category=NULL",
                    "last_error_message=NULL",
                    "last_transport=NULL",
                    "last_tool_count=NULL",
                    "consecutive_failures=0",
                ]
            )

        updated_result = await session.execute(
            text(
                f"""
                UPDATE pamasmma_mcp_connectors
                SET {', '.join(set_clauses)}
                WHERE id=:id AND user_id=:user_id
                RETURNING id::text AS id, name, endpoint, enabled, auth_mode, auth_status,
                          oauth_scopes, created_at, updated_at,
                          (bearer_token_enc IS NOT NULL) AS has_bearer_token,
                          (custom_headers_enc IS NOT NULL) AS has_custom_headers,
                          (oauth_client_info_enc IS NOT NULL) AS has_oauth_client_info,
                          (oauth_tokens_enc IS NOT NULL) AS has_oauth_tokens,
                          last_health_status, last_health_checked_at, last_latency_ms,
                          last_error_category, last_error_message, last_transport,
                          last_tool_count, consecutive_failures, oauth_token_expires_at
                """
            ),
            params,
        )
        await session.commit()
        updated = dict(updated_result.mappings().one())
        updated["supports_public_discovery"] = is_google_workspace_mcp_endpoint(str(updated["endpoint"]))
        return updated


async def save_mcp_health_check(
    user_id: str,
    connector_id: str,
    *,
    status: str,
    latency_ms: int | None = None,
    error_category: str | None = None,
    error_message: str | None = None,
    transport: str | None = None,
    tool_count: int | None = None,
    oauth_token_expires_at: str | None = None,
) -> dict[str, Any] | None:
    """Persist the latest MCP connector probe result and update consecutive_failures."""
    session_factory = _require_session_factory()
    parsed_expiry: datetime | None = None
    if oauth_token_expires_at:
        try:
            parsed_expiry = datetime.fromisoformat(oauth_token_expires_at.replace("Z", "+00:00"))
        except ValueError:
            parsed_expiry = None
    is_failure = status == "unhealthy"
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                UPDATE pamasmma_mcp_connectors
                SET last_health_status=:status,
                    last_health_checked_at=now(),
                    last_latency_ms=:latency_ms,
                    last_error_category=:error_category,
                    last_error_message=:error_message,
                    last_transport=COALESCE(:transport, last_transport),
                    last_tool_count=CASE WHEN :tool_count IS NOT NULL THEN :tool_count ELSE last_tool_count END,
                    consecutive_failures=CASE WHEN :is_failure THEN consecutive_failures + 1 ELSE 0 END,
                    oauth_token_expires_at=COALESCE(:oauth_token_expires_at, oauth_token_expires_at)
                WHERE id=:id AND user_id=:user_id
                RETURNING last_health_checked_at, consecutive_failures
                """
            ),
            {
                "id": connector_id,
                "user_id": user_id,
                "status": status[:40],
                "latency_ms": max(0, latency_ms) if latency_ms is not None else None,
                "error_category": error_category[:80] if error_category else None,
                "error_message": error_message[:1000] if error_message else None,
                "transport": transport[:40] if transport else None,
                "tool_count": tool_count,
                "is_failure": is_failure,
                "oauth_token_expires_at": parsed_expiry,
            },
        )
        await session.commit()
        row = result.mappings().first()
        return dict(row) if row else None


async def list_mcp_connectors(user_id: str) -> list[dict[str, Any]]:
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT id::text AS id, name, endpoint, enabled, auth_mode, auth_status,
                       oauth_scopes, created_at, updated_at,
                       (bearer_token_enc IS NOT NULL) AS has_bearer_token,
                       (custom_headers_enc IS NOT NULL) AS has_custom_headers,
                       (oauth_client_info_enc IS NOT NULL) AS has_oauth_client_info,
                       (oauth_tokens_enc IS NOT NULL) AS has_oauth_tokens,
                       last_health_status, last_health_checked_at, last_latency_ms,
                       last_error_category, last_error_message, last_transport,
                       last_tool_count, consecutive_failures, oauth_token_expires_at
                FROM pamasmma_mcp_connectors
                WHERE user_id=:user_id
                ORDER BY created_at DESC
                """
            ),
            {"user_id": user_id},
        )
        rows = [dict(row) for row in result.mappings().all()]
    for row in rows:
        row["supports_public_discovery"] = is_google_workspace_mcp_endpoint(str(row.get("endpoint") or ""))
    return rows


async def get_mcp_connector(
    user_id: str,
    connector_id: str,
) -> dict[str, Any] | None:
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT *
                FROM pamasmma_mcp_connectors
                WHERE id=:id AND user_id=:user_id AND enabled=true
                """
            ),
            {"id": connector_id, "user_id": user_id},
        )
        row = result.mappings().first()
    return dict(row) if row else None


async def _save_mcp_oauth_blob(
    user_id: str,
    connector_id: str,
    column: str,
    value: dict[str, Any],
) -> None:
    columns = {
        "tokens": "oauth_tokens_enc",
        "client_info": "oauth_client_info_enc",
    }
    if column not in columns:
        raise ValueError("Unsupported OAuth credential type.")
    encrypted = encrypt_secret(json.dumps(value))
    auth_status = ", auth_status='connected'" if column == "tokens" else ""
    expiry_clause = ""
    params: dict[str, Any] = {"payload": encrypted, "id": connector_id, "user_id": user_id}
    if column == "tokens":
        expires_in = value.get("expires_in")
        if isinstance(expires_in, (int, float)) and expires_in > 0:
            expiry_clause = ", oauth_token_expires_at=:oauth_token_expires_at"
            params["oauth_token_expires_at"] = _now() + timedelta(seconds=int(expires_in))
    statement = (
        f"UPDATE pamasmma_mcp_connectors SET {columns[column]}=:payload"
        f"{auth_status}{expiry_clause}, updated_at=now() "
        "WHERE id=:id AND user_id=:user_id AND enabled=true AND auth_mode='oauth'"
    )
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(text(statement), params)
        await session.commit()
        if cast(CursorResult[Any], result).rowcount != 1:
            raise ValueError("OAuth MCP connector not found or disabled.")


async def save_mcp_oauth_tokens(
    user_id: str,
    connector_id: str,
    value: dict[str, Any],
) -> None:
    await _save_mcp_oauth_blob(user_id, connector_id, "tokens", value)


async def save_mcp_oauth_client_info(
    user_id: str,
    connector_id: str,
    value: dict[str, Any],
) -> None:
    await _save_mcp_oauth_blob(user_id, connector_id, "client_info", value)


async def clear_mcp_oauth_credentials(user_id: str, connector_id: str) -> None:
    """Clear tokens while retaining OAuth client registration for safe reconnects."""
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                UPDATE pamasmma_mcp_connectors
                SET oauth_tokens_enc=NULL, oauth_token_expires_at=NULL,
                    auth_status='disconnected', updated_at=now()
                WHERE id=:id AND user_id=:user_id AND auth_mode='oauth'
                """
            ),
            {"id": connector_id, "user_id": user_id},
        )
        await session.commit()
        if cast(CursorResult[Any], result).rowcount != 1:
            raise ValueError("OAuth MCP connector not found.")


async def update_mcp_oauth_status(
    user_id: str,
    connector_id: str,
    status: str,
) -> None:
    if status not in {"disconnected", "connected", "error"}:
        raise ValueError("Unsupported MCP OAuth status.")
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                UPDATE pamasmma_mcp_connectors
                SET auth_status=:status, updated_at=now()
                WHERE id=:id AND user_id=:user_id AND auth_mode='oauth' AND enabled=true
                """
            ),
            {"status": status, "id": connector_id, "user_id": user_id},
        )
        await session.commit()
        if cast(CursorResult[Any], result).rowcount != 1:
            raise ValueError("OAuth MCP connector not found or disabled.")


async def set_mcp_connector_enabled(
    user_id: str,
    connector_id: str,
    enabled: bool,
) -> bool:
    """Enable or disable a connector for its owner; disabling revokes OAuth tokens."""
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                UPDATE pamasmma_mcp_connectors
                SET enabled=:enabled,
                    auth_status=CASE
                        WHEN NOT :enabled THEN 'disconnected'
                        WHEN auth_mode IN ('bearer', 'custom_headers') THEN 'configured'
                        WHEN auth_mode='none' THEN 'public'
                        ELSE auth_status
                    END,
                    oauth_tokens_enc=CASE
                        WHEN :enabled THEN oauth_tokens_enc
                        ELSE NULL
                    END,
                    oauth_token_expires_at=CASE
                        WHEN :enabled THEN oauth_token_expires_at
                        ELSE NULL
                    END,
                    updated_at=now()
                WHERE id=:id AND user_id=:user_id
                """
            ),
            {"enabled": enabled, "id": connector_id, "user_id": user_id},
        )
        await session.commit()
    return cast(CursorResult[Any], result).rowcount == 1


async def delete_mcp_connector(user_id: str, connector_id: str) -> bool:
    """Delete one connector and its encrypted credentials for the owning user only."""
    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                DELETE FROM pamasmma_mcp_connectors
                WHERE id=:id AND user_id=:user_id
                """
            ),
            {"id": connector_id, "user_id": user_id},
        )
        await session.commit()
    return cast(CursorResult[Any], result).rowcount == 1


def _sha256_json(value: Any) -> str:
    serialized = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


async def create_mcp_tool_audit(
    user_id: str,
    connector_id: str,
    connector_name: str,
    tool_name: str,
    arguments: dict[str, Any],
    confirmation_required: bool,
    confirmed: bool,
    status: str = "started",
) -> str:
    """Persist metadata and a digest, never raw tool arguments or results."""
    if status not in {"started", "blocked"}:
        raise ValueError("Initial MCP audit status must be started or blocked.")
    audit_id = uuid.uuid4()
    created_at = _now()
    finished_at = created_at if status == "blocked" else None
    session_factory = _require_session_factory()
    async with session_factory() as session:
        await session.execute(
            text(
                """
                INSERT INTO pamasmma_mcp_tool_audit
                (id,user_id,connector_id,connector_name,tool_name,status,
                 confirmation_required,confirmed,arguments_sha256,created_at,finished_at)
                VALUES
                (:id,:user_id,:connector_id,:connector_name,:tool_name,:status,
                 :confirmation_required,:confirmed,:arguments_sha256,:created_at,:finished_at)
                """
            ),
            {
                "id": audit_id,
                "user_id": user_id,
                "connector_id": uuid.UUID(str(connector_id)),
                "connector_name": connector_name,
                "tool_name": tool_name,
                "status": status,
                "confirmation_required": confirmation_required,
                "confirmed": confirmed,
                "arguments_sha256": _sha256_json(arguments),
                "created_at": created_at,
                "finished_at": finished_at,
            },
        )
        await session.commit()
    return str(audit_id)


async def finish_mcp_tool_audit(
    user_id: str,
    audit_id: str,
    status: str,
    duration_ms: int,
    result: Any = None,
    error_type: str | None = None,
) -> None:
    if status not in {"succeeded", "failed"}:
        raise ValueError("Final MCP audit status must be succeeded or failed.")
    result_hash = _sha256_json(result) if result is not None else None
    session_factory = _require_session_factory()
    async with session_factory() as session:
        updated = await session.execute(
            text(
                """
                UPDATE pamasmma_mcp_tool_audit
                SET status=:status,result_sha256=:result_sha256,duration_ms=:duration_ms,
                    error_type=:error_type,finished_at=:finished_at
                WHERE id=:id AND user_id=:user_id AND status='started'
                """
            ),
            {
                "id": uuid.UUID(audit_id),
                "user_id": user_id,
                "status": status,
                "result_sha256": result_hash,
                "duration_ms": max(0, duration_ms),
                "error_type": error_type[:120] if error_type else None,
                "finished_at": _now(),
            },
        )
        await session.commit()
        if cast(CursorResult[Any], updated).rowcount != 1:
            raise ValueError("MCP audit record not found or already finalized.")


async def list_mcp_tool_audit(
    user_id: str,
    limit: int = 50,
    connector_id: str | None = None,
) -> list[dict[str, Any]]:
    bounded_limit = min(max(limit, 1), 200)
    filters = "user_id=:user_id"
    params: dict[str, Any] = {"user_id": user_id, "limit": bounded_limit}
    if connector_id:
        filters += " AND connector_id=:connector_id"
        params["connector_id"] = uuid.UUID(connector_id)

    session_factory = _require_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text(
                f"""
                SELECT id::text AS id, connector_id::text AS connector_id,
                       connector_name, tool_name, status, confirmation_required,
                       confirmed, arguments_sha256, result_sha256, duration_ms,
                       error_type, created_at, finished_at
                FROM pamasmma_mcp_tool_audit
                WHERE {filters}
                ORDER BY created_at DESC
                LIMIT :limit
                """
            ),
            params,
        )
        return [dict(row) for row in result.mappings().all()]
