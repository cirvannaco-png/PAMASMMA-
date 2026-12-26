"""Safe, bounded access to public web pages and an optional search provider."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx

MAX_RESPONSE_BYTES = 1_500_000
MAX_REDIRECTS = 4
TIMEOUT_SECONDS = 12
USER_AGENT = "PAMASMMA-WebIntelligence/1.0 (+https://pamasmma.app)"


class WebAccessError(ValueError):
    """A public-web request was rejected or could not be completed."""


def _validate_public_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    if parsed.scheme != "https":
        raise WebAccessError("Only HTTPS webpages are supported.")
    if not parsed.hostname or parsed.username or parsed.password:
        raise WebAccessError("The URL is invalid.")
    if parsed.port not in (None, 443):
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


async def fetch_public_page(url: str) -> dict:
    """Fetch a bounded HTML page; validate every redirect destination."""
    current = _validate_public_url(url)
    timeout = httpx.Timeout(TIMEOUT_SECONDS, connect=5.0)
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
    ) as client:
        for redirect_count in range(MAX_REDIRECTS + 1):
            current = _validate_public_url(current)
            async with client.stream("GET", current) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location or redirect_count >= MAX_REDIRECTS:
                        raise WebAccessError("The page redirected too many times.")
                    current = urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    raise WebAccessError(f"The website returned HTTP {response.status_code}.")
                content_type = response.headers.get("content-type", "").lower()
                if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                    raise WebAccessError("Only HTML webpages can be read.")
                length = response.headers.get("content-length")
                if length and int(length) > MAX_RESPONSE_BYTES:
                    raise WebAccessError("The webpage is larger than the allowed limit.")
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_RESPONSE_BYTES:
                        raise WebAccessError("The webpage exceeded the allowed size.")
                    chunks.append(chunk)
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(b"".join(chunks), "html.parser")
                for node in soup(["script", "style", "noscript", "svg", "iframe", "form"]):
                    node.decompose()
                title = soup.title.get_text(" ", strip=True) if soup.title else ""
                text = " ".join(soup.get_text(" ", strip=True).split())
                return {
                    "url": str(response.url),
                    "title": title[:300],
                    "text": text[:30000],
                    "content_type": content_type,
                    "truncated": len(text) > 30000,
                }
    raise WebAccessError("The webpage could not be retrieved.")


async def search_public_web(query: str, api_key: str | None) -> dict:
    """Search with Tavily when configured; never silently fabricate results."""
    cleaned = " ".join(query.split())
    if not cleaned or len(cleaned) > 500:
        raise WebAccessError("Search query must contain 1–500 characters.")
    if not api_key:
        raise WebAccessError("Web search is not configured. Add TAVILY_API_KEY to the backend environment.")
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
    results = []
    for item in payload.get("results", [])[:6]:
        url = item.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        results.append({
            "title": str(item.get("title", ""))[:300],
            "url": url[:2048],
            "snippet": str(item.get("content", ""))[:1200],
            "score": item.get("score"),
        })
    return {"query": cleaned, "provider": "tavily", "results": results}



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
        safe_urls.append(_validate_public_url(url))
    if not safe_urls:
        return {"results": [], "failed_results": []}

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

    extracted = []
    for item in payload.get("results", [])[:3]:
        url = item.get("url")
        content = item.get("raw_content")
        if isinstance(url, str) and isinstance(content, str):
            extracted.append({
                "url": url[:2048],
                "content": content[:8000],
            })
    return {
        "results": extracted,
        "failed_results": payload.get("failed_results", [])[:3],
    }
