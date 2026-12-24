"""Task-aware model provider routing with explicit, provider-specific failure policy."""
import ipaddress
import logging
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse

from app.config import get_settings
from app.intelligence.contracts import Sensitivity, TaskComplexity
from app.intelligence.providers.kernel import KernelProvider

log = logging.getLogger(__name__)


class Provider(Protocol):
    async def generate(
        self,
        system_prompt: str,
        messages: list[dict],
        max_tokens: int,
    ) -> str: ...


@dataclass(frozen=True)
class ProviderSelection:
    name: str
    provider: Provider


def _is_loopback_ollama_endpoint(base_url: str | None) -> bool:
    """Only trust loopback Ollama for sensitive requests when cloud use is disabled."""
    if not base_url:
        return False
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    hostname = parsed.hostname.rstrip(".").lower()
    if hostname == "localhost" or hostname.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


class ProviderRouter:
    def select(
        self,
        complexity: TaskComplexity,
        sensitivity: Sensitivity,
    ) -> ProviderSelection:
        settings = get_settings()
        configured = settings.model_provider.lower()

        local_provider = configured in {"kernel", "local"} or (
            configured == "ollama"
            and _is_loopback_ollama_endpoint(settings.model_api_base_url)
        )
        if (
            sensitivity == Sensitivity.SENSITIVE
            and not settings.intelligence_cloud_for_sensitive
            and not local_provider
        ):
            return ProviderSelection("kernel", KernelProvider())

        if configured == "hybrid":
            candidates = (
                ["anthropic", "openai-compatible", "kernel"]
                if complexity in {
                    TaskComplexity.COMPLEX,
                    TaskComplexity.STRATEGIC,
                }
                else ["openai-compatible", "kernel"]
            )
        elif configured in {"local", "kernel"}:
            candidates = ["kernel"]
        else:
            candidates = [configured, "kernel"]

        for candidate in candidates:
            try:
                return ProviderSelection(
                    candidate,
                    self._instantiate(candidate),
                )
            except Exception as exc:
                log.error(
                    "Configured model provider initialization failed",
                    extra={"provider": candidate, "error_type": type(exc).__name__},
                )
                if candidate == configured == "gemini":
                    raise RuntimeError(
                        "Configured Gemini provider could not initialize; fallback is disabled."
                    ) from exc
                continue

        return ProviderSelection(
            "kernel",
            KernelProvider(),
        )

    async def generate(
        self,
        selection: ProviderSelection,
        system_prompt: str,
        messages: list[dict],
        max_tokens: int,
    ) -> tuple[ProviderSelection, str]:
        """Generate with runtime failover.

        Provider construction and provider availability are different failure
        classes. A configured remote provider can still fail at request time,
        so generation falls back to the deterministic kernel.
        """
        try:
            response = await selection.provider.generate(
                system_prompt,
                messages,
                max_tokens,
            )
            # Safe operational proof only: never log prompts, completions, or credentials.
            log.info(
                "Cognitive provider generation succeeded",
                extra={"provider": selection.name},
            )
            return selection, response
        except Exception as exc:
            if selection.name == "kernel":
                raise
            log.error(
                "Configured model provider generation failed (%s); fallback policy is enforced",
                type(exc).__name__,
                extra={
                    "provider": selection.name,
                    "error_type": type(exc).__name__,
                    "http_status": getattr(getattr(exc, "response", None), "status_code", None),
                    "fallback_provider": "kernel" if selection.name != "gemini" else None,
                },
            )
            if selection.name == "gemini":
                raise RuntimeError(
                    "Gemini generation failed; fallback is disabled for the configured Gemini provider."
                ) from exc
            fallback = ProviderSelection(
                "kernel",
                KernelProvider(),
            )
            response = await fallback.provider.generate(
                system_prompt,
                messages,
                max_tokens,
            )
            return fallback, response

    @staticmethod
    def _instantiate(name: str) -> Provider:
        if name in {"kernel", "local"}:
            return KernelProvider()
        if name in {"openai-compatible", "ollama"}:
            from app.intelligence.providers.openai_compatible import (
                OpenAICompatibleProvider,
            )
            return OpenAICompatibleProvider()
        if name == "anthropic":
            from app.intelligence.providers.anthropic import AnthropicProvider
            return AnthropicProvider()
        if name == "gemini":
            from app.intelligence.providers.gemini import GeminiProvider
            return GeminiProvider()
        raise ValueError(f"Unsupported provider {name!r}")
