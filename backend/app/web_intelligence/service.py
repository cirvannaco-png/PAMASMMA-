"""Safe, bounded access to public web pages and an optional search provider."""
# ruff: noqa: I001
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import socket
import time
from collections import OrderedDict
from copy import deepcopy
from urllib.parse import urlparse

import httpx


# Cache only public search/extraction responses. The cache key is a digest, the
# cache is bounded and short-lived, and no conversation or model output is kept.
_PUBLIC_CACHE: OrderedDict[str, tuple[float, dict]] = OrderedDict()
_PUBLIC_CACHE_TTL_SECONDS = 180
_PUBLIC_CACHE_MAX_ENTRIES = 128


def _public_cache_key(namespace: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"{namespace}:{digest}"


def _public_cache_get(key: str) -> dict | None:
    entry = _PUBLIC_CACHE.get(key)
    if entry is None:
        return None
    expires_at, value = entry
    if expires_at <= time.monotonic():
        _PUBLIC_CACHE.pop(key, None)
        return None
    _PUBLIC_CACHE.move_to_end(key)
    return deepcopy(value)


def _public_cache_set(key: str, value: dict) -> None:
    _PUBLIC_CACHE[key] = (time.monotonic() + _PUBLIC_CACHE_TTL_SECONDS, deepcopy(value))
    _PUBLIC_CACHE.move_to_end(key)
    while len(_PUBLIC_CACHE) > _PUBLIC_CACHE_MAX_ENTRIES:
        _PUBLIC_CACHE.popitem(last=False)


class WebAccessError(ValueError):
    """A public-web request was rejected or could not be completed."""


def _validate_public_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    if parsed.scheme != "https":
        raise WebAccessError("Only HTTPS webpages are supported.")
    if not parsed.hostname or parsed.username or parsed.password:
        raise WebAccessError("The URL is invalid.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise WebAccessError("The URL contains an invalid port.") from exc
    if port not in (None, 443):
        raise WebAccessError("Only the standard HTTPS port is supported.")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise WebAccessError("Private and local network destinations are blocked.")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise WebAccessError("The destination could not be resolved.") from exc
    if not addresses:
        raise WebAccessError("The destination could not be resolved.")
    for address in addresses:
        ip = ipaddress.ip_address(str(address).split("%", 1)[0])
        if not ip.is_global:
            raise WebAccessError("Private and non-public network destinations are blocked.")
    return raw_url.strip()


async def search_public_web(query: str, api_key: str | None) -> dict:
    """Search with Tavily when configured; never silently fabricate results."""
    cleaned = " ".join(query.split())
    if not cleaned or len(cleaned) > 500:
        raise WebAccessError("Search query must contain 1–500 characters.")
    if not api_key:
        raise WebAccessError("Web search is not configured. Add TAVILY_API_KEY to the backend environment.")
    cache_key = _public_cache_key("search", cleaned.casefold())
    cached = _public_cache_get(cache_key)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0), trust_env=False) as client:
            response = await client.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "query": cleaned,
                    "search_depth": "basic",
                    "max_results": 6,
                    "include_answer": False,
                    "include_raw_content": False,
                },
            )
            if response.status_code >= 400:
                raise WebAccessError("The configured search provider is unavailable.")
            payload = response.json()
    except WebAccessError:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise WebAccessError("The configured search provider is unavailable.") from exc
    if not isinstance(payload, dict):
        raise WebAccessError("The search provider returned an invalid response.")
    raw_results = payload.get("results", [])
    if not isinstance(raw_results, list):
        raise WebAccessError("The search provider returned an invalid result set.")
    results = []
    for item in raw_results[:6]:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        results.append({
            "title": str(item.get("title", ""))[:300],
            "url": url[:2048],
            "snippet": str(item.get("content", ""))[:1200],
            "score": item.get("score"),
        })
    result = {"query": cleaned, "provider": "tavily", "results": results}
    _public_cache_set(cache_key, result)
    return result



async def extract_public_pages(
    urls: list[str],
    query: str,
    api_key: str | None,
) -> dict:
    """Extract a small batch of public pages through Tavily's hosted fetcher."""
    if not api_key:
        raise WebAccessError("Web extraction is not configured.")
    cleaned_query = " ".join(query.split())[:500]
    safe_urls = []
    for url in urls[:3]:
        try:
            safe_urls.append(await asyncio.to_thread(_validate_public_url, url))
        except WebAccessError:
            continue
    if not safe_urls:
        return {"results": [], "failed_results": []}
    cache_key = _public_cache_key("extract", cleaned_query.casefold() + "\n" + "\n".join(safe_urls))
    cached = _public_cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(25.0, connect=5.0),
            trust_env=False,
        ) as client:
            response = await client.post(
                "https://api.tavily.com/extract",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "urls": safe_urls,
                    "query": cleaned_query,
                    "chunks_per_source": 3,
                    "extract_depth": "basic",
                    "format": "markdown",
                    "timeout": 20,
                    "include_images": False,
                },
            )
            if response.status_code >= 400:
                raise WebAccessError("The configured web extraction provider is unavailable.")
            payload = response.json()
    except WebAccessError:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise WebAccessError("The configured web extraction provider is unavailable.") from exc

    if not isinstance(payload, dict):
        raise WebAccessError("The extraction provider returned an invalid response.")
    raw_results = payload.get("results", [])
    if not isinstance(raw_results, list):
        raise WebAccessError("The extraction provider returned an invalid result set.")
    extracted = []
    for item in raw_results[:3]:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        content = item.get("raw_content")
        if isinstance(url, str) and isinstance(content, str):
            extracted.append({
                "url": url[:2048],
                "content": content[:8000],
            })
    result = {
        "results": extracted,
        "failed_results": payload.get("failed_results", [])[:3],
    }
    _public_cache_set(cache_key, result)
    return result



