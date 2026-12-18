from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image
from fastapi import HTTPException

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
