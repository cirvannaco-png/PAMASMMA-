"""Runtime routing tests for configured Gemini and safe fallback diagnostics."""
from types import SimpleNamespace

import pytest

import app.intelligence.provider_router as module
from app.intelligence.contracts import Sensitivity, TaskComplexity
from app.intelligence.provider_router import ProviderRouter, ProviderSelection


def test_configured_gemini_is_selected(monkeypatch):
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: SimpleNamespace(
            model_provider="gemini",
            intelligence_cloud_for_sensitive=False,
        ),
    )
    sentinel = object()
    monkeypatch.setattr(ProviderRouter, "_instantiate", staticmethod(lambda name: sentinel))
    selection = ProviderRouter().select(TaskComplexity.MODERATE, Sensitivity.STANDARD)
    assert selection.name == "gemini"
    assert selection.provider is sentinel


@pytest.mark.asyncio
async def test_gemini_runtime_failure_is_logged_without_secret_or_body(monkeypatch, caplog):
    class BrokenProvider:
        async def generate(self, *_args):
            raise RuntimeError("private-provider-response-and-secret")

    class SafeKernel:
        async def generate(self, *_args):
            return "deterministic fallback"

    monkeypatch.setattr(module, "KernelProvider", SafeKernel)
    selection = ProviderSelection("gemini", BrokenProvider())
    selected, response = await ProviderRouter().generate(
        selection, "system", [{"role": "user", "content": "hello"}], 100
    )
    assert selected.name == "kernel"
    assert response == "deterministic fallback"
    assert "Configured model provider generation failed" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "private-provider-response-and-secret" not in caplog.text
