"""Cloudflare Workers AI adapter routed through PAMASMMA's AI Gateway."""
from collections.abc import AsyncGenerator

import httpx

from app.config import get_settings


class CloudflareAiProvider:
    """Call Workers AI through the authenticated Cloudflare AI Gateway REST API."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        settings = get_settings()
        if not settings.cloudflare_ai_account_id or not settings.cloudflare_ai_api_token:
            raise RuntimeError(
                "CLOUDFLARE_AI_ACCOUNT_ID and CLOUDFLARE_AI_API_TOKEN are required."
            )
        self.account_id = settings.cloudflare_ai_account_id.strip()
        self.api_token = settings.cloudflare_ai_api_token.get_secret_value()
        self.model = settings.cloudflare_ai_model.strip()
        self.gateway_id = settings.cloudflare_ai_gateway_id.strip()
        if not self.account_id or not self.model or not self.gateway_id:
            raise RuntimeError("Cloudflare AI account, model, and gateway must be non-empty.")
        self.timeout = settings.cloudflare_ai_timeout_seconds
        self._client = client

    @staticmethod
    def _messages(system_prompt: str, messages: list[dict]) -> list[dict[str, str]]:
        result: list[dict[str, str]] = []
        if system_prompt.strip():
            result.append({"role": "system", "content": system_prompt.strip()})
        has_user = False
        for message in messages:
            role = message.get("role")
            content = message.get("content")
            if role not in {"user", "assistant", "model", "system"}:
                continue
            if not isinstance(content, str) or not content.strip():
                continue
            normalized_role = "assistant" if role == "model" else role
            result.append({"role": normalized_role, "content": content.strip()})
            has_user = has_user or normalized_role == "user"
        if not has_user:
            raise ValueError("Cloudflare Workers AI requires at least one non-empty user message.")
        return result

    def _url(self) -> str:
        return f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run"

    async def generate(self, system_prompt: str, messages: list[dict], max_tokens: int) -> str:
        payload = {
            "model": self.model,
            "input": {
                "messages": self._messages(system_prompt, messages),
                "max_tokens": max(1, min(max_tokens, 4096)),
            },
        }
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "cf-aig-gateway-id": self.gateway_id,
            # Keep prompt and response bodies out of gateway logs; retain operational telemetry.
            "cf-aig-collect-log-payload": "false",
        }
        if self._client is not None:
            response = await self._client.post(
                self._url(), headers=headers, json=payload, timeout=self.timeout
            )
            response.raise_for_status()
            data = response.json()
        else:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(self._url(), headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()

        if not isinstance(data, dict) or data.get("success") is False:
            raise RuntimeError("Cloudflare AI Gateway returned an unsuccessful response.")
        result = data.get("result")
        if not isinstance(result, dict):
            raise RuntimeError("Cloudflare AI Gateway returned an invalid response.")
        choices = result.get("choices")
        generated = ""
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            choice = choices[0]
            message = choice.get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                generated = message["content"]
            if not generated and isinstance(choice.get("text"), str):
                generated = choice["text"]
        if not generated and isinstance(result.get("response"), str):
            generated = result["response"]
        if not generated.strip():
            raise RuntimeError("Cloudflare AI Gateway returned no user-facing text content.")

        usage = result.get("usage")
        if isinstance(usage, dict):
            import logging
            logging.getLogger(__name__).info(
                "Cloudflare Workers AI usage",
                extra={
                    "provider": "cloudflare-ai",
                    "model": self.model,
                    "gateway": self.gateway_id,
                    "neurons": usage.get("neurons"),
                    "total_tokens": usage.get("total_tokens"),
                },
            )
        return generated.strip()

    async def stream(
        self,
        system_prompt: str,
        messages: list[dict],
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        # The cognitive engine verifies the complete response before emitting it.
        yield await self.generate(system_prompt, messages, max_tokens)
