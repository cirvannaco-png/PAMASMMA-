"""Contract tests for the Gemini API provider adapter."""
import json

import httpx
import pytest
from pydantic import SecretStr

from app.intelligence.providers.gemini import GeminiProvider


class Settings:
    gemini_api_key = SecretStr("test-gemini-key")
    gemini_model = "gemini-test-model"
    gemini_timeout_seconds = 7
    gemini_max_output_tokens = 8192
    gemini_thinking_budget_moderate = 1024
    gemini_thinking_level = "high"


@pytest.mark.asyncio
async def test_gemini_generate_maps_messages_and_uses_secret_header(monkeypatch):
    import app.intelligence.providers.gemini as module

    monkeypatch.setattr(module, "get_settings", lambda: Settings())
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "candidates": [{
                    "content": {
                        "parts": [{"text": "A precise answer."}, {"text": " Next step."}]
                    }
                }]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = GeminiProvider(client=client)
        result = await provider.generate(
            "You are a careful assistant.",
            [
                {"role": "user", "content": "Assess this plan."},
                {"role": "assistant", "content": "I will inspect it."},
            ],
            500,
        )

    assert result == "A precise answer. Next step."
    assert seen["url"].endswith("/models/gemini-test-model:generateContent")
    assert seen["key"] == "test-gemini-key"
    assert seen["payload"]["systemInstruction"]["parts"][0]["text"] == "You are a careful assistant."
    assert seen["payload"]["contents"] == [
        {"role": "user", "parts": [{"text": "Assess this plan."}]},
        {"role": "model", "parts": [{"text": "I will inspect it."}]},
    ]
    assert seen["payload"]["generationConfig"]["maxOutputTokens"] == 500


@pytest.mark.asyncio
async def test_gemini_retries_transient_service_unavailable(monkeypatch):
    import app.intelligence.providers.gemini as module

    monkeypatch.setattr(module, "get_settings", lambda: Settings())
    calls = {"count": 0}

    async def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503, json={"error": {"message": "temporarily unavailable"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Recovered."}]}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = GeminiProvider(client=client)
        result = await provider.generate("System", [{"role": "user", "content": "Hello"}], 100)

    assert result == "Recovered."
    assert calls["count"] == 2


def test_gemini_normalizes_resource_style_model_setting(monkeypatch):
    import app.intelligence.providers.gemini as module

    class ResourceStyleSettings(Settings):
        gemini_model = " models/gemini-2.5-flash "

    monkeypatch.setattr(module, "get_settings", lambda: ResourceStyleSettings())
    assert GeminiProvider().model == "gemini-2.5-flash"


@pytest.mark.asyncio
async def test_gemini_rejects_empty_conversation(monkeypatch):
    import app.intelligence.providers.gemini as module

    monkeypatch.setattr(module, "get_settings", lambda: Settings())
    provider = GeminiProvider()
    with pytest.raises(ValueError, match="at least one"):
        await provider.generate("System", [], 100)


@pytest.mark.asyncio
async def test_gemini_rejects_empty_provider_response(monkeypatch):
    import app.intelligence.providers.gemini as module

    monkeypatch.setattr(module, "get_settings", lambda: Settings())

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = GeminiProvider(client=client)
        with pytest.raises(RuntimeError, match="no candidate"):
            await provider.generate("System", [{"role": "user", "content": "Hi"}], 100)


@pytest.mark.asyncio
async def test_gemini_25_uses_configured_thinking_budget(monkeypatch):
    import app.intelligence.providers.gemini as module

    class ThinkingSettings(Settings):
        gemini_model = "gemini-2.5-flash"

    monkeypatch.setattr(module, "get_settings", lambda: ThinkingSettings())
    provider = GeminiProvider(thinking_budget=3072)
    payload = provider._payload("System", [{"role": "user", "content": "Reason carefully."}], 8192)

    assert payload["generationConfig"]["maxOutputTokens"] == 8192
    assert payload["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 3072}


def test_gemini_3_uses_high_thinking_level(monkeypatch):
    import app.intelligence.providers.gemini as module

    class ThinkingSettings(Settings):
        gemini_model = "gemini-3.1-pro-preview"

    monkeypatch.setattr(module, "get_settings", lambda: ThinkingSettings())
    provider = GeminiProvider()
    payload = provider._payload("System", [{"role": "user", "content": "Reason carefully."}], 8192)

    assert payload["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "high"}
