"""Contract tests for the Cloudflare Workers AI adapter."""
import json

import httpx
import pytest
from pydantic import SecretStr

from app.intelligence.providers.cloudflare_ai import CloudflareAiProvider


class Settings:
    cloudflare_ai_account_id = "test-account"
    cloudflare_ai_api_token = SecretStr("test-cloudflare-token")
    cloudflare_ai_model = "@cf/zai-org/glm-4.7-flash"
    cloudflare_ai_timeout_seconds = 9
    browser_worker_url = None
    browser_worker_token = None


@pytest.mark.asyncio
async def test_cloudflare_ai_generate_uses_bearer_auth_and_parses_text(monkeypatch):
    import app.intelligence.providers.cloudflare_ai as module

    monkeypatch.setattr(module, "get_settings", lambda: Settings())
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "choices": [{"text": "A reasoned response."}],
                    "usage": {"neurons": 1.5, "total_tokens": 24},
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = CloudflareAiProvider(client=client)
        result = await provider.generate(
            "You are precise.",
            [{"role": "user", "content": "Evaluate this decision."}],
            500,
        )

    assert result == "A reasoned response."
    assert seen["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/test-account/ai/run/"
        "@cf/zai-org/glm-4.7-flash"
    )
    assert seen["authorization"] == "Bearer test-cloudflare-token"
    assert seen["payload"]["max_tokens"] == 500
    assert "System:" in seen["payload"]["prompt"]
    assert "Evaluate this decision." in seen["payload"]["prompt"]


@pytest.mark.asyncio
async def test_cloudflare_ai_rejects_empty_user_message(monkeypatch):
    import app.intelligence.providers.cloudflare_ai as module

    monkeypatch.setattr(module, "get_settings", lambda: Settings())
    provider = CloudflareAiProvider()
    with pytest.raises(ValueError, match="user message"):
        await provider.generate("System", [{"role": "assistant", "content": "Hello"}], 100)


@pytest.mark.asyncio
async def test_cloudflare_ai_rejects_unsuccessful_response(monkeypatch):
    import app.intelligence.providers.cloudflare_ai as module

    monkeypatch.setattr(module, "get_settings", lambda: Settings())

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"success": False, "errors": [{"code": 1000}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = CloudflareAiProvider(client=client)
        with pytest.raises(RuntimeError, match="unsuccessful"):
            await provider.generate("System", [{"role": "user", "content": "Hi"}], 100)


@pytest.mark.asyncio
async def test_cloudflare_ai_uses_authenticated_worker_and_gateway(monkeypatch):
    import app.intelligence.providers.cloudflare_ai as module

    class WorkerSettings(Settings):
        browser_worker_url = "https://browser.example.workers.dev"
        browser_worker_token = SecretStr("shared-worker-secret")

    monkeypatch.setattr(module, "get_settings", lambda: WorkerSettings())
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"response": "Cloudflare edge answer", "model": "@cf/zai-org/glm-4.7-flash"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = CloudflareAiProvider(client=client)
        result = await provider.generate("System instruction", [{"role": "user", "content": "Use Workers AI"}], 256)

    assert result == "Cloudflare edge answer"
    assert seen["url"] == "https://browser.example.workers.dev/v1/infer"
    assert seen["authorization"] == "Bearer shared-worker-secret"
    assert seen["payload"]["model"] == "@cf/zai-org/glm-4.7-flash"
    assert seen["payload"]["messages"][0]["role"] == "system"
