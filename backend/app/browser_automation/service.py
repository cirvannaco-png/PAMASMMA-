"""Client for PAMASMMA's isolated Cloudflare Browser Run worker."""
from __future__ import annotations

import asyncio
import re

import httpx

from app.config import get_settings
from app.web_intelligence.service import WebAccessError, _validate_public_url


class BrowserAccessError(ValueError):
    """A browser task was rejected or the isolated browser was unavailable."""


def _validate_domain(raw: str) -> str:
    host = raw.strip().lower().rstrip(".")
    if (
        not host
        or len(host) > 253
        or "/" in host
        or ":" in host
        or "@" in host
        or host == "localhost"
        or host.endswith((".localhost", ".local"))
        or re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host)
    ):
        raise BrowserAccessError("Only public DNS hostnames are permitted.")
    try:
        _validate_public_url("https://" + host)
    except WebAccessError as exc:
        raise BrowserAccessError(str(exc)) from exc
    return host


async def run_browser_task(
    url: str,
    allowed_domains: list[str] | None = None,
    steps: list[dict] | None = None,
) -> dict:
    """Run a bounded read-only Playwright task on Cloudflare Browser Run."""
    settings = get_settings()
    if not settings.browser_worker_url or not settings.browser_worker_token:
        raise BrowserAccessError(
            "Interactive browser access is not configured. The isolated browser worker and its shared secret must be configured first."
        )
    try:
        safe_url = await asyncio.to_thread(_validate_public_url, url)
    except WebAccessError as exc:
        raise BrowserAccessError(str(exc)) from exc

    approved_domains = []
    for domain in (allowed_domains or [])[:9]:
        approved_domains.append(await asyncio.to_thread(_validate_domain, domain))
    safe_steps = (steps or [])[:10]
    for step in safe_steps:
        if step.get("type") not in {"click_link", "extract", "wait", "scroll"}:
            raise BrowserAccessError("Only read-only browser actions are supported.")
        if step.get("type") in {"click_link", "extract"}:
            selector = step.get("selector")
            if step.get("type") == "click_link" and not selector:
                raise BrowserAccessError("A CSS selector is required to follow a link.")
            if selector is not None and (not isinstance(selector, str) or len(selector) > 300):
                raise BrowserAccessError("The CSS selector is invalid.")
        if step.get("type") == "wait" and (
            not isinstance(step.get("ms"), int) or not 0 <= step["ms"] <= 3000
        ):
            raise BrowserAccessError("Browser waits must be between 0 and 3000 milliseconds.")

    endpoint = settings.browser_worker_url.rstrip("/") + "/v1/run"
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(settings.browser_timeout_seconds, connect=5.0),
            trust_env=False,
            follow_redirects=False,
        ) as client:
            response = await client.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {settings.browser_worker_token.get_secret_value()}",
                    "Accept": "application/json",
                },
                json={
                    "url": safe_url,
                    "allowed_domains": approved_domains,
                    "steps": safe_steps,
                },
            )
            if response.status_code == 429:
                raise BrowserAccessError(
                    "Cloudflare Browser Run is rate-limited. Wait at least 20 seconds before retrying; a daily free-tier quota may require waiting until the next UTC day."
                )
            if response.status_code >= 400:
                raise BrowserAccessError("The isolated browser rejected or could not complete the task.")
            payload = response.json()
    except BrowserAccessError:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise BrowserAccessError("The isolated browser service is unavailable.") from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
        raise BrowserAccessError("The browser service returned an invalid result.")
    payload["text"] = payload["text"][:10000]
    payload["links"] = payload.get("links", [])[:40]
    payload["extracted"] = payload.get("extracted", [])[:10]
    return payload
