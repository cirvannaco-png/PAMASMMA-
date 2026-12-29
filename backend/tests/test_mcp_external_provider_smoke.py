"""Opt-in live protocol smoke tests against independent public MCP providers.

These tests make real network requests and are enabled only by the dedicated
GitHub Actions step. They intentionally use read-only/public discovery tools.
"""
import asyncio
import os

import pytest

from app.integrations.mcp import _connected_mcp_client


pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MCP_EXTERNAL_SMOKE") != "1",
    reason="Live MCP provider tests run only in the dedicated CI step.",
)


PROVIDERS = [
    (
        "apify-public-discovery",
        "https://mcp.apify.com?tools=search-actors,fetch-actor-details,search-apify-docs,fetch-apify-docs",
    ),
    ("deepwiki-streamable-http", "https://mcp.deepwiki.com/mcp"),
    ("deepwiki-legacy-sse", "https://mcp.deepwiki.com/sse"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("provider", "endpoint"), PROVIDERS)
async def test_live_public_mcp_provider_initializes_and_lists_tools(provider, endpoint):
    connector = {
        "id": f"ci-{provider}",
        "name": provider,
        "endpoint": endpoint,
        "auth_mode": "none",
        "enabled": True,
    }

    async def inspect():
        async with _connected_mcp_client(connector, "github-actions-mcp-smoke") as client:
            result = await client.list_tools()
            assert result.tools, f"{provider} returned no tools"
            return [tool.name for tool in result.tools]

    names = await asyncio.wait_for(inspect(), timeout=75)
    assert all(isinstance(name, str) and name for name in names)
