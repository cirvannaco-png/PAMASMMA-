"""Task-aware model provider routing with explicit, provider-specific failure policy."""
import logging
from dataclasses import dataclass
from typing import Protocol

from app.config import Settings, get_settings
from app.intelligence.context_compression import compress_provider_context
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


class ProviderRouter:
    def select(
        self,
        complexity: TaskComplexity,
        sensitivity: Sensitivity,
    ) -> ProviderSelection:
        settings = get_settings()
        configured = settings.model_provider.lower()

        if (
            sensitivity == Sensitivity.SENSITIVE
            and not settings.intelligence_cloud_for_sensitive
            and configured not in {"kernel", "local", "ollama"}
        ):
            return ProviderSelection("kernel", KernelProvider())

        # Task-aware routing sends routine/moderate non-sensitive requests to
        # Workers AI by default. Complex/strategic work remains on Gemini.
        # Sensitive requests have already been constrained to the local kernel above.
        if configured == "gemini" and sensitivity != Sensitivity.SENSITIVE:
            use_cloudflare = (
                complexity == TaskComplexity.ROUTINE
                and getattr(settings, "cloudflare_ai_routine_enabled", False)
            ) or (
                complexity == TaskComplexity.MODERATE
                and getattr(settings, "cloudflare_ai_moderate_enabled", False)
            )
            if use_cloudflare:
                try:
                    return ProviderSelection("cloudflare-ai", self._instantiate("cloudflare-ai"))
                except Exception as exc:
                    log.warning(
                        "Cloudflare fast-path initialization failed; retaining Gemini",
                        extra={"provider": "cloudflare-ai", "error_type": type(exc).__name__},
                    )
            candidates = ["gemini", "kernel"]
        elif configured == "hybrid":
            candidates = (
                ["anthropic", "openai-compatible", "kernel"]
                if complexity in {TaskComplexity.COMPLEX, TaskComplexity.STRATEGIC}
                else ["openai-compatible", "kernel"]
            )
        elif configured in {"local", "kernel"}:
            candidates = ["kernel"]
        else:
            candidates = [configured, "kernel"]

        for candidate in candidates:
            try:
                provider = self._instantiate(candidate)
                if candidate == "gemini":
                    from app.intelligence.providers.gemini import GeminiProvider
                    if isinstance(provider, GeminiProvider):
                        provider.thinking_budget = self._thinking_budget_for(
                            complexity,
                            settings,
                        )
                return ProviderSelection(candidate, provider)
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

        return ProviderSelection("kernel", KernelProvider())

    async def generate(
        self,
        selection: ProviderSelection,
        system_prompt: str,
        messages: list[dict],
        max_tokens: int,
    ) -> tuple[ProviderSelection, str]:
        """Compress provider-bound history, then generate with governed failover."""
        compressed_prompt, compressed_messages, stats = compress_provider_context(
            system_prompt,
            messages,
            max_input_tokens=12_000,
        )
        log.info(
            "Provider context compressed",
            extra={
                "provider": selection.name,
                "estimated_input_tokens_before": stats.input_tokens_estimate,
                "estimated_input_tokens_after": stats.output_tokens_estimate,
                "estimated_tokens_saved": stats.estimated_tokens_saved,
                "messages_before": stats.messages_before,
                "messages_after": stats.messages_after,
            },
        )
        try:
            if selection.name == "gemini":
                effective_max_tokens = getattr(
                    selection.provider,
                    "max_output_tokens",
                    max_tokens,
                )
            elif selection.name == "cloudflare-ai":
                effective_max_tokens = min(
                    max_tokens,
                    getattr(get_settings(), "cloudflare_ai_max_output_tokens", max_tokens),
                )
            else:
                effective_max_tokens = max_tokens
            response = await selection.provider.generate(
                compressed_prompt,
                compressed_messages,
                effective_max_tokens,
            )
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
            if selection.name == "cloudflare-ai":
                settings = get_settings()
                if settings.model_provider.lower() == "gemini":
                    try:
                        fallback = ProviderSelection("gemini", self._instantiate("gemini"))
                        response = await fallback.provider.generate(
                            compressed_prompt,
                            compressed_messages,
                            max_tokens,
                        )
                        log.info(
                            "Cloudflare fast-path fallback succeeded",
                            extra={"provider": "gemini", "failed_provider": "cloudflare-ai"},
                        )
                        return fallback, response
                    except Exception as fallback_exc:
                        log.error(
                            "Gemini fallback after Cloudflare failure also failed",
                            extra={"provider": "gemini", "error_type": type(fallback_exc).__name__},
                        )
                fallback = ProviderSelection("kernel", KernelProvider())
                response = await fallback.provider.generate(
                    compressed_prompt, compressed_messages, max_tokens
                )
                return fallback, response
            if selection.name == "gemini":
                settings = get_settings()
                if settings.cloudflare_ai_fallback_enabled:
                    try:
                        fallback = ProviderSelection(
                            "cloudflare-ai",
                            self._instantiate("cloudflare-ai"),
                        )
                        response = await fallback.provider.generate(
                            compressed_prompt,
                            compressed_messages,
                            max_tokens,
                        )
                        log.info(
                            "Cognitive provider fallback succeeded",
                            extra={"provider": "cloudflare-ai", "primary_provider": "gemini"},
                        )
                        return fallback, response
                    except Exception as fallback_exc:
                        log.error(
                            "Cloudflare AI fallback failed; request will fail closed",
                            extra={
                                "provider": "cloudflare-ai",
                                "error_type": type(fallback_exc).__name__,
                            },
                        )
                raise RuntimeError(
                    "Gemini generation failed; Cloudflare fallback is disabled or unavailable."
                ) from exc
            fallback = ProviderSelection("kernel", KernelProvider())
            response = await fallback.provider.generate(
                compressed_prompt,
                compressed_messages,
                max_tokens,
            )
            return fallback, response

    @staticmethod
    def _thinking_budget_for(
        complexity: TaskComplexity | None,
        settings: Settings,
    ) -> int:
        if complexity is None:
            return settings.gemini_thinking_budget_moderate
        budgets = {
            TaskComplexity.ROUTINE: settings.gemini_thinking_budget_routine,
            TaskComplexity.MODERATE: settings.gemini_thinking_budget_moderate,
            TaskComplexity.COMPLEX: settings.gemini_thinking_budget_complex,
            TaskComplexity.STRATEGIC: settings.gemini_thinking_budget_strategic,
        }
        return budgets[complexity]

    @staticmethod
    def _instantiate(name: str) -> Provider:
        if name in {"kernel", "local"}:
            return KernelProvider()
        if name in {"openai-compatible", "ollama"}:
            from app.intelligence.providers.openai_compatible import OpenAICompatibleProvider
            return OpenAICompatibleProvider()
        if name == "anthropic":
            from app.intelligence.providers.anthropic import AnthropicProvider
            return AnthropicProvider()
        if name == "gemini":
            from app.intelligence.providers.gemini import GeminiProvider
            return GeminiProvider()
        if name == "cloudflare-ai":
            from app.intelligence.providers.cloudflare_ai import CloudflareAiProvider
            return CloudflareAiProvider()
        raise ValueError(f"Unsupported provider {name!r}")
