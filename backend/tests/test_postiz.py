import pytest

from app.social.content import ContentBrief, build_template_post
from app.social.postiz import PostizClient


def test_template_generator_uses_the_supplied_brief():
    content = build_template_post(
        ContentBrief(
            brand="Northstar",
            topic="cash-flow planning",
            audience="early-stage founders",
            objective="leads",
            platform="linkedin",
            tone="practical",
            call_to_action="Download the checklist.",
            key_points="Track runway weekly and separate committed revenue from pipeline.",
        )
    )
    assert "Northstar" in content
    assert "cash-flow planning" in content
    assert "early-stage founders" in content
    assert "Download the checklist." in content
    assert "Track runway weekly" in content


def test_postiz_draft_payload_is_draft_and_never_scheduled(monkeypatch):
    client = PostizClient(api_key="test-key", api_url="https://postiz.example")
    seen = {}

    async def fake_request(method, path, *, params=None, json_body=None):
        seen.update(method=method, path=path, params=params, body=json_body)
        return {"id": "draft-123"}

    monkeypatch.setattr(client, "request", fake_request)

    import asyncio

    result = asyncio.run(client.create_draft(["channel-1", "channel-2"], "Draft copy"))
    assert result["id"] == "draft-123"
    assert seen["method"] == "POST"
    assert seen["path"] == "/public/v1/posts"
    assert seen["body"]["type"] == "draft"
    assert seen["body"]["creationMethod"] == "API"
    assert len(seen["body"]["posts"]) == 2
    assert all(item["value"][0]["content"] == "Draft copy" for item in seen["body"]["posts"])


def test_postiz_integrations_filters_disabled_and_shapes_results(monkeypatch):
    client = PostizClient(api_key="test-key", api_url="https://postiz.example")

    async def fake_request(method, path, *, params=None, json_body=None):
        return [
            {"id": "channel-1", "name": "LinkedIn", "identifier": "linkedin"},
            {"id": "channel-2", "name": "Disabled", "disabled": True},
            {"name": "Missing ID"},
        ]

    monkeypatch.setattr(client, "request", fake_request)

    import asyncio

    items = asyncio.run(client.integrations())
    assert len(items) == 2
    assert items[0]["id"] == "channel-1"
    assert items[1]["disabled"] is True


@pytest.mark.asyncio
async def test_postiz_status_reports_unconfigured_without_leaking_credentials(
    client, app, monkeypatch
):
    from app.auth.dependencies import get_current_user
    from app.config import get_settings

    get_settings().postiz_api_key = None
    app.dependency_overrides[get_current_user] = lambda: {
        "user_id": get_settings().founder_user_id,
        "session_id": "test-session",
        "session": {"user_id": get_settings().founder_user_id},
    }
    response = await client.get("/api/v1/social/postiz/status")
    assert response.status_code == 200
    assert response.json() == {"configured": False, "connected": False, "mode": "api_key_required"}


@pytest.mark.asyncio
async def test_postiz_draft_route_rejects_unavailable_channel(client, app, monkeypatch):
    from app.auth.dependencies import get_current_user
    from app.config import get_settings
    from app.social import postiz_router

    class FakeClient:
        async def integrations(self):
            return [{"id": "approved-channel", "disabled": False}]

        async def create_draft(self, integration_ids, content):
            raise AssertionError("unavailable channels must not be submitted")

    app.dependency_overrides[get_current_user] = lambda: {
        "user_id": get_settings().founder_user_id,
        "session_id": "test-session",
        "session": {"user_id": get_settings().founder_user_id},
    }
    monkeypatch.setattr(postiz_router, "_client", lambda: FakeClient())
    response = await client.post(
        "/api/v1/social/postiz/drafts",
        json={"integration_ids": ["unapproved-channel"], "content": "hello"},
    )
    assert response.status_code == 422
