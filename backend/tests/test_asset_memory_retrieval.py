"""Regression tests for PostgreSQL-safe asset-memory retrieval filters."""
import pytest

import app.asset_memory.service as asset_memory


class FakeResult:
    def mappings(self):
        return self

    def all(self):
        return []


class FakeSession:
    def __init__(self, capture):
        self.capture = capture

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def execute(self, statement, params):
        self.capture["sql"] = str(statement)
        self.capture["params"] = params
        return FakeResult()


@pytest.mark.asyncio
async def test_retrieval_omits_nullable_kind_parameter(monkeypatch):
    capture = {}
    monkeypatch.setattr(asset_memory, "AsyncSessionLocal", lambda: FakeSession(capture))

    result = await asset_memory.retrieve_asset_memories(
        "Find project context", "owner-123"
    )

    assert result == []
    assert ":kind" not in capture["sql"]
    assert "source_type=:kind" not in capture["sql"]
    assert "kind" not in capture["params"]
    assert capture["params"]["uid"] == "owner-123"


@pytest.mark.asyncio
async def test_retrieval_applies_concrete_source_type_filter(monkeypatch):
    capture = {}
    monkeypatch.setattr(asset_memory, "AsyncSessionLocal", lambda: FakeSession(capture))

    result = await asset_memory.retrieve_asset_memories(
        "Show my image assets", "owner-123"
    )

    assert result == []
    assert "AND source_type=:kind" in capture["sql"]
    assert capture["params"]["kind"] == "image"
    assert capture["params"]["uid"] == "owner-123"


@pytest.mark.asyncio
async def test_retrieval_preserves_term_search_and_limit_bounds(monkeypatch):
    capture = {}
    monkeypatch.setattr(asset_memory, "AsyncSessionLocal", lambda: FakeSession(capture))

    await asset_memory.retrieve_asset_memories(
        "Search uploaded project screenshots", "owner-123", limit=500
    )

    assert "filename ILIKE :term_0" in capture["sql"]
    assert "prompt ILIKE :term_0" in capture["sql"]
    assert capture["params"]["term_0"] == "%Search%"
    assert capture["params"]["limit"] == 20
