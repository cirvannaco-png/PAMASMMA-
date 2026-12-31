"""HTTP boundary for Google Workspace and governed MCP connectors."""
import base64
import secrets
from time import perf_counter
from typing import Annotated
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from mcp.shared.auth import OAuthClientInformationFull

from app.auth.dependencies import get_current_user
from app.config import get_settings
from app.integrations.awesome_catalog import search_awesome_mcp_servers
from app.integrations.contracts import (
    DriveUpload,
    GoogleSendEmail,
    McpConnectorCreate,
    McpPromptGet,
    McpResourceRead,
    McpToolCall,
)
from app.integrations.google import (
    GoogleProviderError,
    authorization_url,
    delete_drive_file,
    exchange_code,
    get_drive_file,
    get_message,
    list_drive,
    list_messages,
    send_message,
    upload_drive_file,
    userinfo,
)
from app.integrations.mcp import (
    InvalidMcpToolArguments,
    _mcp_failure_details,
    begin_oauth_authorization,
    call_tool,
    disconnect_oauth,
    discover_tools,
    get_oauth_flow_status,
    mcp_oauth_is_authorized,
    receive_oauth_callback,
    registry_search,
)
from app.integrations.mcp_capabilities import (
    discover_prompts,
    discover_resources,
    get_prompt,
    read_resource,
)
from app.integrations.mcp_catalog import (
    get_mcp_connection_profile,
    recommended_mcp_connections,
)
from app.integrations.mcp_provider_adapters import is_google_workspace_mcp_endpoint
from app.integrations.store import (
    delete_mcp_connector,
    get_mcp_connector,
    google_access_token,
    list_integrations,
    list_mcp_connectors,
    list_mcp_tool_audit,
    pop_oauth_state,
    save_google_account,
    save_mcp_connector,
    save_mcp_oauth_client_info,
    save_mcp_health_check,
    save_oauth_state,
    set_mcp_connector_enabled,
    update_mcp_connector,
)

router = APIRouter(prefix="/integrations", tags=["Integrations"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()


def _frontend(query: str) -> str:
    origin = (
        settings.allowed_origins[0].rstrip("/")
        if settings.allowed_origins
        else "http://localhost:3000"
    )
    return f"{origin}/dashboard?{query}"


def _integrations_frontend(query: str) -> str:
    origin = (
        settings.allowed_origins[0].rstrip("/")
        if settings.allowed_origins
        else "http://localhost:3000"
    )
    return f"{origin}/integrations?{query}"


@router.get("/google/start")
async def google_start(current_user: CurrentUser) -> dict:
    state = secrets.token_urlsafe(32)
    await save_oauth_state(state, current_user["user_id"])
    return {"authorization_url": authorization_url(state), "state": state}


@router.get("/google/callback")
async def google_callback(
    code: str | None = Query(default=None),
    state: str = Query(...),
    error: str | None = Query(default=None),
):
    payload = await pop_oauth_state(state)
    if not payload:
        raise HTTPException(400, "Invalid or expired Google OAuth state.")
    if error:
        return RedirectResponse(
            _frontend(f"integration_error={quote(error)}"),
            303,
        )
    if not code:
        raise HTTPException(400, "Google authorization code is missing.")

    try:
        token = await exchange_code(code)
        identity = await userinfo(str(token["access_token"]))
        await save_google_account(payload["user_id"], token, identity)
        return RedirectResponse(_frontend("google_connected=1"), 303)
    except (GoogleProviderError, ValueError) as exc:
        return RedirectResponse(
            _frontend(f"integration_error={quote(str(exc))}"),
            303,
        )


@router.get("")
async def integrations(current_user: CurrentUser) -> dict:
    return {
        "integrations": await list_integrations(current_user["user_id"]),
        "mcp": await list_mcp_connectors(current_user["user_id"]),
    }


async def _account_token(current_user: dict, account_id: str) -> str:
    return await google_access_token(current_user["user_id"], account_id)


@router.get("/google/{account_id}/gmail/messages")
async def gmail_messages(
    account_id: str,
    current_user: CurrentUser,
    q: str | None = None,
    max_results: int = Query(50, ge=1, le=100),
) -> dict:
    return await list_messages(
        await _account_token(current_user, account_id),
        q,
        max_results,
    )


@router.get("/google/{account_id}/gmail/messages/{message_id}")
async def gmail_message(
    account_id: str,
    message_id: str,
    current_user: CurrentUser,
) -> dict:
    return await get_message(
        await _account_token(current_user, account_id),
        message_id,
    )


@router.post("/google/{account_id}/gmail/send")
async def gmail_send(
    account_id: str,
    body: GoogleSendEmail,
    current_user: CurrentUser,
) -> dict:
    if not body.confirm_send:
        raise HTTPException(409, "Explicit confirmation is required before sending an email.")
    return await send_message(
        await _account_token(current_user, account_id),
        body.model_dump(exclude={"confirm_send"}),
    )


@router.get("/google/{account_id}/drive/files")
async def drive_files(
    account_id: str,
    current_user: CurrentUser,
    q: str | None = None,
    page_size: int = Query(100, ge=1, le=1000),
) -> dict:
    return await list_drive(
        await _account_token(current_user, account_id),
        q,
        page_size,
    )


@router.get("/google/{account_id}/drive/files/{file_id}")
async def drive_file(
    account_id: str,
    file_id: str,
    current_user: CurrentUser,
) -> dict:
    return await get_drive_file(
        await _account_token(current_user, account_id),
        file_id,
    )


@router.post("/google/{account_id}/drive/upload")
async def drive_upload(
    account_id: str,
    body: DriveUpload,
    current_user: CurrentUser,
) -> dict:
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except ValueError as exc:
        raise HTTPException(422, "content_base64 is invalid.") from exc
    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(413, "Drive upload exceeds 15 MiB API boundary.")
    return await upload_drive_file(
        await _account_token(current_user, account_id),
        body.name,
        body.mime_type,
        content,
        body.parent_id,
    )


@router.delete("/google/{account_id}/drive/files/{file_id}")
async def drive_delete(
    account_id: str,
    file_id: str,
    current_user: CurrentUser,
) -> dict:
    return await delete_drive_file(
        await _account_token(current_user, account_id),
        file_id,
    )


@router.post("/mcp")
async def mcp_add(
    body: McpConnectorCreate,
    current_user: CurrentUser,
) -> dict:
    try:
        connector = await save_mcp_connector(
            current_user["user_id"],
            body.name,
            str(body.endpoint),
            body.bearer_token,
            body.enabled,
            body.auth_mode,
            body.custom_headers,
            body.oauth_scopes,
        )
        if body.oauth_client_id:
            client_info = OAuthClientInformationFull.model_validate(
                {
                    "client_id": body.oauth_client_id,
                    "client_secret": body.oauth_client_secret,
                    "issuer": body.oauth_issuer,
                    "client_name": body.name,
                    "application_type": "web",
                    "redirect_uris": [settings.mcp_oauth_redirect_uri],
                    "token_endpoint_auth_method": body.oauth_token_endpoint_auth_method,
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    "scope": body.oauth_scopes,
                }
            )
            await save_mcp_oauth_client_info(
                current_user["user_id"],
                connector["id"],
                client_info.model_dump(mode="json"),
            )
        return connector
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/mcp")
async def mcp_list(current_user: CurrentUser) -> dict:
    return {"connectors": await list_mcp_connectors(current_user["user_id"])}


@router.get("/mcp/registry/search")
async def mcp_registry_search(
    current_user: CurrentUser,
    q: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(20, ge=1, le=100),
) -> dict:
    del current_user
    return {"servers": await registry_search(q, limit)}


@router.get("/mcp/awesome/search")
async def mcp_awesome_search(
    current_user: CurrentUser,
    q: str = Query(default="", max_length=120),
    category: str | None = Query(default=None, max_length=100),
    limit: int = Query(30, ge=1, le=100),
) -> dict:
    del current_user
    try:
        servers = await search_awesome_mcp_servers(q, category, limit)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Awesome MCP catalogue is temporarily unavailable.") from exc
    return {"servers": servers, "source": "mcpHQ Awesome MCP Servers"}


@router.get("/mcp/recommended")
async def mcp_recommended(
    current_user: CurrentUser,
    role: str | None = Query(default=None, max_length=80),
    priority: str | None = Query(default=None, max_length=20),
) -> dict:
    del current_user
    return {"connections": recommended_mcp_connections(role=role, priority=priority)}


@router.get("/mcp/catalog/{connection_id}")
async def mcp_catalog_profile(
    connection_id: str,
    current_user: CurrentUser,
) -> dict:
    del current_user
    profile = get_mcp_connection_profile(connection_id)
    if not profile:
        raise HTTPException(404, "MCP catalog connection not found.")
    return {"connection": profile}

@router.get("/mcp/oauth/config")
async def mcp_oauth_config(current_user: CurrentUser) -> dict:
    """Return public MCP OAuth registration instructions for the signed-in owner."""
    del current_user
    methods = ["pre_registered_client", "dynamic_client_registration"]
    if settings.mcp_oauth_client_metadata_url:
        methods.insert(1, "client_id_metadata_document")
    return {
        "callback_url": settings.mcp_oauth_redirect_uri,
        "client_metadata_url": settings.mcp_oauth_client_metadata_url,
        "registration_methods": methods,
        "dynamic_registration_supported_by_client": True,
        "client_metadata_supported_by_client": True,
    }


@router.get("/mcp/oauth/client-metadata.json")
async def mcp_oauth_client_metadata() -> dict:
    """Public OAuth client metadata document for MCP servers supporting CIMD."""
    metadata_url = settings.mcp_oauth_client_metadata_url
    if not metadata_url:
        raise HTTPException(404, "MCP OAuth client metadata document is not configured.")
    if not metadata_url.startswith("https://"):
        raise HTTPException(503, "MCP OAuth client metadata URL must use HTTPS.")
    if not metadata_url.endswith(
        "/api/v1/integrations/mcp/oauth/client-metadata.json"
    ):
        raise HTTPException(
            503,
            "MCP OAuth client metadata URL must target this deployment's metadata route.",
        )
    if not settings.mcp_oauth_redirect_uri.startswith("https://"):
        raise HTTPException(503, "MCP OAuth redirect URI must use HTTPS.")
    document = {
        "client_id": metadata_url,
        "client_name": "PAMASMMA",
        "application_type": "web",
        "redirect_uris": [settings.mcp_oauth_redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    if settings.allowed_origins:
        document["client_uri"] = settings.allowed_origins[0]
    return document


@router.get("/mcp/oauth/callback")
@router.get("/mcp/oauth/cimd/callback")
async def mcp_oauth_callback(
    state: str = Query(..., min_length=1, max_length=500),
    code: str | None = Query(default=None, max_length=10000),
    iss: str | None = Query(default=None, max_length=2000),
    error: str | None = Query(default=None, max_length=500),
) -> RedirectResponse:
    try:
        callback = await receive_oauth_callback(code, state, iss, error)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    query = (
        f"mcp_oauth={'denied' if error or not code else 'callback_received'}"
        f"&flow_id={quote(str(callback['flow_id']))}"
        f"&connector_id={quote(str(callback['connector_id']))}"
    )
    return RedirectResponse(_integrations_frontend(query), 303)


@router.post("/mcp/{connector_id}/oauth/start")
async def mcp_oauth_start(
    connector_id: str,
    current_user: CurrentUser,
) -> dict:
    try:
        return await begin_oauth_authorization(current_user["user_id"], connector_id)
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, str(exc)) from exc


@router.get("/mcp/{connector_id}/oauth/status")
async def mcp_oauth_status(
    connector_id: str,
    current_user: CurrentUser,
    flow_id: str = Query(..., min_length=1, max_length=100),
) -> dict:
    try:
        return await get_oauth_flow_status(
            current_user["user_id"],
            connector_id,
            flow_id,
        )
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/mcp/{connector_id}/oauth/disconnect")
async def mcp_oauth_disconnect(
    connector_id: str,
    current_user: CurrentUser,
) -> dict:
    try:
        result = await disconnect_oauth(current_user["user_id"], connector_id)
        return {
            "status": "disconnected",
            "connector_id": connector_id,
            "remote_revocation": result.get("remote_revocation", "unknown"),
        }
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc

@router.put("/mcp/{connector_id}")
async def mcp_update(
    connector_id: str,
    body: McpConnectorCreate,
    current_user: CurrentUser,
) -> dict:
    try:
        client_info = None
        if body.oauth_client_id:
            client_info = OAuthClientInformationFull.model_validate(
                {
                    "client_id": body.oauth_client_id,
                    "client_secret": body.oauth_client_secret,
                    "issuer": body.oauth_issuer,
                    "client_name": body.name,
                    "application_type": "web",
                    "redirect_uris": [settings.mcp_oauth_redirect_uri],
                    "token_endpoint_auth_method": body.oauth_token_endpoint_auth_method,
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    "scope": body.oauth_scopes,
                }
            ).model_dump(mode="json")
        updated = await update_mcp_connector(
            current_user["user_id"],
            connector_id,
            name=body.name,
            endpoint=str(body.endpoint),
            auth_mode=body.auth_mode,
            bearer_token=body.bearer_token,
            custom_headers=body.custom_headers,
            oauth_scopes=body.oauth_scopes,
            oauth_client_info=client_info,
            enabled=body.enabled,
        )
        if not updated:
            raise HTTPException(404, "MCP connector not found.")
        return updated
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/mcp/{connector_id}/health-check")
async def mcp_health_check(
    connector_id: str,
    current_user: CurrentUser,
) -> dict:
    user_id = current_user["user_id"]
    started = perf_counter()
    try:
        connector = await get_mcp_connector(user_id, connector_id)
        if not connector:
            raise ValueError("MCP connector not found or disabled.")
        tools = await discover_tools(user_id, connector_id)
        google_workspace = is_google_workspace_mcp_endpoint(str(connector["endpoint"]))
        authorization_required = (
            google_workspace
            and connector.get("auth_mode") == "oauth"
            and not await mcp_oauth_is_authorized(user_id, connector_id)
        )
        await save_mcp_health_check(
            user_id,
            connector_id,
            status="authorization_required" if authorization_required else "healthy",
            latency_ms=int((perf_counter() - started) * 1000),
            transport="streamable_http",
            tool_count=len(tools),
        )
        return {
            "status": "authorization_required" if authorization_required else "healthy",
            "connector_id": connector_id,
            "tool_count": len(tools),
            "authorization_required": authorization_required,
        }
    except PermissionError:
        await save_mcp_health_check(
            user_id,
            connector_id,
            status="authorization_required",
            latency_ms=int((perf_counter() - started) * 1000),
        )
        return {
            "status": "authorization_required",
            "connector_id": connector_id,
        }
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except Exception as exc:
        # Every remote failure is a connector health result, not an API outage.
        # Never expose provider response bodies or credentials to the browser.
        category, message, http_status = _mcp_failure_details(exc)
        await save_mcp_health_check(
            user_id,
            connector_id,
            status="unhealthy",
            latency_ms=int((perf_counter() - started) * 1000),
            error_category=category,
            error_message=message,
            transport="streamable_http",
        )
        return {
            "status": "unhealthy",
            "connector_id": connector_id,
            "error_type": type(exc).__name__,
            "error_category": category,
            "error_message": message,
            "http_status": http_status or 502,
        }


@router.patch("/mcp/{connector_id}/enabled")
async def mcp_set_enabled(
    connector_id: str,
    current_user: CurrentUser,
    enabled: bool = Query(...),
) -> dict:
    updated = await set_mcp_connector_enabled(
        current_user["user_id"], connector_id, enabled
    )
    if not updated:
        raise HTTPException(404, "MCP connector not found.")
    return {"connector_id": connector_id, "enabled": enabled}


@router.delete("/mcp/{connector_id}")
async def mcp_remove(
    connector_id: str,
    current_user: CurrentUser,
) -> dict:
    removed = await delete_mcp_connector(current_user["user_id"], connector_id)
    if not removed:
        raise HTTPException(404, "MCP connector not found.")
    return {"status": "deleted", "connector_id": connector_id}


@router.get("/mcp/audit")
async def mcp_audit(
    current_user: CurrentUser,
    connector_id: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    try:
        entries = await list_mcp_tool_audit(
            current_user["user_id"],
            limit=limit,
            connector_id=connector_id,
        )
    except ValueError as exc:
        raise HTTPException(422, "Invalid connector_id.") from exc
    return {"entries": entries, "count": len(entries)}


@router.get("/mcp/{connector_id}/tools")
async def mcp_tools(
    connector_id: str,
    current_user: CurrentUser,
) -> dict:
    try:
        return {
            "tools": await discover_tools(
                current_user["user_id"],
                connector_id,
            )
        }
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        # Convert every upstream failure to a handled 502 so browsers retain
        # the connector diagnosis instead of reporting a generic CORS error.
        _category, message, _http_status = _mcp_failure_details(exc)
        raise HTTPException(502, message) from exc



@router.get("/mcp/{connector_id}/resources")
async def mcp_resources(
    connector_id: str,
    current_user: CurrentUser,
) -> dict:
    try:
        return {"resources": await discover_resources(current_user["user_id"], connector_id)}
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except Exception as exc:
        _category, message, _status = _mcp_failure_details(exc)
        raise HTTPException(502, message) from exc


@router.post("/mcp/{connector_id}/resources/read")
async def mcp_resource_read(
    connector_id: str,
    body: McpResourceRead,
    current_user: CurrentUser,
) -> dict:
    try:
        return {"result": await read_resource(current_user["user_id"], connector_id, body.uri)}
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        _category, message, _status = _mcp_failure_details(exc)
        raise HTTPException(502, message) from exc


@router.get("/mcp/{connector_id}/prompts")
async def mcp_prompts(
    connector_id: str,
    current_user: CurrentUser,
) -> dict:
    try:
        return {"prompts": await discover_prompts(current_user["user_id"], connector_id)}
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except Exception as exc:
        _category, message, _status = _mcp_failure_details(exc)
        raise HTTPException(502, message) from exc


@router.post("/mcp/{connector_id}/prompts/get")
async def mcp_prompt_get(
    connector_id: str,
    body: McpPromptGet,
    current_user: CurrentUser,
) -> dict:
    try:
        return {"result": await get_prompt(current_user["user_id"], connector_id, body.name, body.arguments)}
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        _category, message, _status = _mcp_failure_details(exc)
        raise HTTPException(502, message) from exc

@router.post("/mcp/{connector_id}/call")
async def mcp_call(
    connector_id: str,
    body: McpToolCall,
    current_user: CurrentUser,
) -> dict:
    try:
        return await call_tool(
            current_user["user_id"],
            connector_id,
            body.tool_name,
            body.arguments,
            body.confirmed,
        )
    except InvalidMcpToolArguments as exc:
        raise HTTPException(422, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
