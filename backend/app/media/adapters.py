"""Provider adapters for hosted media composition APIs.

Credentials stay server-side. Each adapter returns a small normalized result;
provider-specific payloads are passed through only after the API boundary validates
size and strips callback/metadata fields.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlparse

import httpx
from pydantic import SecretStr

from app.config import get_settings

settings = get_settings()
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
MAX_RESPONSE_BYTES = 2 * 1024 * 1024

PROVIDER_HOSTS = {
    "json2video": {"assets.json2video.com"},
    "shotstack": {
        "shotstack-api-stage-output.s3-ap-southeast-2.amazonaws.com",
        "shotstack-api-v1-output.s3-ap-southeast-2.amazonaws.com",
        "cdn.shotstack.io",
    },
    "creatomate": {"cdn.creatomate.com", "f002.backblazeb2.com"},
}


class MediaProviderError(RuntimeError):
    """Sanitized provider integration failure."""


def _secret(name: str) -> str | None:
    value = getattr(settings, name, None)
    if not isinstance(value, SecretStr):
        return None
    secret = value.get_secret_value().strip()
    return secret or None


def provider_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": "fal",
            "name": "fal.ai",
            "kind": "generative_video",
            "configured": bool((_secret("fal_api_key") or __import__("os").getenv("FAL_API_KEY") or __import__("os").getenv("FAL_KEY") or __import__("os").getenv("FAL_AI_KEY") or "").strip()),
            "capabilities": ["text_to_video", "video_edit"],
            "execution": "hosted_api",
        },
        {
            "id": "json2video",
            "name": "JSON2Video",
            "kind": "composition",
            "configured": bool(_secret("json2video_api_key")),
            "capabilities": ["video_composition", "template_render", "reel"],
            "execution": "hosted_api",
            "input_format": "movie_json",
        },
        {
            "id": "shotstack",
            "name": "Shotstack",
            "kind": "composition",
            "configured": bool(_secret("shotstack_api_key")),
            "capabilities": ["video_composition", "image_composition", "audio_composition"],
            "execution": "hosted_api",
            "environment": settings.shotstack_environment,
            "input_format": "edit_json",
        },
        {
            "id": "creatomate",
            "name": "Creatomate",
            "kind": "template_render",
            "configured": bool(_secret("creatomate_api_key")),
            "capabilities": ["video_composition", "image_render", "gif_render", "template_render"],
            "execution": "hosted_api",
            "input_format": "template_or_renderscript_json",
        },
        {
            "id": "openmontage_browser",
            "name": "PAMASMMA OpenMontage Browser Runtime",
            "kind": "local_composition",
            "configured": True,
            "capabilities": ["text_storyboard", "scene_card_composition", "webm_export", "private_asset_archive"],
            "execution": "user_device",
            "input_format": "storyboard_text",
            "note": "Runs composition on the user's device; no server-side FFmpeg container is provisioned.",
        },
    ]


def _provider_key(provider: str) -> str:
    field = {
        "json2video": "json2video_api_key",
        "shotstack": "shotstack_api_key",
        "creatomate": "creatomate_api_key",
    }.get(provider)
    key = _secret(field) if field else None
    if not key:
        raise MediaProviderError(f"{provider}_not_configured")
    return key


def _safe_output(provider: str, value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlparse(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or port not in (None, 443)
        or parsed.username
        or parsed.password
        or parsed.hostname.lower() not in PROVIDER_HOSTS[provider]
    ):
        return None
    if provider == "creatomate" and parsed.hostname.lower() == "f002.backblazeb2.com" and not parsed.path.startswith("/file/creatomate-"):
        return None
    return value


async def submit(provider: str, payload: dict[str, Any]) -> str:
    key = _provider_key(provider)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, trust_env=False) as client:
            if provider == "json2video":
                safe_payload = dict(payload)
                safe_payload.pop("webhook_url", None)
                safe_payload.pop("callback", None)
                response = await client.post(
                    "https://api.json2video.com/v2/movies",
                    headers={"x-api-key": key, "Content-Type": "application/json"},
                    json=safe_payload,
                )
                response.raise_for_status()
                body = response.json()
                project = body.get("project") or (body.get("movie") or {}).get("project")
                if body.get("success") is False or not isinstance(project, str) or not project:
                    raise MediaProviderError("json2video_invalid_submit_response")
                return project
            if provider == "shotstack":
                safe_payload = dict(payload)
                safe_payload.pop("callback", None)
                base = f"https://api.shotstack.io/edit/{settings.shotstack_environment}"
                response = await client.post(
                    f"{base}/render",
                    headers={"x-api-key": key, "Content-Type": "application/json", "Accept": "application/json"},
                    json=safe_payload,
                )
                response.raise_for_status()
                body = response.json()
                render_id = (body.get("response") or {}).get("id")
                if not isinstance(render_id, str) or not render_id:
                    raise MediaProviderError("shotstack_invalid_submit_response")
                return render_id
            if provider == "creatomate":
                safe_payload = dict(payload)
                safe_payload.pop("webhook_url", None)
                safe_payload.pop("metadata", None)
                response = await client.post(
                    "https://api.creatomate.com/v2/renders",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json=safe_payload,
                )
                response.raise_for_status()
                body = response.json()
                render_id = body.get("id")
                if not isinstance(render_id, str) or not render_id:
                    raise MediaProviderError("creatomate_invalid_submit_response")
                return render_id
    except httpx.HTTPStatusError as exc:
        raise MediaProviderError(f"{provider}_submit_http_{exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise MediaProviderError(f"{provider}_submit_transport_error") from exc
    raise MediaProviderError("unsupported_media_provider")


async def status(provider: str, provider_job_id: str) -> dict[str, Any]:
    key = _provider_key(provider)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, trust_env=False) as client:
            if provider == "json2video":
                response = await client.get(
                    "https://api.json2video.com/v2/movies",
                    params={"project": provider_job_id},
                    headers={"x-api-key": key},
                )
                response.raise_for_status()
                body = response.json()
                movie = body.get("movie")
                if not isinstance(movie, dict):
                    raise MediaProviderError("json2video_movie_not_found")
                state = str(movie.get("status", "")).lower()
                mapped = {"pending": "queued", "running": "in_progress", "done": "completed", "error": "failed", "timeout": "failed"}.get(state)
                if not mapped:
                    raise MediaProviderError("json2video_unknown_status")
                return {"status": mapped, "output_url": _safe_output(provider, movie.get("url")), "error": "provider_render_failed" if state in {"error", "timeout"} else None}
            if provider == "shotstack":
                base = f"https://api.shotstack.io/edit/{settings.shotstack_environment}"
                response = await client.get(
                    f"{base}/render/{quote(provider_job_id, safe='')}",
                    params={"data": "false"},
                    headers={"x-api-key": key, "Accept": "application/json"},
                )
                response.raise_for_status()
                render = (response.json().get("response") or {})
                state = str(render.get("status", "")).lower()
                if not state:
                    raise MediaProviderError("shotstack_status_missing")
                mapped = "completed" if state == "done" else "failed" if state == "failed" else "in_progress"
                return {"status": mapped, "output_url": _safe_output(provider, render.get("url")), "error": "provider_render_failed" if state == "failed" else None}
            if provider == "creatomate":
                response = await client.get(
                    f"https://api.creatomate.com/v2/renders/{quote(provider_job_id, safe='')}",
                    headers={"Authorization": f"Bearer {key}"},
                )
                response.raise_for_status()
                render = response.json()
                state = str(render.get("status", "")).lower()
                if not state:
                    raise MediaProviderError("creatomate_status_missing")
                mapped = "completed" if state == "succeeded" else "failed" if state == "failed" else "in_progress"
                return {"status": mapped, "output_url": _safe_output(provider, render.get("url")), "error": "provider_render_failed" if state == "failed" else None}
    except httpx.HTTPStatusError as exc:
        raise MediaProviderError(f"{provider}_status_http_{exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise MediaProviderError(f"{provider}_status_transport_error") from exc
    raise MediaProviderError("unsupported_media_provider")
