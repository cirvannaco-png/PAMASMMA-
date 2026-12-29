"""Governed MCP resource and prompt operations across remote transports."""
from typing import Any, cast

from app.integrations.mcp import _connected_mcp_client
from app.integrations.store import get_mcp_connector


def _serialize(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    if hasattr(value, "__dict__"):
        return {
            key: _serialize(item)
            for key, item in vars(value).items()
            if not key.startswith("_")
        }
    return value


async def _authorized_connector(user_id: str, connector_id: str) -> dict[str, Any]:
    connector = await get_mcp_connector(user_id, connector_id)
    if not connector:
        raise ValueError("MCP connector not found or disabled.")
    if connector.get("auth_mode") == "oauth" and not connector.get("oauth_tokens_enc"):
        raise PermissionError(
            "Authorize this MCP connector before accessing resources or prompts."
        )
    return connector


async def discover_resources(user_id: str, connector_id: str) -> list[dict[str, Any]]:
    connector = await _authorized_connector(user_id, connector_id)
    async with _connected_mcp_client(connector, user_id) as client:
        result = await client.list_resources()
        return [_serialize(item) for item in result.resources]


async def read_resource(user_id: str, connector_id: str, uri: str) -> dict[str, Any]:
    connector = await _authorized_connector(user_id, connector_id)
    async with _connected_mcp_client(connector, user_id) as client:
        listed = await client.list_resources()
        if not any(str(item.uri) == uri for item in listed.resources):
            raise ValueError(
                "Resource URI is not present in this connector's current resource list."
            )
        result = await client.read_resource(uri)
        return cast(dict[str, Any], _serialize(result))


async def discover_prompts(user_id: str, connector_id: str) -> list[dict[str, Any]]:
    connector = await _authorized_connector(user_id, connector_id)
    async with _connected_mcp_client(connector, user_id) as client:
        result = await client.list_prompts()
        return [_serialize(item) for item in result.prompts]


async def get_prompt(
    user_id: str,
    connector_id: str,
    name: str,
    arguments: dict[str, str] | None = None,
) -> dict[str, Any]:
    connector = await _authorized_connector(user_id, connector_id)
    supplied = arguments or {}
    async with _connected_mcp_client(connector, user_id) as client:
        listed = await client.list_prompts()
        prompt = next(
            (item for item in listed.prompts if item.name == name),
            None,
        )
        if prompt is None:
            raise ValueError(
                "Prompt is not present in this connector's current prompt list."
            )
        declared = {
            item.name: item for item in (prompt.arguments or [])
        }
        unknown = set(supplied) - set(declared)
        if unknown:
            raise ValueError("Prompt arguments contain undeclared fields.")
        missing = {
            key for key, item in declared.items()
            if bool(getattr(item, "required", False)) and key not in supplied
        }
        if missing:
            raise ValueError(
                "Required prompt arguments are missing: "
                + ", ".join(sorted(missing))
            )
        result = await client.get_prompt(name, arguments=supplied)
        return cast(dict[str, Any], _serialize(result))
