from __future__ import annotations

import base64
import json
import uuid
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import SecretStr

import app.image_studio.router as image_router
from app.image_studio.gemini_provider import GeminiImageProvider
from app.image_studio.router import MAX_ASSET_BYTES, _image_mime, _validate_image_payload


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (b"\x89PNG\r\n\x1a\n" + b"payload", "image/png"),
        (b"\xff\xd8\xff" + b"payload", "image/jpeg"),
        (b"GIF89a" + b"payload", "image/gif"),
        (b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"payload", "image/webp"),
    ],
)
def test_image_asset_mime_is_detected_from_file_signature(payload, expected):
    assert _image_mime(payload) == expected


def test_svg_and_unknown_payloads_are_rejected():
    with pytest.raises(HTTPException) as exc:
        _image_mime(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>")
    assert exc.value.status_code == 415


def test_asset_limit_is_bounded_for_postgres_storage():
    assert MAX_ASSET_BYTES == 8 * 1024 * 1024

def test_image_payload_is_decoded_before_storage():
    buffer = BytesIO()
    Image.new("RGB", (2, 2), "white").save(buffer, format="PNG")
    _validate_image_payload(buffer.getvalue(), "image/png")


def test_image_payload_rejects_signature_only_fake():
    with pytest.raises(HTTPException) as exc:
        _validate_image_payload(b"\\x89PNG\\r\\n\\x1a\\nnot-an-image", "image/png")
    assert exc.value.status_code == 415



@pytest.mark.asyncio
async def test_gemini_image_provider_sends_server_key_and_extracts_image(monkeypatch):
    monkeypatch.setattr(
        "app.image_studio.gemini_provider.get_settings",
        lambda: SimpleNamespace(
            gemini_api_key=SecretStr("test-key"),
            gemini_image_model="gemini-3.1-flash-lite-image",
            gemini_image_timeout_seconds=30,
        ),
    )
    image_data = b"fake-image-bytes"
    encoded = base64.b64encode(image_data).decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "test-key"
        body = json.loads(request.content)
        assert body["model"] == "gemini-3.1-flash-lite-image"
        assert body["input"][0]["type"] == "text"
        return httpx.Response(200, json={
            "steps": [{"content": [{"type": "image", "mime_type": "image/png", "data": encoded}]}]
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = GeminiImageProvider(client)
        result = await provider.generate("A clean product photo.")
    assert result.data == image_data
    assert result.mime_type == "image/png"


@pytest.mark.asyncio
async def test_gemini_image_provider_reports_safe_provider_error(monkeypatch):
    monkeypatch.setattr(
        "app.image_studio.gemini_provider.get_settings",
        lambda: SimpleNamespace(
            gemini_api_key=SecretStr("test-key"),
            gemini_image_model="gemini-3.1-flash-lite-image",
            gemini_image_timeout_seconds=30,
        ),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"message": "Image generation is not enabled for this project."}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = GeminiImageProvider(client)
        with pytest.raises(RuntimeError, match="HTTP 403.*not enabled"):
            await provider.generate("A clean product photo.")


@pytest.mark.asyncio
async def test_gemini_image_provider_sends_source_image_for_edit(monkeypatch):
    monkeypatch.setattr(
        "app.image_studio.gemini_provider.get_settings",
        lambda: SimpleNamespace(
            gemini_api_key=SecretStr("test-key"),
            gemini_image_model="gemini-3.1-flash-lite-image",
            gemini_image_timeout_seconds=30,
        ),
    )
    encoded = base64.b64encode(b"output").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["input"][0]["type"] == "image"
        assert body["input"][0]["mime_type"] == "image/png"
        assert base64.b64decode(body["input"][0]["data"]) == b"source"
        return httpx.Response(200, json={
            "output_image": {"data": encoded, "mime_type": "image/png"}
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = GeminiImageProvider(client)
        result = await provider.generate(
            "Remove the background.", source_image=b"source", source_mime="image/png"
        )
    assert result.data == b"output"


@pytest.mark.asyncio
async def test_image_asset_storage_prefers_r2_when_configured(monkeypatch):
    class FakeR2:
        enabled = True

        async def upload(self, **kwargs):
            assert kwargs["user_id"] == "user-123"
            assert kwargs["filename"] == "image.png"
            assert kwargs["data"] == b"image-bytes"
            assert kwargs["content_type"] == "image/png"
            return SimpleNamespace(key="pamasmma/test/users/hash/asset/image.png")

    monkeypatch.setattr(image_router, "R2ObjectStorage", lambda settings: FakeR2())
    content, object_key = await image_router._store_asset_data(
        user_id="user-123",
        asset_id=uuid.uuid4(),
        filename="image.png",
        mime="image/png",
        data=b"image-bytes",
    )

    assert content is None
    assert object_key == "pamasmma/test/users/hash/asset/image.png"


@pytest.mark.asyncio
async def test_image_asset_storage_falls_back_to_database_without_r2(monkeypatch):
    class FakeR2:
        enabled = False

    monkeypatch.setattr(image_router, "R2ObjectStorage", lambda settings: FakeR2())
    content, object_key = await image_router._store_asset_data(
        user_id="user-123",
        asset_id=__import__("uuid").uuid4(),
        filename="image.png",
        mime="image/png",
        data=b"image-bytes",
    )

    assert content == b"image-bytes"
    assert object_key is None
