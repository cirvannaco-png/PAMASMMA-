"""Cloudflare Workers AI adapter for PAMASMMA's provider-neutral model contract."""
from collections.abc import AsyncGenerator
from urllib.parse import quote

import httpx

from app.config import get_settings


class CloudflareAiProvider:
    """Call a configured Workers AI text-generation model using a server-side token."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        settings = get_settings()
        self.worker_url = getattr(settings, "browser_worker_url", None).rstrip("/") if getattr(settings, "browser_worker_url", None) else None
        self.worker_token = (
            getattr(settings, "browser_worker_token", None).get_secret_value()
            if getattr(settings, "browser_worker_token", None) else None
        )
        self.account_id = settings.cloudflare_ai_account_id.strip() if settings.cloudflare_ai_account_id else None
        self.api_token = (
            settings.cloudflare_ai_api_token.get_secret_value()
            if settings.cloudflare_ai_api_token else None
        )
        if not (self.worker_url and self.worker_token) and not (self.account_id and self.api_token):
            raise RuntimeError(
                "Configure the authenticated Cloudflare inference worker or the direct Workers AI account/token pair."
            )
        self.model = settings.cloudflare_ai_model.strip()
        if not self.model or (not (self.worker_url and self.worker_token) and not self.account_id):
            raise RuntimeError("Cloudflare Workers AI model and an inference route must be configured.")
        self.timeout = settings.cloudflare_ai_timeout_seconds
        self._client = client

    @staticmethod
    def _prompt(system_prompt: str, messages: list[dict]) -> str:
        sections: list[str] = []
        if system_prompt.strip():
            sections.append(f"System:\n{system_prompt.strip()}")
        for message in messages:
            role = message.get("role")
            content = message.get("content")
            if role not in {"user", "assistant", "model"}:
                continue
            if not isinstance(content, str) or not content.strip():
                continue
            label = "Assistant" if role in {"assistant", "model"} else "User"
            sections.append(f"{label}:\n{content.strip()}")
        if not any(message.get("role") == "user" and isinstance(message.get("content"), str) and message["content"].strip() for message in messages):
            raise ValueError("Cloudflare Workers AI requires at least one non-empty user message.")
        sections.append("Assistant:")
        return "\n\n".join(sections)

    def _url(self) -> str:
        if self.worker_url and self.worker_token:
            return self.worker_url + "/v1/infer"
        model_path = quote(self.model, safe="@/")
        return (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/ai/run/{model_path}"
        )

    async def generate(self, system_prompt: str, messages: list[dict], max_tokens: int) -> str:
        use_worker = bool(self.worker_url and self.worker_token)
        prompt_messages = [
            {"role": "system", "content": system_prompt.strip()},
            *[
                {"role": message.get("role"), "content": message.get("content")}
                for message in messages
                if message.get("role") in {"user", "assistant"}
                and isinstance(message.get("content"), str)
                and message.get("content", "").strip()
            ],
        ]
        if not any(item["role"] == "user" for item in prompt_messages):
            raise ValueError("Cloudflare Workers AI requires at least one non-empty user message.")
        payload = (
            {"model": self.model, "messages": prompt_messages, "max_tokens": max(1, min(max_tokens, 4096))}
            if use_worker
            else {"prompt": self._prompt(system_prompt, messages), "max_tokens": max(1, min(max_tokens, 4096))}
        )
        headers = {
            "Authorization": f"Bearer {self.worker_token if use_worker else self.api_token}"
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
            raise RuntimeError("Cloudflare Workers AI returned an unsuccessful response.")
        if use_worker:
            generated = data.get("response")
            if not isinstance(generated, str) or not generated.strip():
                raise RuntimeError("Cloudflare AI Gateway returned an empty text response.")
            return generated.strip()
        result = data.get("result")
        if not isinstance(result, dict):
            raise RuntimeError("Cloudflare Workers AI returned an invalid response.")
        choices = result.get("choices")
        generated = ""
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            generated = choices[0].get("text", "")
        if not generated and isinstance(result.get("response"), str):
            generated = result["response"]
        if not isinstance(generated, str) or not generated.strip():
            raise RuntimeError("Cloudflare Workers AI returned an empty text response.")
        usage = result.get("usage")
        if isinstance(usage, dict):
            # Record provider-reported usage without logging prompts, responses or credentials.
            import logging

            logging.getLogger(__name__).info(
                "Cloudflare Workers AI usage",
                extra={
                    "provider": "cloudflare-ai",
                    "model": self.model,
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
