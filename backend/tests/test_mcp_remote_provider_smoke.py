"""Opt-in live conformance smoke against a genuinely external MCP provider."""
import os

import pytest

from app.integrations.mcp import _connected_mcp_client


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("RUN_MCP_REMOTE_PROVIDER_SMOKE") != "1",
    reason="live third-party MCP smoke is enabled only in the GitHub CI backend job",
)
async def test_apify_public_mcp_streamable_http_discovers_real_tools():
    """Exercise DNS-pinned Streamable HTTP against Apify's documented public mode."""
    connector = {
        "id": "ci-apify-public",
        "name": "Apify public discovery smoke",
        "endpoint": (
            "https://mcp.apify.com/?tools="
            "search-actors,fetch-actor-details,search-apify-docs,fetch-apify-docs"
        ),
        "auth_mode": "none",
        "enabled": True,
    }

    async with _connected_mcp_client(connector, "ci-provider-smoke") as client:
        result = await client.list_tools()

    names = {tool.name for tool in result.tools}
    assert names, "Apify's public MCP endpoint returned no tools."
    assert names.intersection(
        {"search-actors", "fetch-actor-details", "search-apify-docs", "fetch-apify-docs"}
    ), f"Apify returned an unexpected tool set: {sorted(names)}"


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("RUN_MCP_REMOTE_PROVIDER_SMOKE") != "1",
    reason="live third-party MCP smoke is enabled only in the GitHub CI backend job",
)
async def test_deepwiki_public_mcp_streamable_http_discovers_real_tools():
    """Exercise a second vendor's unauthenticated remote MCP endpoint."""
    connector = {
        "id": "ci-deepwiki-public",
        "name": "DeepWiki public repository documentation",
        "endpoint": "https://mcp.deepwiki.com/mcp",
        "auth_mode": "none",
        "enabled": True,
    }

    async with _connected_mcp_client(connector, "ci-provider-smoke") as client:
        result = await client.list_tools()

    names = {tool.name for tool in result.tools}
    assert names, "DeepWiki's public MCP endpoint returned no tools."
    assert names.intersection(
        {"read_wiki_structure", "read_wiki_contents", "ask_wiki_question", "ask_question"}
    ), f"DeepWiki returned an unexpected tool set: {sorted(names)}"
