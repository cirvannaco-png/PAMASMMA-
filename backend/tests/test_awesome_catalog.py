from __future__ import annotations

import pytest

from app.integrations import awesome_catalog


def test_public_remote_entry_is_marked_no_auth_and_connectable() -> None:
    item = awesome_catalog._normalise(
        {
            "name": "Public tools",
            "description": "Public read-only MCP",
            "transport": ["streamable-http"],
            "endpoints": {"streamableHttp": "https://public.example/mcp"},
            "auth": ["none"],
            "backing": "community",
            "official": False,
        }
    )
    assert item["auth_mode"] == "none"
    assert item["connectable"] is True
    assert item["endpoint"] == "https://public.example/mcp"


def test_stdio_entry_is_discovery_only() -> None:
    item = awesome_catalog._normalise(
        {
            "name": "Local tools",
            "transport": ["stdio"],
            "auth": ["none"],
        }
    )
    assert item["connectable"] is False
    assert item["endpoint"] is None
    assert "separately managed runtime" in item["runtime_note"]


@pytest.mark.asyncio
async def test_search_filters_catalogue_without_auto_connect(monkeypatch) -> None:
    async def fake_catalogue():
        return [
            {
                "name": "Browser Search",
                "description": "Read-only web search",
                "category": "browsers-search-and-web-automation",
                "tags": ["browser", "search"],
                "transport": ["streamable-http"],
                "endpoints": {"streamableHttp": "https://search.example/mcp"},
                "auth": ["none"],
            },
            {
                "name": "Local Database",
                "description": "Local SQL",
                "category": "databases-and-storage",
                "transport": ["stdio"],
            },
        ]

    monkeypatch.setattr(awesome_catalog, "_catalogue", fake_catalogue)
    results = await awesome_catalog.search_awesome_mcp_servers("browser", limit=10)
    assert len(results) == 1
    assert results[0]["name"] == "Browser Search"
    assert results[0]["connectable"] is True
