"""Provider fallback must be observable without leaking request or secret data."""
import logging

import pytest

from app.intelligence.contracts import Sensitivity, TaskComplexity
from app.intelligence.provider_router import ProviderRouter, ProviderSelection


class BrokenProvider:
    async def generate(self, system_prompt, messages, max_tokens):
        raise RuntimeError("provider request failed with sensitive payload")


@pytest.mark.asyncio
async def test_remote_provider_failure_is_logged_and_falls_back_safely(caplog):
    router = ProviderRouter()
    selection = ProviderSelection("gemini", BrokenProvider())

    with caplog.at_level(logging.ERROR):
        fallback, response = await router.generate(
            selection,
            "system",
            [{"role": "user", "content": "hello"}],
            100,
        )

    assert fallback.name == "kernel"
    assert response
    assert "Configured intelligence provider failed" in caplog.text
    assert "gemini" in caplog.text
    assert "sensitive payload" not in caplog.text
