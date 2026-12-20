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
async def test_gemini_rejects_empty_secret_key(monkeypatch):
    import app.intelligence.providers.gemini as module

    class EmptySettings(Settings):
        gemini_api_key = SecretStr("   ")

    monkeypatch.setattr(module, "get_settings", lambda: EmptySettings())
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY is not configured"):
        GeminiProvider()


def test_settings_reject_blank_gemini_key():
    from app.config import Settings as AppSettings

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        AppSettings(
            _env_file=None,
            app_env="test",
            persistence_mode="memory",
            secret_key="s" * 40,
            model_provider="gemini",
            gemini_api_key=SecretStr("   "),
        )



def test_default_gemini_model_uses_current_supported_model():
    from app.config import Settings as AppSettings

    settings = AppSettings(
        _env_file=None,
        app_env="test",
        persistence_mode="memory",
        secret_key="s" * 40,
        model_provider="kernel",
    )

    assert settings.gemini_model == "gemini-3.5-flash-lite"
