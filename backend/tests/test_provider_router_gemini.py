"""Runtime routing tests for configured Gemini, Cloudflare fast paths and safe fallback diagnostics."""
from types import SimpleNamespace

import pytest

import app.intelligence.provider_router as module
from app.config import Settings
from app.intelligence.contracts import Sensitivity, TaskComplexity
from app.intelligence.provider_router import ProviderRouter, ProviderSelection


def test_cloudflare_routine_and_moderate_fast_paths_default_enabled():
    settings = Settings(
        _env_file=None,
        app_env="test",
        persistence_mode="memory",
        secret_key="test_secret_key_64_chars_minimum_for_tests_000000000",
    )
    assert settings.cloudflare_ai_routine_enabled is True
    assert settings.cloudflare_ai_moderate_enabled is True
    assert settings.cloudflare_ai_max_output_tokens == 1536
    assert settings.cloudflare_ai_timeout_seconds == 25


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


def test_configured_gemini_is_selected_for_sensitive_requests_when_cloud_allowed(monkeypatch):
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: SimpleNamespace(
            model_provider="gemini",
            intelligence_cloud_for_sensitive=True,
        ),
    )
    sentinel = object()
    monkeypatch.setattr(ProviderRouter, "_instantiate", staticmethod(lambda name: sentinel))
    selection = ProviderRouter().select(TaskComplexity.STRATEGIC, Sensitivity.SENSITIVE)
    assert selection.name == "gemini"
    assert selection.provider is sentinel


@pytest.mark.asyncio
async def test_gemini_runtime_failure_is_logged_and_never_silently_falls_back(monkeypatch, caplog):
    class BrokenProvider:
        async def generate(self, *_args):
            raise RuntimeError("private-provider-response-and-secret")

    selection = ProviderSelection("gemini", BrokenProvider())
    with pytest.raises(RuntimeError, match="fallback is disabled"):
        await ProviderRouter().generate(
            selection, "system", [{"role": "user", "content": "hello"}], 100
        )
    assert "Configured model provider generation failed" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "private-provider-response-and-secret" not in caplog.text


def test_missing_gemini_key_does_not_silently_select_kernel(monkeypatch):
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: SimpleNamespace(
            model_provider="gemini",
            intelligence_cloud_for_sensitive=False,
        ),
    )

    def fail_init(name):
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    monkeypatch.setattr(ProviderRouter, "_instantiate", staticmethod(fail_init))
    with pytest.raises(RuntimeError, match="fallback is disabled"):
        ProviderRouter().select(TaskComplexity.MODERATE, Sensitivity.STANDARD)


@pytest.mark.asyncio
async def test_successful_gemini_generation_emits_safe_provider_telemetry(monkeypatch, caplog):
    import logging

    caplog.set_level(logging.INFO, logger=module.__name__)

    class WorkingProvider:
        async def generate(self, *_args):
            return "A real provider response."

    selection = ProviderSelection("gemini", WorkingProvider())
    selected, response = await ProviderRouter().generate(
        selection,
        "system prompt must not be logged",
        [{"role": "user", "content": "private test prompt"}],
        100,
    )

    assert selected.name == "gemini"
    assert response == "A real provider response."
    assert "Cognitive provider generation succeeded" in caplog.text
    assert "private test prompt" not in caplog.text
    assert "A real provider response" not in caplog.text


@pytest.mark.asyncio
async def test_cloudflare_generation_uses_bounded_output_budget(monkeypatch):
    class CaptureProvider:
        def __init__(self):
            self.max_tokens = None

        async def generate(self, _prompt, _messages, max_tokens):
            self.max_tokens = max_tokens
            return "Fast response."

    provider = CaptureProvider()
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: SimpleNamespace(
            model_provider="gemini",
            cloudflare_ai_max_output_tokens=768,
        ),
    )
    selection = ProviderSelection("cloudflare-ai", provider)
    selected, response = await ProviderRouter().generate(
        selection,
        "System",
        [{"role": "user", "content": "What is 2 + 2?"}],
        2048,
    )
    assert selected.name == "cloudflare-ai"
    assert response == "Fast response."
    assert provider.max_tokens == 768


@pytest.mark.parametrize(
    ("complexity", "routine_enabled", "moderate_enabled", "expected"),
    [
        (TaskComplexity.ROUTINE, True, False, "cloudflare-ai"),
        (TaskComplexity.MODERATE, False, True, "cloudflare-ai"),
        (TaskComplexity.COMPLEX, True, True, "gemini"),
        (TaskComplexity.STRATEGIC, True, True, "gemini"),
        (TaskComplexity.ROUTINE, False, False, "gemini"),
    ],
)
def test_gemini_task_aware_cloudflare_fast_path_respects_explicit_controls(
    monkeypatch, complexity, routine_enabled, moderate_enabled, expected
):
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: SimpleNamespace(
            model_provider="gemini",
            intelligence_cloud_for_sensitive=False,
            cloudflare_ai_routine_enabled=routine_enabled,
            cloudflare_ai_moderate_enabled=moderate_enabled,
        ),
    )
    instances = {
        "gemini": object(),
        "cloudflare-ai": object(),
    }
    monkeypatch.setattr(
        ProviderRouter,
        "_instantiate",
        staticmethod(lambda name: instances[name]),
    )
    selection = ProviderRouter().select(complexity, Sensitivity.STANDARD)
    assert selection.name == expected


def test_sensitive_requests_never_use_cloudflare_fast_path(monkeypatch):
    monkeypatch.setattr(
        module,
        "get_settings",
        lambda: SimpleNamespace(
            model_provider="gemini",
            intelligence_cloud_for_sensitive=False,
            cloudflare_ai_routine_enabled=True,
            cloudflare_ai_moderate_enabled=True,
        ),
    )
    selection = ProviderRouter().select(TaskComplexity.ROUTINE, Sensitivity.SENSITIVE)
    assert selection.name == "kernel"
