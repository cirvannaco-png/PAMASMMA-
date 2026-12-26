"""Google Gemini API adapter using the provider-neutral PAMASMMA contract."""
from collections.abc import AsyncGenerator

import httpx\nimport logging

from app.config import get_settings


log = logging.getLogger(__name__)\n\n\nclass GeminiProvider:
    """Gemini generateContent adapter; API keys are sent only in a header."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        settings = get_settings()
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        self.api_key = settings.gemini_api_key.get_secret_value()
        configured_model = settings.gemini_model.strip()
        self.model = configured_model.removeprefix("models/").strip("/")
        if not self.model:
            raise RuntimeError("GEMINI_MODEL must name a supported Gemini model.")
        self.timeout = settings.gemini_timeout_seconds
        self._client = client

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
        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": {"maxOutputTokens": max(1, min(max_tokens, 8192))},
        }
        if system_prompt.strip():
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        return payload

    async def generate(self, system_prompt: str, messages: list[dict], max_tokens: int) -> str:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        headers = {"x-goog-api-key": self.api_key}
        payload = self._payload(system_prompt, messages, max_tokens)
        if self._client is not None:
            response = await self._client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
        else:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()

        usage = data.get("usageMetadata")\n        if isinstance(usage, dict):\n            log.info(\n                "Gemini provider usage",\n                extra={\n                    "prompt_token_count": usage.get("promptTokenCount"),\n                    "candidates_token_count": usage.get("candidatesTokenCount"),\n                    "total_token_count": usage.get("totalTokenCount"),\n                    "cached_content_token_count": usage.get("cachedContentTokenCount"),\n                },\n            )\n\n        candidates = data.get("candidates") or []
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
