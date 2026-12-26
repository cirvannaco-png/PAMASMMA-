from unittest.mock import patch

import pytest

from app.intelligence.engine import CognitiveEngine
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


def test_rejects_hostname_resolving_to_private_address():
    private_result = [(None, None, None, None, ("10.0.0.5", 443))]
    with patch("app.web_intelligence.service.socket.getaddrinfo", return_value=private_result):
        with pytest.raises(WebAccessError, match="non-public"):
            _validate_public_url("https://example.com")


@pytest.mark.asyncio
async def test_search_requires_provider_configuration():
    with pytest.raises(WebAccessError, match="not configured"):
        await search_public_web("PAMASMMA", None)


@pytest.mark.asyncio
async def test_search_validates_query():
    with pytest.raises(WebAccessError):
        await search_public_web(" ", "test-key")



def test_jarvis_web_research_trigger_is_explicit():
    assert CognitiveEngine._requires_web_research("Search the internet for current AI news")
    assert CognitiveEngine._requires_web_research("What is the latest update?")
    assert not CognitiveEngine._requires_web_research("Explain how a database index works")
