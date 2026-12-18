"""Explicit model-provider routing with fail-closed remote generation."""
from dataclasses import dataclass
from typing import Protocol

from app.config import get_settings
from app.intelligence.contracts import Sensitivity, TaskComplexity
from app.intelligence.providers.kernel import KernelProvider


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


class ProviderGenerationError(RuntimeError):
    """A configured model provider failed; do not disguise it as AI output."""


class ProviderRouter:
    def select(
        self,
        complexity: TaskComplexity,
        sensitivity: Sensitivity,
    ) -> ProviderSelection:
        settings = get_settings()
        configured = settings.model_provider.strip().lower()

        # Sensitive data remains local unless cloud processing is explicitly allowed.
        if (
            sensitivity == Sensitivity.SENSITIVE
            and not settings.intelligence_cloud_for_sensitive
            and configured not in {"kernel", "local", "ollama"}
        ):
            return ProviderSelection("kernel", KernelProvider())

        if configured == "hybrid":
            candidates = (
                ["anthropic", "openai-compatible", "kernel"]
                if complexity in {TaskComplexity.COMPLEX, TaskComplexity.STRATEGIC}
                else ["openai-compatible", "kernel"]
            )
            errors: list[str] = []
            for candidate in candidates:
                try:
                    return ProviderSelection(candidate, self._instantiate(candidate))
                except Exception as exc:
                    errors.append(f"{candidate}: {type(exc).__name__}")
            raise RuntimeError(
                "No configured hybrid model provider could be initialized ("
                + ", ".join(errors)
                + ")."
            )

        # Explicit configuration is authoritative. Missing credentials or an
        # unsupported provider must fail visibly rather than silently selecting
        # the deterministic kernel.
        return ProviderSelection(configured, self._instantiate(configured))

    async def generate(
        self,
        selection: ProviderSelection,
        system_prompt: str,
        messages: list[dict],
        max_tokens: int,
    ) -> tuple[ProviderSelection, str]:
        try:
            response = await selection.provider.generate(
                system_prompt,
                messages,
                max_tokens,
            )
        except Exception as exc:
            if selection.name in {"kernel", "local"}:
                raise
            raise ProviderGenerationError(
                f"{selection.name} model provider failed ({type(exc).__name__}); "
                "no deterministic fallback was substituted."
            ) from exc

        if not isinstance(response, str) or not response.strip():
            raise ProviderGenerationError(
                f"{selection.name} model provider returned an empty response."
            )
        return selection, response.strip()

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
        raise ValueError(f"Unsupported MODEL_PROVIDER {name!r}.")
