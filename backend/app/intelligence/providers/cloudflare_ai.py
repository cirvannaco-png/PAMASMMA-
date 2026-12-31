"""Cloudflare Workers AI adapter routed through PAMASMMA's AI Gateway."""
from collections.abc import AsyncGenerator

import httpx

from app.config import get_settings
from app.intelligence.providers.http_client import get_provider_http_client


class CloudflareAiProvider:
    """Call Workers AI through the authenticated Cloudflare AI Gateway REST API."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        settings = get_settings()
        worker_url = getattr(settings, "browser_worker_url", None)
        worker_secret = getattr(settings, "browser_worker_token", None)
        self.worker_url: str | None = worker_url.rstrip("/") if isinstance(worker_url, str) else None
        self.worker_token: str | None = worker_secret.get_secret_value() if worker_secret else None
        self.account_id = settings.cloudflare_ai_account_id.strip() if settings.cloudflare_ai_account_id else None
        self.api_token = settings.cloudflare_ai_api_token.get_secret_value() if settings.cloudflare_ai_api_token else None
        self.model = settings.cloudflare_ai_model.strip()
        self.gateway_id = settings.cloudflare_ai_gateway_id.strip()
        if not self.model or not self.gateway_id or not (
            (self.worker_url and self.worker_token) or (self.account_id and self.api_token)
        ):
            raise RuntimeError("Cloudflare AI requires the authenticated edge worker or direct Gateway credentials.")
        self.timeout = settings.cloudflare_ai_timeout_seconds
        self._client = client or get_provider_http_client()

    @staticmethod
    def _messages(system_prompt: str, messages: list[dict]) -> list[dict[str, str]]:
        result: list[dict[str, str]] = []
        if system_prompt.strip():
            result.append({"role": "system", "content": system_prompt.strip()})
        has_user = False
        for message in messages:
            role_value: object = message.get("role")
            content_value: object = message.get("content")
            if not isinstance(role_value, str) or role_value not in {"user", "assistant", "model", "system"}:
                continue
            if not isinstance(content_value, str) or not content_value.strip():
                continue
            normalized_role = "assistant" if role_value == "model" else role_value
            result.append({"role": normalized_role, "content": content_value.strip()})
            has_user = has_user or normalized_role == "user"
        if not has_user:
            raise ValueError("Cloudflare Workers AI requires at least one non-empty user message.")
        return result

    def _url(self) -> str:
        if self.worker_url and self.worker_token:
            return self.worker_url + "/v1/infer"
        return f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run"

    async def generate(self, system_prompt: str, messages: list[dict], max_tokens: int) -> str:
        use_worker = bool(self.worker_url and self.worker_token)
        normalized_messages = self._messages(system_prompt, messages)
        payload = (
            {
                "model": self.model,
                "messages": normalized_messages,
                "max_tokens": max(1, min(max_tokens, 4096)),
            }
            if use_worker
            else {
                "model": self.model,
                "input": {
                    "messages": normalized_messages,
                    "max_tokens": max(1, min(max_tokens, 4096)),
                },
            }
        )
        headers = (
            {"Authorization": f"Bearer {self.worker_token}"}
            if use_worker
            else {
                "Authorization": f"Bearer {self.api_token}",
                "cf-aig-gateway-id": self.gateway_id,
                # Keep prompt and response bodies out of gateway logs; retain operational telemetry.
                "cf-aig-collect-log-payload": "false",
            }
        )
        if self._client is not None:
            response = await self._client.post(
                self._url(), headers=headers, json=payload, timeout=self.timeout
            )
            response.raise_for_status()
            data = response.json()
        else:
            response = await self._client.post(
                self._url(),
                headers=headers,
                json=payload,
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()

        if not isinstance(data, dict) or data.get("success") is False:
            raise RuntimeError("Cloudflare AI Gateway returned an unsuccessful response.")
        if use_worker:
            generated = data.get("response")
            if not isinstance(generated, str) or not generated.strip():
                raise RuntimeError("Cloudflare AI Gateway returned no user-facing text content.")
            return str(generated).strip()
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
        if not isinstance(generated, str) or not generated.strip():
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
        return str(generated).strip()

    async def stream(
        self,
        system_prompt: str,
        messages: list[dict],
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        # The cognitive engine verifies the complete response before emitting it.
        yield await self.generate(system_prompt, messages, max_tokens)
