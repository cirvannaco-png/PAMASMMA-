from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.image_studio.router import MAX_ASSET_BYTES, _image_mime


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
