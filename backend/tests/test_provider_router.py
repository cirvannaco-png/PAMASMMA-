"""Provider routing must honor explicit production model configuration."""
import pytest

import app.intelligence.provider_router as module
from app.intelligence.contracts import Sensitivity, TaskComplexity
from app.intelligence.provider_router import (
    ProviderGenerationError,
    ProviderRouter,
    ProviderSelection,
)


class FakeProvider:
    def __init__(self, result="A real model response.", error=None):
        self.result = result
        self.error = error

    async def generate(self, system_prompt, messages, max_tokens):
        if self.error:
            raise self.error
        return self.result


def test_explicit_gemini_selection_does_not_silently_choose_kernel(monkeypatch):
    provider = FakeProvider()
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: type("Settings", (), {
            "model_provider": "gemini",
            "intelligence_cloud_for_sensitive": False,
        })(),
    )
    monkeypatch.setattr(ProviderRouter, "_instantiate", staticmethod(lambda name: provider))

    selection = ProviderRouter().select(TaskComplexity.ROUTINE, Sensitivity.LOW)

    assert selection.name == "gemini"
    assert selection.provider is provider


def test_explicit_provider_initialization_failure_is_visible(monkeypatch):
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: type("Settings", (), {
            "model_provider": "gemini",
            "intelligence_cloud_for_sensitive": False,
        })(),
    )

    def fail(name):
        raise RuntimeError("Gemini key is missing")

    monkeypatch.setattr(ProviderRouter, "_instantiate", staticmethod(fail))

    with pytest.raises(RuntimeError, match="Gemini key is missing"):
        ProviderRouter().select(TaskComplexity.ROUTINE, Sensitivity.LOW)


@pytest.mark.asyncio
async def test_remote_provider_runtime_failure_is_not_replaced_by_kernel():
    selection = ProviderSelection("gemini", FakeProvider(error=TimeoutError()))

    with pytest.raises(ProviderGenerationError, match="no deterministic fallback"):
        await ProviderRouter().generate(selection, "system", [{"role": "user", "content": "Hi"}], 128)


@pytest.mark.asyncio
async def test_successful_remote_provider_is_returned_unchanged():
    selection = ProviderSelection("gemini", FakeProvider("  Hello from Gemini.  "))

    actual_selection, response = await ProviderRouter().generate(
        selection,
        "system",
        [{"role": "user", "content": "Hi"}],
        128,
    )

    assert actual_selection is selection
    assert response == "Hello from Gemini."


@pytest.mark.asyncio
async def test_empty_remote_response_is_rejected():
    selection = ProviderSelection("gemini", FakeProvider("  "))

    with pytest.raises(ProviderGenerationError, match="empty response"):
        await ProviderRouter().generate(selection, "system", [{"role": "user", "content": "Hi"}], 128)
