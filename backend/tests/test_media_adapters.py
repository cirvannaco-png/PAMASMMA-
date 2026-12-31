from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.media import adapters
from app.media.composition import CompositionCreate


def test_composition_provider_catalog_exposes_real_adapter_boundaries(monkeypatch) -> None:
    monkeypatch.setattr(adapters, "settings", SimpleNamespace(
        json2video_api_key=SecretStr("json-key"),
        shotstack_api_key=None,
        shotstack_environment="stage",
        creatomate_api_key=None,
    ))
    providers = {item["id"]: item for item in adapters.provider_catalog()}
    assert {"fal", "json2video", "shotstack", "creatomate", "openmontage_browser"} <= set(providers)
    assert providers["json2video"]["input_format"] == "movie_json"
    assert providers["shotstack"]["input_format"] == "edit_json"
    assert providers["openmontage_browser"]["execution"] == "user_device"
    assert providers["json2video"]["configured"] is True
    assert providers["shotstack"]["configured"] is False


def test_provider_output_urls_are_restricted_to_exact_vendor_hosts() -> None:
    assert adapters._safe_output("json2video", "https://assets.json2video.com/renders/demo.mp4")
    assert adapters._safe_output("shotstack", "https://shotstack-api-stage-output.s3-ap-southeast-2.amazonaws.com/demo.mp4")
    assert adapters._safe_output("creatomate", "https://cdn.creatomate.com/renders/demo.mp4")
    assert adapters._safe_output("creatomate", "https://f002.backblazeb2.com/file/creatomate-project/demo.mp4")
    assert adapters._safe_output("creatomate", "https://f002.backblazeb2.com/file/attacker/demo.mp4") is None
    assert adapters._safe_output("json2video", "https://attacker.example/demo.mp4") is None
    assert adapters._safe_output("json2video", "https://assets.json2video.com:invalid/demo.mp4") is None
    assert adapters._safe_output("shotstack", "http://cdn.shotstack.io/demo.mp4") is None
    assert adapters._safe_output("creatomate", "https://evil.cdn.creatomate.com.demo.example/video.mp4") is None


class FakeResponse:
    def __init__(self, body, status_code=200):
        self.body = body
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise adapters.httpx.HTTPStatusError("provider error", request=None, response=self)

    def json(self):
        return self.body


class FakeClient:
    def __init__(self, response, capture=None):
        self.response = response
        self.capture = capture

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, **kwargs):
        if self.capture is not None:
            self.capture.update({"url": url, **kwargs})
        return self.response

    async def get(self, url, **kwargs):
        if self.capture is not None:
            self.capture.update({"url": url, **kwargs})
        return self.response


@pytest.mark.asyncio
async def test_json2video_submit_strips_external_callback_and_returns_project(monkeypatch):
    captured = {}
    monkeypatch.setattr(adapters, "settings", SimpleNamespace(
        json2video_api_key=SecretStr("test-secret"),
        shotstack_api_key=None,
        shotstack_environment="stage",
        creatomate_api_key=None,
    ))
    monkeypatch.setattr(adapters.httpx, "AsyncClient", lambda **kwargs: FakeClient(
        FakeResponse({"success": True, "project": "0123456789abcdef"}), captured
    ))
    project = await adapters.submit("json2video", {
        "scenes": [{"elements": []}],
        "webhook_url": "https://attacker.example/callback",
        "callback": "https://attacker.example/also",
    })
    assert project == "0123456789abcdef"
    assert "webhook_url" not in captured["json"]
    assert "callback" not in captured["json"]
    assert captured["headers"]["x-api-key"] == "test-secret"


@pytest.mark.asyncio
async def test_json2video_status_normalizes_and_allowlists_output(monkeypatch):
    monkeypatch.setattr(adapters, "settings", SimpleNamespace(
        json2video_api_key=SecretStr("test-secret"),
        shotstack_api_key=None,
        shotstack_environment="stage",
        creatomate_api_key=None,
    ))
    monkeypatch.setattr(adapters.httpx, "AsyncClient", lambda **kwargs: FakeClient(
        FakeResponse({"movie": {"status": "done", "url": "https://assets.json2video.com/renders/a.mp4"}})
    ))
    result = await adapters.status("json2video", "0123456789abcdef")
    assert result == {
        "status": "completed",
        "output_url": "https://assets.json2video.com/renders/a.mp4",
        "error": None,
    }


def test_composition_contract_validates_provider_shape_and_spend_ceiling() -> None:
    valid = CompositionCreate(
        provider="json2video",
        payload={"scenes": [{"elements": []}]},
        estimated_cost_usd="0.50",
        max_cost_usd="1.00",
        confirmed=True,
        idempotency_key="composition-request-0001",
    )
    assert valid.provider == "json2video"
    with pytest.raises(ValueError):
        CompositionCreate(
            provider="json2video",
            payload={"elements": []},
            estimated_cost_usd="0.50",
            max_cost_usd="1.00",
            confirmed=True,
            idempotency_key="composition-request-0002",
        )
    with pytest.raises(ValueError):
        CompositionCreate(
            provider="shotstack",
            payload={"timeline": {"tracks": []}, "output": {"format": "mp4"}},
            estimated_cost_usd="1.50",
            max_cost_usd="1.00",
            confirmed=True,
            idempotency_key="composition-request-0003",
        )
