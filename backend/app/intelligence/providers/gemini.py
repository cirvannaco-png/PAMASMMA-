"""Google Gemini API adapter using the provider-neutral PAMASMMA contract."""
import asyncio
import logging
from collections.abc import AsyncGenerator

import httpx

from app.config import get_settings
from app.intelligence.providers.http_client import get_provider_http_client

log = logging.getLogger(__name__)


class GeminiProvider:
    """Gemini generateContent adapter; API keys are sent only in a header."""

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        thinking_budget: int | None = None,
    ) -> None:
        settings = get_settings()
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        self.api_key = settings.gemini_api_key.get_secret_value()
        configured_model = settings.gemini_model.strip()
        self.model = configured_model.removeprefix("models/").strip("/")
        if not self.model:
            raise RuntimeError("GEMINI_MODEL must name a supported Gemini model.")
        self.timeout = settings.gemini_timeout_seconds
        self.max_output_tokens = settings.gemini_max_output_tokens
        self.thinking_budget = (
            settings.gemini_thinking_budget_moderate
            if thinking_budget is None
            else thinking_budget
        )
        self.thinking_level = settings.gemini_thinking_level
        self._client: httpx.AsyncClient = (
            client if client is not None else get_provider_http_client()
        )

    def _payload(self, system_prompt: str, messages: list[dict], max_tokens: int) -> dict:
        contents = []
        for message in messages:
            role = message.get("role")
            if role not in {"user", "assistant", "model"}:
                continue
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                continue
            contents.append({
                "role": "model" if role in {"assistant", "model"} else "user",
                "parts": [{"text": content}],
            })
        if not contents:
            raise ValueError("Gemini requires at least one non-empty user message.")
        generation_config: dict[str, object] = {
            "maxOutputTokens": max(1, min(max_tokens, 8192)),
        }
        if self.model.startswith("gemini-2.5"):
            generation_config["thinkingConfig"] = {
                "thinkingBudget": self.thinking_budget,
            }
        elif self.model.startswith("gemini-3"):
            generation_config["thinkingConfig"] = {
                "thinkingLevel": self.thinking_level,
            }
        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": generation_config,
        }
        if system_prompt.strip():
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        return payload

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        payload: dict,
        timeout: float | None = None,
    ) -> httpx.Response:
        transient_statuses = {429, 500, 502, 503, 504}
        for attempt in range(3):
            try:
                response = await client.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=timeout,
                )
                response.raise_for_status()
                return response
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                if status_code not in transient_statuses or attempt == 2:
                    raise
                retry_after = exc.response.headers.get("retry-after")
                try:
                    delay = min(max(float(retry_after), 0.25), 2.0) if retry_after else 0.6 * (2 ** attempt)
                except ValueError:
                    delay = 0.6 * (2 ** attempt)
                log.warning(
                    "Gemini returned a transient HTTP status; retrying",
                    extra={"http_status": status_code, "attempt": attempt + 1},
                )
                await asyncio.sleep(delay)
        raise RuntimeError("Gemini retry loop ended unexpectedly.")

    async def generate(self, system_prompt: str, messages: list[dict], max_tokens: int) -> str:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        headers = {"x-goog-api-key": self.api_key}
        payload = self._payload(system_prompt, messages, max_tokens)
        response = await self._post_with_retry(
            self._client,
            url,
            headers,
            payload,
            timeout=self.timeout,
        )
        data = response.json()

        usage = data.get("usageMetadata")
        if isinstance(usage, dict):
            log.info(
                "Gemini provider usage",
                extra={
                    "prompt_token_count": usage.get("promptTokenCount"),
                    "candidates_token_count": usage.get("candidatesTokenCount"),
                    "total_token_count": usage.get("totalTokenCount"),
                    "cached_content_token_count": usage.get("cachedContentTokenCount"),
                },
            )

        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini returned no candidate response.")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(
            part.get("text", "")
            for part in parts
            if isinstance(part.get("text"), str)
        ).strip()
        if not text:
            raise RuntimeError("Gemini returned an empty text response.")
        return text

    async def stream(
        self,
        system_prompt: str,
        messages: list[dict],
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        # The cognitive engine verifies the complete response before emitting it.
        yield await self.generate(system_prompt, messages, max_tokens)





