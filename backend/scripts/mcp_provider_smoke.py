"""Live interoperability smoke test against independent public MCP providers.

This deliberately uses PAMASMMA's own DNS-pinned connector and transport path.
It is a manual CI check: public services can change availability independently.
"""
import asyncio
import json
import sys
from typing import Any

from app.integrations.mcp import _connected_mcp_client


PROVIDERS = (
    {
        "name": "Community Fetch MCP",
        "endpoint": "https://remote.mcpservers.org/fetch/mcp",
        "expected_tool": "fetch",
    },
    {
        "name": "DeepWiki MCP",
        "endpoint": "https://mcp.deepwiki.com/mcp",
        "expected_tool": "read_wiki_structure",
    },
)


async def check_provider(provider: dict[str, str]) -> dict[str, Any]:
    connector = {
        "id": "ci-" + provider["name"].lower().replace(" ", "-"),
        "name": provider["name"],
        "endpoint": provider["endpoint"],
        "auth_mode": "none",
        "bearer_token_enc": None,
        "custom_headers_enc": None,
    }
    async with _connected_mcp_client(connector, "mcp-interop-ci") as client:
        listed = await client.list_tools()
        tools = [
            {
                "name": item.name,
                "description": item.description,
                "input_schema": item.input_schema,
            }
            for item in listed.tools
        ]
        names = {item["name"] for item in tools}
        if not names:
            raise RuntimeError(f"{provider['name']} returned no tools")
        if provider["expected_tool"] not in names:
            raise RuntimeError(
                f"{provider['name']} did not expose expected tool "
                f"{provider['expected_tool']}; received {sorted(names)}"
            )

        result: dict[str, Any] = {
            "provider": provider["name"],
            "endpoint": provider["endpoint"],
            "transport": "Streamable HTTP or guarded SSE fallback",
            "tool_count": len(tools),
            "tools": sorted(names),
        }

        # Fetch is a read-only operation. Keep the probe narrowly scoped to
        # example.com and only invoke it when the advertised schema accepts URL.
        fetch_tool = next(
            (item for item in tools if item["name"] == "fetch"), None
        )
        if fetch_tool:
            schema = fetch_tool["input_schema"] or {}
            properties = schema.get("properties", {})
            if "url" in properties:
                called = await client.call_tool(
                    "fetch", {"url": "https://example.com"}
                )
                result["read_only_tool_call"] = {
                    "is_error": bool(getattr(called, "isError", False)),
                    "content_items": len(getattr(called, "content", []) or []),
                }
                if result["read_only_tool_call"]["is_error"]:
                    raise RuntimeError("Community Fetch MCP read-only tool call failed")

        for capability, operation in (
            ("resources", client.list_resources),
            ("prompts", client.list_prompts),
        ):
            try:
                value = await operation()
                result[capability] = len(
                    getattr(value, capability, []) or []
                )
            except Exception as exc:
                # MCP servers are allowed not to expose optional capabilities.
                result[capability] = {
                    "supported": False,
                    "reason": type(exc).__name__,
                }
        return result


async def main() -> int:
    failures = 0
    for provider in PROVIDERS:
        try:
            result = await check_provider(provider)
            print(json.dumps({"status": "passed", **result}, sort_keys=True))
        except Exception as exc:
            failures += 1
            print(
                json.dumps(
                    {
                        "status": "failed",
                        "provider": provider["name"],
                        "error_type": type(exc).__name__,
                        "message": str(exc)[:500],
                    },
                    sort_keys=True,
                ),
                file=sys.stderr,
            )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
