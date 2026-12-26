"""Search the curated mcpHQ Awesome MCP Servers catalogue.

Catalogue entries are discovery hints, not trusted executable configuration. Only
remote Streamable HTTP endpoints are eligible for one-click configuration; local
stdio servers require an operator-managed runtime and are never launched by PAMASMMA.
"""
from __future__ import annotations

import time
from typing import Any

import httpx

_CATALOG_URL = "https://mcphq.org/api/servers.json"
_CACHE_TTL_SECONDS = 900
_cache: list[dict[str, Any]] = []
_cache_loaded_at = 0.0


async def _catalogue() -> list[dict[str, Any]]:
    global _cache, _cache_loaded_at
    now = time.monotonic()
    if _cache and now - _cache_loaded_at < _CACHE_TTL_SECONDS:
        return _cache
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20), follow_redirects=False, trust_env=False
    ) as client:
        response = await client.get(_CATALOG_URL)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, list):
        raise ValueError("Awesome MCP catalogue returned an unexpected format.")
    _cache = [item for item in payload if isinstance(item, dict)]
    _cache_loaded_at = now
    return _cache


def _normalise(item: dict[str, Any]) -> dict[str, Any]:
    endpoints = item.get("endpoints")
    endpoint = (
        endpoints.get("streamableHttp")
        if isinstance(endpoints, dict)
        else None
    )
    transports = item.get("transport")
    transports = transports if isinstance(transports, list) else []
    auth = item.get("auth")
    auth = auth if isinstance(auth, list) else []
    remote_http = "streamable-http" in transports and isinstance(endpoint, str)
    explicitly_public = any(
        str(method).lower() in {"none", "no-auth", "public"} for method in auth
    )
    return {
        "name": str(item.get("name") or "Unnamed MCP server")[:255],
        "description": str(item.get("description") or "")[:1200],
        "category": str(item.get("category") or ""),
        "provider": str(item.get("provider") or ""),
        "language": str(item.get("language") or "Other"),
        "tags": [str(tag)[:80] for tag in item.get("tags", [])[:20]]
        if isinstance(item.get("tags"), list)
        else [],
        "endpoint": endpoint if remote_http else None,
        "transport": transports,
        "auth": auth,
        "auth_mode": "none" if explicitly_public else (
            "oauth" if "oauth" in auth else "bearer" if auth else "unknown"
        ),
        "backing": str(item.get("backing") or "unknown"),
        "official": str(item.get("backing") or "").lower() in {"protocol", "vendor"},
        "pricing": str(item.get("pricing") or "unspecified"),
        "repository": item.get("repository") or item.get("url"),
        "connectable": bool(remote_http),
        "runtime_note": (
            "Remote Streamable HTTP endpoint; inspect provider auth and permissions before connecting."
            if remote_http
            else "Not directly connectable on PAMASMMA Free: this entry has no remote Streamable HTTP endpoint. Local stdio servers need a separately managed runtime."
        ),
        "source": "mcpHQ Awesome MCP Servers",
    }


async def search_awesome_mcp_servers(
    query: str = "",
    category: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    entries = await _catalogue()
    needle = query.strip().casefold()
    category_filter = category.strip().casefold() if category else ""
    results: list[dict[str, Any]] = []
    for raw in entries:
        item = _normalise(raw)
        haystack = " ".join(
            [item["name"], item["description"], item["category"], item["provider"]]
            + item["tags"]
        ).casefold()
        if needle and needle not in haystack:
            continue
        if category_filter and category_filter not in item["category"].casefold():
            continue
        results.append(item)
        if len(results) >= max(1, min(limit, 100)):
            break
    return results
