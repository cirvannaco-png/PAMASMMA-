"""Provider failure policy must be observable without leaking request or secret data."""
import logging
from types import SimpleNamespace

import pytest

from app.intelligence.provider_router import ProviderRouter, ProviderSelection
from app.intelligence.contracts import TaskComplexity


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


@pytest.mark.parametrize(
    ("complexity", "expected"),
    [
        (TaskComplexity.ROUTINE, 512),
        (TaskComplexity.MODERATE, 1024),
        (TaskComplexity.COMPLEX, 3072),
        (TaskComplexity.STRATEGIC, 6144),
    ],
)
def test_gemini_thinking_budget_scales_with_task_complexity(complexity, expected):
    settings = SimpleNamespace(
        gemini_thinking_budget_routine=512,
        gemini_thinking_budget_moderate=1024,
        gemini_thinking_budget_complex=3072,
        gemini_thinking_budget_strategic=6144,
    )
    assert ProviderRouter._thinking_budget_for(complexity, settings) == expected
