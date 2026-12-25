from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app.web_intelligence.service import WebAccessError, _validate_public_url, search_public_web


def test_rejects_http_urls():
    with pytest.raises(WebAccessError):
        _validate_public_url("http://example.com")


def test_rejects_private_ip_literals():
    with pytest.raises(WebAccessError):
        _validate_public_url("https://127.0.0.1")


def test_rejects_nonstandard_ports():
    with pytest.raises(WebAccessError):
        _validate_public_url("https://example.com:8443")


@pytest.mark.asyncio
async def test_search_requires_provider_configuration():
    with pytest.raises(WebAccessError, match="not configured"):
        await search_public_web("PAMASMMA", None)


@pytest.mark.asyncio
async def test_search_validates_query():
    with pytest.raises(WebAccessError):
        await search_public_web(" ", "test-key")
