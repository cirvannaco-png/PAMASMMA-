"""Contract tests for the optional Ollama-compatible local model provider."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.intelligence.providers.openai_compatible import OpenAICompatibleProvider


class OllamaSettings:
    model_api_base_url = "http://127.0.0.1:11434/v1"
    model_api_key = None
    model_name = "llama3.2:3b"


@pytest.mark.asyncio
async def test_ollama_provider_uses_local_openai_compatible_endpoint(monkeypatch):
    import app.intelligence.providers.openai_compatible as module

    captured = {}
    create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="Local response"))]
        )
    )
    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )

    def fake_openai(**kwargs):
        captured.update(kwargs)
        return fake_client

    monkeypatch.setattr(module, "get_settings", lambda: OllamaSettings())
    monkeypatch.setattr(module, "AsyncOpenAI", fake_openai)

    provider = OpenAICompatibleProvider()
    result = await provider.generate(
        "You are PAMASMMA.",
        [{"role": "user", "content": "Test local inference."}],
        128,
    )

    assert captured == {
        "api_key": "local",
        "base_url": "http://127.0.0.1:11434/v1/",
    }
    assert provider.model == "llama3.2:3b"
    assert result == "Local response"
    assert create.await_args.kwargs["model"] == "llama3.2:3b"
    assert create.await_args.kwargs["max_tokens"] == 128


def test_ollama_provider_requires_an_explicit_endpoint(monkeypatch):
    import app.intelligence.providers.openai_compatible as module

    class MissingEndpointSettings:
        model_api_base_url = None
        model_api_key = None
        model_name = "llama3.2:3b"

    monkeypatch.setattr(module, "get_settings", lambda: MissingEndpointSettings())
    with pytest.raises(RuntimeError, match="MODEL_API_BASE_URL"):
        OpenAICompatibleProvider()


def test_sensitive_requests_use_only_loopback_ollama(monkeypatch):
    import app.intelligence.provider_router as router_module
    from app.intelligence.contracts import Sensitivity, TaskComplexity
    from app.intelligence.provider_router import ProviderRouter

    class RemoteOllamaSettings:
        model_provider = "ollama"
        model_api_base_url = "https://ollama.com/v1"
        intelligence_cloud_for_sensitive = False

    monkeypatch.setattr(router_module, "get_settings", lambda: RemoteOllamaSettings())
    selection = ProviderRouter().select(TaskComplexity.ROUTINE, Sensitivity.SENSITIVE)
    assert selection.name == "kernel"


def test_sensitive_requests_can_use_loopback_ollama(monkeypatch):
    import app.intelligence.provider_router as router_module
    from app.intelligence.contracts import Sensitivity, TaskComplexity
    from app.intelligence.provider_router import ProviderRouter

    class LocalOllamaSettings:
        model_provider = "ollama"
        model_api_base_url = "http://127.0.0.1:11434/v1"
        intelligence_cloud_for_sensitive = False

    monkeypatch.setattr(router_module, "get_settings", lambda: LocalOllamaSettings())
    monkeypatch.setattr(ProviderRouter, "_instantiate", staticmethod(lambda name: object()))
    selection = ProviderRouter().select(TaskComplexity.ROUTINE, Sensitivity.SENSITIVE)
    assert selection.name == "ollama"
