"""Gemini Interactions API adapter for native image generation and editing."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

import httpx

from app.config import get_settings


@dataclass(frozen=True)
class GeneratedImage:
    data: bytes
    mime_type: str
    model: str
    response_text: str | None = None


class GeminiImageProvider:
    """Calls Google's image-capable Interactions API using the server-side key."""

    endpoint = "https://generativelanguage.googleapis.com/v1beta/interactions"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        settings = get_settings()
        image_key = getattr(settings, "gemini_image_api_key", None) or settings.gemini_api_key
        if not image_key:
            raise RuntimeError("GEMINI_API_KEY or GEMINI_IMAGE_API_KEY is not configured.")
        self.api_key = image_key.get_secret_value()
        self.model = settings.gemini_image_model
        self.timeout = settings.gemini_image_timeout_seconds
        self.client = client

    @staticmethod
    def _input(prompt: str, source_image: bytes | None, source_mime: str | None, reference_images: list[tuple[bytes, str]] | None = None) -> list[dict]:
        parts: list[dict] = []
        if source_image is not None:
            if not source_mime:
                raise ValueError("Source image MIME type is required.")
            parts.append({
                "type": "image",
                "mime_type": source_mime,
                "data": base64.b64encode(source_image).decode("ascii"),
            })
        for image_data, image_mime in reference_images or []:
            parts.append({"type": "image", "mime_type": image_mime, "data": base64.b64encode(image_data).decode("ascii")})
        parts.append({"type": "text", "text": prompt})
        return parts

    @staticmethod
    def _extract_image(payload: dict, model: str) -> GeneratedImage:
        response_text = payload.get("output_text")
        candidates: list[dict] = []
        output_image = payload.get("output_image")
        if isinstance(output_image, dict):
            candidates.append(output_image)
        for step in payload.get("steps") or []:
            if not isinstance(step, dict):
                continue
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "image":
                    candidates.append(part)
                elif isinstance(part, dict) and part.get("type") == "text":
                    response_text = response_text or part.get("text")

        for item in candidates:
            encoded = item.get("data")
            mime = item.get("mime_type") or item.get("mimeType")
            if not isinstance(encoded, str) or mime not in {"image/png", "image/jpeg", "image/webp"}:
                continue
            try:
                data = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                continue
            if data:
                return GeneratedImage(data=data, mime_type=mime, model=model,
                                      response_text=response_text if isinstance(response_text, str) else None)
        raise RuntimeError("Gemini returned no supported image output.")

    async def generate(
        self,
        prompt: str,
        *,
        source_image: bytes | None = None,
        source_mime: str | None = None,
        reference_images: list[tuple[bytes, str]] | None = None,
        aspect_ratio: str = "1:1",
    ) -> GeneratedImage:
        if not prompt.strip():
            raise ValueError("An image prompt is required.")
        if aspect_ratio not in {"1:1", "3:2", "2:3", "4:3", "3:4", "16:9", "9:16"}:
            raise ValueError("Unsupported image aspect ratio.")
        payload = {
            "model": self.model,
            "input": self._input(prompt, source_image, source_mime, reference_images),
            "response_format": {
                "type": "image",
                "aspect_ratio": aspect_ratio,
                "image_size": "1K",
            },
        }
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        if self.client is not None:
            response = await self.client.post(self.endpoint, headers=headers, json=payload)
        else:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(self.endpoint, headers=headers, json=payload)
        if response.is_error:
            detail = ""
            try:
                error_payload = response.json()
                error_object = error_payload.get("error", {}) if isinstance(error_payload, dict) else {}
                message = error_object.get("message") if isinstance(error_object, dict) else None
                if isinstance(message, str):
                    detail = message.replace(self.api_key, "[redacted]")[:400]
            except (ValueError, TypeError):
                pass
            suffix = f": {detail}" if detail else ""
            raise RuntimeError(
                f"Gemini image request failed with HTTP {response.status_code}{suffix}"
            )
        return self._extract_image(response.json(), self.model)
