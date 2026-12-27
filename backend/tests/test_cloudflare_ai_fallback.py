"""Tests for Gemini-to-Cloudflare opt-in fallback routing."""
from types import SimpleNamespace

import pytest

import app.intelligence.provider_router as router_module
from app.intelligence.provider_router import ProviderRouter, ProviderSelection


class BrokenGemini:
    async def generate(self, *_args):
        raise RuntimeError("Gemini upstream unavailable")


class CloudflareStub:
    async def generate(self, *_args):
        return "Cloudflare fallback response"


@pytest.mark.asyncio
async def test_gemini_failure_uses_cloudflare_only_when_explicitly_enabled(monkeypatch):
    monkeypatch.setattr(
        router_module,
        "get_settings",
        lambda: SimpleNamespace(cloudflare_ai_fallback_enabled=True),
    )
    monkeypatch.setattr(
        ProviderRouter,
        "_instantiate",
        staticmethod(lambda name: CloudflareStub() if name == "cloudflare-ai" else None),
    )

    selected, response = await ProviderRouter().generate(
        ProviderSelection("gemini", BrokenGemini()),
        "system",
        [{"role": "user", "content": "hello"}],
        128,
    )

    assert selected.name == "cloudflare-ai"
    assert response == "Cloudflare fallback response"


@pytest.mark.asyncio
async def test_gemini_failure_remains_fail_closed_when_cloudflare_is_disabled(monkeypatch):
    monkeypatch.setattr(
        router_module,
        "get_settings",
        lambda: SimpleNamespace(cloudflare_ai_fallback_enabled=False),
    )

    with pytest.raises(RuntimeError, match="Cloudflare fallback is disabled or unavailable"):
        await ProviderRouter().generate(
            ProviderSelection("gemini", BrokenGemini()),
            "system",
            [{"role": "user", "content": "hello"}],
            128,
        )
