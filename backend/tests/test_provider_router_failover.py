"""Provider failure policy must be observable without leaking request or secret data."""
import logging

import pytest

from app.intelligence.provider_router import ProviderGenerationError, ProviderRouter, ProviderSelection


class BrokenProvider:
    async def generate(self, system_prompt, messages, max_tokens):
        raise RuntimeError("provider request failed with sensitive payload")


@pytest.mark.asyncio
async def test_gemini_runtime_failure_is_logged_and_fails_closed(caplog):
    router = ProviderRouter()
    selection = ProviderSelection("gemini", BrokenProvider())

    with caplog.at_level(logging.ERROR):
        with pytest.raises(RuntimeError, match="Gemini generation failed"):
            await router.generate(
                selection,
                "system",
                [{"role": "user", "content": "hello"}],
                100,
            )

    assert "fallback policy is enforced" in caplog.text
    assert any(getattr(record, "provider", None) == "gemini" for record in caplog.records)
    assert "sensitive payload" not in caplog.text


@pytest.mark.asyncio
async def test_non_gemini_remote_provider_failure_keeps_deterministic_fallback():
    router = ProviderRouter()
    selection = ProviderSelection("openai-compatible", BrokenProvider())

    fallback, response = await router.generate(
        selection,
        "system",
        [{"role": "user", "content": "hello"}],
        100,
    )

    assert fallback.name == "kernel"
    assert response
