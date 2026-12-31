from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from app.integrations import store


class _Mappings:
    def __init__(self, first=None, one=None):
        self._first = first
        self._one = one if one is not None else first

    def first(self):
        return self._first

    def one(self):
        return self._one


class _Result:
    def __init__(self, *, first=None, one=None, rowcount=1):
        self._mappings = _Mappings(first=first, one=one)
        self.rowcount = rowcount

    def mappings(self):
        return self._mappings


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def execute(self, statement, params=None):
        self.calls.append((str(statement), params or {}))
        return self.responses.pop(0) if self.responses else _Result()

    async def commit(self):
        self.committed = True


class _Factory:
    def __init__(self, session):
        self.session = session

    def __call__(self):
        return self.session


def test_oauth_refresh_lock_is_reused_per_account():
    first = store._refresh_lock("account-a")
    assert store._refresh_lock("account-a") is first
    assert store._refresh_lock("account-b") is not first


@pytest.mark.asyncio
async def test_oauth_state_namespace_keeps_provider_flows_isolated(monkeypatch):
    set_state = AsyncMock()
    pop_state = AsyncMock(return_value={"user_id": "owner-1"})
    monkeypatch.setattr(store, "cache_set", set_state)
    monkeypatch.setattr(store, "cache_pop", pop_state)

    await store.save_oauth_state("state-1", "owner-1", namespace="mcp")
    result = await store.pop_oauth_state("state-1", namespace="mcp")

    assert result == {"user_id": "owner-1"}
    assert set_state.await_args.args[0] == "integration:mcp:oauth:state-1"
    assert pop_state.await_args.args[0] == "integration:mcp:oauth:state-1"


@pytest.mark.asyncio
async def test_health_snapshot_rejects_unknown_source_before_database_access(monkeypatch):
    factory = AsyncMock()
    monkeypatch.setattr(store, "AsyncSessionLocal", factory)

    with pytest.raises(ValueError, match="Unsupported health snapshot source"):
        await store.upsert_health_snapshots(
            "owner-1",
            "untrusted_source",
            [{"metric_type": "steps", "value": 10, "unit": "count",
              "window_start": "2026-12-31T00:00:00Z",
              "window_end": "2026-12-31T01:00:00Z"}],
        )
    factory.assert_not_called()


@pytest.mark.asyncio
async def test_mcp_health_check_is_owner_scoped_and_bounds_persisted_fields(monkeypatch):
    session = _Session([
        _Result(first={
            "last_health_checked_at": datetime.now(UTC),
            "consecutive_failures": 2,
        })
    ])
    monkeypatch.setattr(store, "AsyncSessionLocal", _Factory(session))

    result = await store.save_mcp_health_check(
        "owner-1",
        "connector-1",
        status="unhealthy",
        latency_ms=-10,
        error_category="x" * 100,
        error_message="y" * 1200,
        transport="streamable-http",
        tool_count=4,
    )

    sql, params = session.calls[0]
    assert "WHERE id=:id AND user_id=:user_id" in sql
    assert params["user_id"] == "owner-1"
    assert params["latency_ms"] == 0
    assert len(params["error_category"]) == 80
    assert len(params["error_message"]) == 1000
    assert params["is_failure"] is True
    assert result["consecutive_failures"] == 2
    assert session.committed is True


@pytest.mark.asyncio
async def test_connector_endpoint_change_revokes_oauth_and_resets_health(monkeypatch):
    existing = {
        "id": "connector-1",
        "user_id": "owner-1",
        "name": "MCP",
        "endpoint": "https://old.example/mcp",
        "enabled": True,
        "auth_mode": "oauth",
        "oauth_scopes": "read",
    }
    updated = {
        "id": "connector-1",
        "name": "MCP",
        "endpoint": "https://new.example/mcp",
        "enabled": True,
        "auth_mode": "oauth",
        "auth_status": "disconnected",
    }
    session = _Session([
        _Result(first=existing),
        _Result(one=updated),
    ])
    monkeypatch.setattr(store, "AsyncSessionLocal", _Factory(session))

    result = await store.update_mcp_connector(
        "owner-1",
        "connector-1",
        endpoint="https://new.example/mcp",
    )

    update_sql, params = session.calls[1]
    assert "oauth_tokens_enc=NULL" in update_sql
    assert "oauth_token_expires_at=NULL" in update_sql
    assert "last_health_status=NULL" in update_sql
    assert "WHERE id=:id AND user_id=:user_id" in update_sql
    assert params["auth_status"] == "disconnected"
    assert result["endpoint"] == "https://new.example/mcp"
    assert session.committed is True


def test_health_snapshot_empty_batch_does_not_open_database(monkeypatch):
    factory = AsyncMock()
    monkeypatch.setattr(store, "AsyncSessionLocal", factory)
    assert pytest.mark.asyncio
    # The async function returns immediately without requiring a session.
    import asyncio
    assert asyncio.run(store.upsert_health_snapshots("owner-1", "google_health_api", [])) == 0
    factory.assert_not_called()
