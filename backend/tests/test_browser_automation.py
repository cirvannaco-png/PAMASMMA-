from unittest.mock import patch

import pytest
from pydantic import SecretStr

from app.browser_automation.service import BrowserAccessError, _validate_domain, run_browser_task


def test_rejects_local_browser_domains():
    with pytest.raises(BrowserAccessError):
        _validate_domain("localhost")


def test_rejects_ip_literal_browser_domains():
    with pytest.raises(BrowserAccessError):
        _validate_domain("127.0.0.1")


@pytest.mark.asyncio
async def test_browser_requires_worker_configuration():
    with patch("app.browser_automation.service.get_settings") as get_settings:
        settings = get_settings.return_value
        settings.browser_worker_url = None
        settings.browser_worker_token = None
        with pytest.raises(BrowserAccessError, match="not configured"):
            await run_browser_task("https://example.com")


@pytest.mark.asyncio
async def test_browser_rejects_unsupported_mutating_actions():
    with (
        patch("app.browser_automation.service.get_settings") as get_settings,
        patch("app.browser_automation.service._validate_public_url", return_value="https://example.com/"),
    ):
        settings = get_settings.return_value
        settings.browser_worker_url = "https://browser.example.workers.dev"
        settings.browser_worker_token = SecretStr("test-secret")
        with pytest.raises(BrowserAccessError, match="read-only"):
            await run_browser_task("https://example.com", steps=[{"type": "submit_form"}])


def test_browser_intent_accepts_natural_language_link_inspection():
    from app.intelligence.engine import CognitiveEngine

    assert CognitiveEngine._requires_browser("Browse https://example.com")
    assert CognitiveEngine._requires_browser(
        "Go through the README https://github.com/cirvannaco-png/Cirvanna-demo"
    )
    assert CognitiveEngine._requires_browser(
        "Please inspect this repository https://github.com/example/project"
    )
    assert CognitiveEngine._requires_browser(
        "Summarize this webpage: https://example.com/article"
    )
    assert not CognitiveEngine._requires_browser("Browse the internet for AI news")
    assert not CognitiveEngine._requires_browser("Here is a link https://example.com")
    assert CognitiveEngine._browser_url("Open https://example.com/path.") == "https://example.com/path"
