"""Governed MCP bridge with persisted MCP SDK OAuth client support."""
import asyncio
import hashlib
import ipaddress
import json
import logging
import re
import socket
import ssl
import time
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, cast
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpcore2
import httpx2
from httpcore2._backends.anyio import AnyIOBackend as _AnyIOBackend2
from jsonschema import ValidationError as JSONSchemaValidationError
from jsonschema import validate as validate_json_schema
from mcp import Client
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider
from mcp.client.auth.utils import build_oauth_authorization_server_metadata_discovery_urls
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
)
from pydantic import AnyUrl

from app.config import get_settings
from app.integrations.mcp_provider_adapters import (
    is_google_workspace_mcp_endpoint,
    normalize_custom_mcp_headers,
)
from app.integrations.store import (
    clear_mcp_oauth_credentials,
    create_mcp_tool_audit,
    finish_mcp_tool_audit,
    get_mcp_connector,
    save_mcp_oauth_client_info,
    save_mcp_oauth_tokens,
    update_mcp_oauth_status,
    validate_mcp_endpoint,
)
from app.redis_client import cache_get, cache_pop, cache_set
from app.security.crypto import decrypt_secret

log = logging.getLogger(__name__)
settings = get_settings()
_OAUTH_KEY_PREFIX = "integration:mcp:oauth:"
_SPEND_GATED_MCP_HOSTS = {"mcp.runpod.io"}
_COMFY_CLOUD_HOSTS = {"cloud.comfy.org"}
_MUAPI_HOSTS = {"api.muapi.ai"}
_MUAPI_ACCOUNT_MUTATION_TOOLS = {
    "muapi_account_topup",
    "muapi_keys_create",
    "muapi_keys_delete",
}
_COMFY_CLOUD_FREE_TOOLS = {
    "search_templates",
    "search_models",
    "search_nodes",
    "estimate_credits",
    "get_usage_report",
    "get_billing_activity",
    "get_output",
}


def _comfy_cloud_tool_is_free(tool_name: str) -> bool:
    return tool_name in _COMFY_CLOUD_FREE_TOOLS

_oauth_tasks: dict[str, asyncio.Task[None]] = {}
_oauth_task_connectors: dict[str, tuple[str, str]] = {}


class InvalidMcpToolArguments(ValueError):
    """MCP call arguments do not match the currently discovered tool schema."""


def _oauth_registration_guidance() -> str:
    callback = settings.mcp_oauth_redirect_uri
    metadata_url = settings.mcp_oauth_client_metadata_url
    if metadata_url:
        return (
            f"Exact redirect URI: {callback}. PAMASMMA supports pre-registered "
            "clients, Client ID Metadata Documents (CIMD), and Dynamic Client "
            f"Registration (DCR) as a backwards-compatible fallback. Metadata URL: {metadata_url}."
        )
    return (
        f"Exact redirect URI: {callback}. PAMASMMA supports pre-registered "
        "clients and Client ID Metadata Documents (CIMD); Dynamic Client "
        "Registration (DCR) remains available as a backwards-compatible fallback. CIMD requires a public HTTPS metadata URL."
    )


def _exception_chain(exc: BaseException) -> list[BaseException]:
    """Return an exception and its nested causes without looping on cycles."""
    pending: list[BaseException] = [exc]
    chain: list[BaseException] = []
    seen: set[int] = set()
    while pending and len(chain) < 12:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        chain.append(current)
        nested = getattr(current, "exceptions", ())
        if isinstance(nested, (list, tuple)):
            pending.extend(item for item in nested if isinstance(item, BaseException))
        cause = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
        if isinstance(cause, BaseException):
            pending.append(cause)
    return chain


def _oauth_failure_details(exc: Exception) -> tuple[str, str, int | None]:
    """Map provider OAuth failures to safe, actionable client-facing guidance.

    Inspect wrapped SDK/HTTP exceptions as well as the outer exception, but
    never return provider response bodies or raw exception text to the browser.
    """
    chain = _exception_chain(exc)
    detail = " ".join(str(item).lower() for item in chain)
    error_types = " ".join(type(item).__name__.lower() for item in chain)
    status = None
    for item in chain:
        response = getattr(item, "response", None)
        candidate = getattr(response, "status_code", None)
        if isinstance(candidate, int):
            status = candidate
            break
    if status is None:
        match = re.search(r"\b(400|401|403|404|405|409|422|429|500|502|503|504)\b", detail)
        status = int(match.group(1)) if match else None

    if "mcp_allowed_hosts" in detail or "not in mcp_allowed_hosts" in detail:
        return (
            "legacy_egress_policy_error",
            "This error came from an older MCP host-allowlist path. Update the deployed PAMASMMA gateway and retry; do not weaken public-HTTPS, DNS, or private-network protections.",
            status,
        )
    if any(isinstance(item, TimeoutError) for item in chain):
        return (
            "oauth_flow_timeout",
            "The provider did not finish OAuth discovery or authorization before the flow expired. Retry and complete the provider approval promptly.",
            status,
        )
    if "registration" in error_types and status == 404:
        return (
            "registration_endpoint_unavailable",
            "This provider did not expose a usable dynamic client-registration endpoint. "
            "Create a pre-registered OAuth app and enter its client ID, client secret "
            "(if issued), exact authorization-server issuer, and the exact callback URL. "
            + _oauth_registration_guidance(),
            status,
        )
    if (
        "registration" in error_types
        and (status == 400 or "invalid_client_metadata" in detail)
    ):
        return (
            "client_metadata_rejected",
            "The provider rejected PAMASMMA's OAuth client metadata. Check that the "
            "provider app permits public web clients, PKCE, authorization-code and "
            "refresh-token grants, and the exact PAMASMMA callback URL. If the provider "
            "requires a pre-registered app, configure its issued client ID and secret.",
            status,
        )
    if "registration" in error_types:
        return (
            "registration_failed",
            "OAuth client registration failed. If the provider requires pre-registration, "
            "enter its client ID, client secret (if issued), exact issuer and callback URL. "
            + _oauth_registration_guidance(),
            status,
        )
    if (
        "protected resource metadata" in detail
        or "authorization server metadata" in detail
        or "metadata discovery" in detail
        or "well-known" in detail
    ):
        return (
            "oauth_metadata_discovery_failed",
            "PAMASMMA could not discover valid OAuth metadata for this MCP endpoint. "
            "Verify that the resource exposes RFC 9728 Protected Resource Metadata "
            "and that its authorization server exposes RFC 8414 or OpenID Connect "
            "discovery over public HTTPS.",
            status,
        )
    if (
        status in {405, 406, 415, 501}
        or "method not allowed" in detail
        or "unsupported media type" in detail
        or "not acceptable" in detail
    ):
        return (
            "unsupported_mcp_transport",
            "The endpoint did not accept PAMASMMA's Streamable HTTP MCP negotiation. "
            "Confirm that this URL is the provider's remote MCP endpoint, not its "
            "website or an ordinary REST API. Other transports require a compatible adapter.",
            status,
        )
    if "token" in error_types:
        return (
            "token_exchange_failed",
            "The provider did not complete the OAuth token exchange. Verify the app's "
            "client credentials, callback URL, issuer, PKCE and token-endpoint authentication method.",
            status,
        )
    # Providers expose different OAuth capabilities. Preserve a safe,
    # actionable failure category instead of collapsing every protocol error
    # into the same generic message. Only known error codes are surfaced; raw
    # provider response bodies and descriptions may contain sensitive data.
    oauth_error = str(
        getattr(exc, "error", None)
        or getattr(exc, "error_code", None)
        or getattr(exc, "oauth_error", None)
        or ""
    ).lower()
    diagnostic = f"{type(exc).__name__} {detail} {oauth_error}".lower()

    if "access_denied" in diagnostic or "user denied" in diagnostic or "authorization was declined" in diagnostic:
        return (
            "consent_denied",
            "The provider or user declined authorization. Confirm the correct account, workspace, organization and requested scopes, then approve the PAMASMMA consent screen.",
            status,
        )
    if "redirect_uri_mismatch" in diagnostic or "invalid_redirect_uri" in diagnostic or "redirect uri" in diagnostic:
        return (
            "redirect_uri_mismatch",
            "The callback URL registered with the provider does not exactly match PAMASMMA's MCP callback. Register the exact HTTPS MCP_OAUTH_REDIRECT_URI, including path, with no trailing-slash variation.",
            status,
        )
    if "invalid_client" in diagnostic or "unauthorized_client" in diagnostic or "client authentication" in diagnostic:
        return (
            "invalid_client",
            "The provider rejected the OAuth client. Verify the client ID, client secret, issuer, and token-endpoint authentication method. Use the provider's required method: none, client_secret_post, or client_secret_basic.",
            status,
        )
    if "invalid_scope" in diagnostic or "scope" in diagnostic and status in {400, 403}:
        return (
            "invalid_scope",
            "The provider rejected the requested scopes. Configure only scopes supported by that MCP service and enabled on its OAuth application, then reconnect.",
            status,
        )
    if "unsupported_grant_type" in diagnostic or "grant_type" in diagnostic:
        return (
            "unsupported_grant_type",
            "The provider does not accept the authorization-code or refresh-token grant requested by this client. Confirm its supported OAuth grants and MCP remote-auth requirements.",
            status,
        )
    if "code_verifier" in diagnostic or "code_challenge" in diagnostic or "pkce" in diagnostic:
        return (
            "pkce_rejected",
            "The provider rejected the PKCE authorization exchange. Confirm that the provider supports OAuth authorization-code flow with S256 PKCE for remote MCP clients.",
            status,
        )
    if (
        "issuer" in diagnostic
        and ("mismatch" in diagnostic or "different" in diagnostic or "does not match" in diagnostic)
    ) or (
        "authorization server" in diagnostic
        and ("mismatch" in diagnostic or "different" in diagnostic)
    ):
        return (
            "issuer_mismatch",
            "The authorization-server issuer returned during discovery or callback did not match the expected issuer. Verify the MCP server's protected-resource metadata and the configured provider issuer.",
            status,
        )
    if status in {400, 401, 403}:
        return (
            "provider_rejected_oauth_request",
            "The provider rejected PAMASMMA's OAuth request. Check its remote MCP OAuth support, app approval status, client registration mode, callback URL, scopes and token-endpoint authentication method.",
            status,
        )
    return (
        "authorization_failed",
        "The provider did not complete MCP OAuth. Confirm that this endpoint supports remote MCP OAuth 2.1, Protected Resource Metadata (RFC 9728), authorization-server metadata, authorization-code flow and S256 PKCE. If it requires a pre-registered app, enter its client ID, client secret (if issued), exact issuer and callback URL. Otherwise the provider must advertise a supported dynamic registration endpoint or Client ID Metadata Documents. "
        + _oauth_registration_guidance(),
        status,
    )



def _mcp_failure_details(exc: Exception) -> tuple[str, str, int | None]:
    """Classify remote MCP discovery failures without exposing provider secrets."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    status = status if isinstance(status, int) else None
    if status is None:
        match = re.search(r"\b(400|401|403|404|405|406|415|429|500|501|502|503|504)\b", str(exc))
        status = int(match.group(1)) if match else None
    parts: list[str] = []
    pending: list[BaseException] = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        parts.append(type(current).__name__ + " " + str(current).lower())
        nested = getattr(current, "exceptions", ())
        if isinstance(nested, (list, tuple)):
            pending.extend(item for item in nested if isinstance(item, BaseException))
        cause = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
        if isinstance(cause, BaseException):
            pending.append(cause)
    diagnostic = " ".join(parts)
    if status in {401, 403} or "unauthorized" in diagnostic or "forbidden" in diagnostic:
        return ("provider_auth_rejected", "The MCP provider rejected the supplied credentials. Re-authorize the connector or verify its bearer token and required scopes.", status)
    if status == 429 or "toomanyrequests" in diagnostic:
        return ("provider_rate_limited", "The MCP provider rate-limited discovery. Wait briefly and retry.", status)
    if status in {404, 405, 406, 415, 501} or any(term in diagnostic for term in ("method not allowed", "unsupported media type", "not acceptable")):
        return ("endpoint_or_transport_mismatch", "The configured URL did not accept Streamable HTTP MCP requests. Verify the provider's exact remote MCP endpoint; a website or ordinary REST URL is not sufficient.", status)
    if any(term in diagnostic for term in ("ssl", "certificate", "tls")):
        return ("tls_handshake_failed", "TLS negotiation with the MCP provider failed. Verify the endpoint certificate and public HTTPS configuration.", status)
    if any(term in diagnostic for term in ("timeout", "timed out")):
        return ("provider_timeout", "The MCP provider did not respond before the connection timed out. Retry later and check provider availability.", status)
    if any(term in diagnostic for term in ("dns", "name or service not known", "getaddrinfo")):
        return ("dns_resolution_failed", "PAMASMMA could not resolve the MCP provider hostname. Verify the endpoint hostname and public DNS.", status)
    if any(term in diagnostic for term in ("initialize", "protocolversion", "session")):
        return ("mcp_initialization_failed", "The provider did not complete MCP session initialization or protocol negotiation. Verify that it supports Streamable HTTP and a compatible MCP protocol version.", status)
    if any(term in diagnostic for term in ("listtools", "list_tools", "tool list")):
        return ("tool_discovery_failed", "The MCP session initialized, but the provider failed to return its tool list. Check provider permissions and tool-discovery support.", status)
    return ("mcp_remote_failure", "The remote MCP server failed during tool discovery. Verify its endpoint and authorization, then retry.", status)


def requires_confirmation(
    tool_name: str,
    annotations: dict[str, Any] | None = None,
) -> bool:
    """Require explicit confirmation for every remote MCP tool invocation.

    MCP ToolAnnotations are hints supplied by the remote server, not trustworthy
    authorization policy. They must never disable the confirmation boundary.
    """
    del tool_name, annotations
    return True


class _PersistentOAuthStorage:
    """MCP SDK token-storage adapter backed by encrypted PAMASMMA persistence."""

    def __init__(self, user_id: str, connector_id: str) -> None:
        self.user_id = user_id
        self.connector_id = connector_id

    async def get_tokens(self) -> OAuthToken | None:
        connector = await get_mcp_connector(self.user_id, self.connector_id)
        encrypted = connector.get("oauth_tokens_enc") if connector else None
        if not encrypted:
            return None
        # Do not reuse any token unless its persisted client registration has
        # an issuer binding. This also invalidates tokens created before SDK 2.2.0.
        client_info = await self.get_client_info()
        if not client_info or not getattr(client_info, "issuer", None):
            log.warning(
                "Ignoring MCP OAuth tokens without an issuer-bound client registration",
                extra={"connector_id": self.connector_id},
            )
            return None
        payload = decrypt_secret(encrypted)
        return OAuthToken.model_validate_json(payload)

    async def set_tokens(self, tokens: OAuthToken) -> None:
        await save_mcp_oauth_tokens(
            self.user_id,
            self.connector_id,
            tokens.model_dump(mode="json"),
        )

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        connector = await get_mcp_connector(self.user_id, self.connector_id)
        encrypted = connector.get("oauth_client_info_enc") if connector else None
        if not encrypted:
            return None
        payload = decrypt_secret(encrypted)
        client_info = OAuthClientInformationFull.model_validate_json(payload)
        # A registration created before issuer binding must not be reused. For
        # statically registered clients, the issuer is supplied at registration;
        # dynamic registrations are re-created by the SDK and bound automatically.
        if not getattr(client_info, "issuer", None):
            log.warning(
                "Ignoring legacy unbound MCP OAuth client registration",
                extra={"connector_id": self.connector_id},
            )
            return None
        return client_info

    async def set_client_info(
        self,
        client_info: OAuthClientInformationFull,
    ) -> None:
        await save_mcp_oauth_client_info(
            self.user_id,
            self.connector_id,
            client_info.model_dump(mode="json"),
        )


async def mcp_oauth_is_authorized(user_id: str, connector_id: str) -> bool:
    """Return whether an issuer-bound, decryptable OAuth token set is available."""
    return bool(await _PersistentOAuthStorage(user_id, connector_id).get_tokens())


def _oauth_client(
    connector: dict[str, Any],
    user_id: str,
    flow_id: str | None,
) -> OAuthClientProvider:
    """Build the official MCP SDK OAuth client with PAMASMMA-backed token storage."""
    callback_state: dict[str, str] = {}

    async def redirect_handler(authorization_url: str) -> None:
        # The provider controls this URL. Validate its scheme, hostname and DNS
        # destination before handing it to the user's browser.
        await _validate_public_mcp_url(authorization_url)
        if not flow_id:
            raise PermissionError(
                "MCP OAuth authorization is required. Start an authorization flow from Integrations."
            )
        state_values = parse_qs(urlparse(authorization_url).query).get("state", [])
        if not state_values or not state_values[0]:
            raise RuntimeError("MCP OAuth authorization URL omitted state.")
        state = state_values[0]
        callback_state["state"] = state
        await cache_set(
            f"{_OAUTH_KEY_PREFIX}pending:{state}",
            {
                "user_id": user_id,
                "connector_id": str(connector["id"]),
                "flow_id": flow_id,
                # OAuth client registration is persisted during discovery and
                # updates the row's updated_at timestamp. Bind callbacks to the
                # actual connector configuration instead of that mutable timestamp.
                "connector_config_fingerprint": _oauth_connector_config_fingerprint(connector),
            },
            ttl=settings.mcp_oauth_flow_timeout_seconds,
        )
        await cache_set(
            f"{_OAUTH_KEY_PREFIX}result:{flow_id}",
            {
                "status": "pending",
                "stage": "awaiting_user_authorization",
                "user_id": user_id,
                "connector_id": str(connector["id"]),
            },
            ttl=settings.mcp_oauth_flow_timeout_seconds,
        )
        await cache_set(
            f"{_OAUTH_KEY_PREFIX}ready:{flow_id}",
            {"authorization_url": authorization_url, "state": state},
            ttl=90,
        )

    async def callback_handler() -> AuthorizationCodeResult:
        state = callback_state.get("state")
        if not state:
            raise RuntimeError("MCP OAuth callback cannot be matched to an authorization state.")
        deadline = time.monotonic() + settings.mcp_oauth_flow_timeout_seconds
        while time.monotonic() < deadline:
            payload = await cache_pop(f"{_OAUTH_KEY_PREFIX}callback:{state}")
            if payload:
                if payload.get("error"):
                    raise RuntimeError("MCP OAuth authorization was declined or failed.")
                return AuthorizationCodeResult(
                    code=str(payload["code"]),
                    state=str(payload["state"]),
                    iss=str(payload["iss"]) if payload.get("iss") else None,
                )
            await asyncio.sleep(0.25)
        raise TimeoutError("MCP OAuth authorization expired before callback.")

    redirect_uri = settings.mcp_oauth_redirect_uri
    if settings.is_production and urlparse(redirect_uri).scheme != "https":
        raise ValueError("MCP_OAUTH_REDIRECT_URI must use HTTPS in production.")

    return OAuthClientProvider(
        server_url=connector["endpoint"],
        client_metadata=OAuthClientMetadata(
            client_name="PAMASMMA",
            scope=connector.get("oauth_scopes") or None,
            redirect_uris=[AnyUrl(redirect_uri)],
            # Render uses a remote browser redirect; local development uses a
            # loopback redirect and must retain native-client semantics.
            application_type=(
                "native"
                if urlparse(redirect_uri).hostname in {"localhost", "127.0.0.1", "::1"}
                else "web"
            ),
            # MCP connectors run as a browser-mediated public client. A provider-
            # issued confidential client is supplied through persisted client_info;
            # automatic DCR must not falsely request client_secret_post credentials.
            token_endpoint_auth_method="none",
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
        ),
        storage=_PersistentOAuthStorage(user_id, str(connector["id"])),
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
        client_metadata_url=settings.mcp_oauth_client_metadata_url,
    )


async def _resolve_public_mcp_target(url: str) -> tuple[str, str]:
    """Resolve a public HTTPS target once; return canonical host and pinned IP."""
    parsed = urlparse(url)
    host = validate_mcp_endpoint(url)
    port = parsed.port or 443
    try:
        records = await asyncio.to_thread(
            socket.getaddrinfo, host, port, type=socket.SOCK_STREAM
        )
    except OSError as exc:
        raise ValueError("MCP endpoint DNS resolution failed.") from exc
    addresses = list(dict.fromkeys(str(record[4][0]) for record in records))
    if not addresses:
        raise ValueError("MCP endpoint did not resolve to a public address.")
    for value in addresses:
        address = ipaddress.ip_address(value)
        if not address.is_global:
            raise ValueError(
                "MCP endpoint resolves to a private, local, link-local, or reserved address."
            )
    return host, addresses[0]


class _PinnedHost:
    """Fail-closed hostname-to-IP pin shared by the httpcore2 backend."""

    def __init__(self, hostname: str, resolved_ip: str) -> None:
        super().__init__()
        self.hostname = hostname.lower().rstrip(".")
        self.resolved_ip = resolved_ip

    def _pinned_host(self, host: str) -> str:
        if host.lower().rstrip(".") != self.hostname:
            raise RuntimeError("Pinned MCP transport refused an unexpected hostname.")
        return self.resolved_ip


class _PinnedAsyncBackend(_PinnedHost, _AnyIOBackend2):
    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> Any:
        return await super().connect_tcp(
            host=self._pinned_host(host),
            port=port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


class _PinnedAsyncHTTPTransport(httpx2.AsyncHTTPTransport):
    """One-host HTTPX2 transport pinned to an already validated IP."""

    def __init__(self, hostname: str, resolved_ip: str) -> None:
        self._pool = httpcore2.AsyncConnectionPool(
            ssl_context=ssl.create_default_context(),
            network_backend=_PinnedAsyncBackend(hostname, resolved_ip),
            http1=True,
            http2=False,
            retries=0,
            max_connections=20,
            max_keepalive_connections=5,
        )


class _McpPinnedTransport(httpx2.AsyncBaseTransport):
    """Route each MCP/OAuth hostname through its own DNS-pinned transport."""

    def __init__(self) -> None:
        self._transports: dict[str, _PinnedAsyncHTTPTransport] = {}
        self._lock = asyncio.Lock()

    async def handle_async_request(self, request: Any) -> Any:
        url = str(request.url)
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if not host:
            raise ValueError("MCP request target has no hostname.")
        async with self._lock:
            transport = self._transports.get(host)
            if transport is None:
                resolved_host, resolved_ip = await _resolve_public_mcp_target(url)
                if resolved_host != host:
                    raise ValueError("MCP request hostname normalization mismatch.")
                transport = _PinnedAsyncHTTPTransport(host, resolved_ip)
                self._transports[host] = transport
        return await transport.handle_async_request(request)

    async def aclose(self) -> None:
        transports = list(self._transports.values())
        self._transports.clear()
        await asyncio.gather(*(item.aclose() for item in transports))


async def _validate_public_mcp_url(url: str) -> None:
    """Validate a public HTTPS MCP/OAuth URL without opening a connection."""
    await _resolve_public_mcp_target(url)


async def _validate_mcp_request_target(request: Any) -> None:
    """Validate every MCP/OAuth request target before the pinned transport opens it."""
    await _validate_public_mcp_url(str(request.url))


def _pinned_httpx_client_factory(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
) -> httpx2.AsyncClient:
    """Create an HTTP client for legacy SSE while preserving DNS pinning and auth."""
    return httpx2.AsyncClient(
        headers=headers,
        auth=auth,
        timeout=timeout or httpx2.Timeout(30, read=300),
        follow_redirects=False,
        trust_env=False,
        transport=_McpPinnedTransport(),
        event_hooks={"request": [_validate_mcp_request_target]},
    )


async def _client(
    connector: dict[str, Any],
    user_id: str,
    oauth_flow_id: str | None = None,
    transport_mode: str = "streamable_http",
):
    await _validate_public_mcp_url(str(connector["endpoint"]))
    headers: dict[str, str] = {}
    auth = None
    auth_mode = str(connector.get("auth_mode") or "bearer")
    if auth_mode == "oauth":
        has_tokens = await mcp_oauth_is_authorized(user_id, str(connector["id"]))
        # Google Workspace explicitly permits unauthenticated tools/list. Do not
        # start OAuth just to probe discovery; OAuth is required for tools/call.
        use_oauth = (
            has_tokens
            or oauth_flow_id is not None
            or not is_google_workspace_mcp_endpoint(str(connector["endpoint"]))
        )
        if use_oauth:
            auth = _oauth_client(connector, user_id, oauth_flow_id)
    elif auth_mode == "bearer" and connector.get("bearer_token_enc"):
        headers["Authorization"] = (
            f"Bearer {decrypt_secret(connector['bearer_token_enc'])}"
        )
    encrypted_headers = connector.get("custom_headers_enc")
    if encrypted_headers:
        try:
            stored_headers = json.loads(decrypt_secret(encrypted_headers))
            headers.update(
                normalize_custom_mcp_headers(
                    stored_headers,
                    block_authorization=auth_mode in {"bearer", "oauth"},
                )
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("Stored custom MCP authentication headers are invalid; reconfigure this connector.") from exc
    elif auth_mode == "custom_headers":
        raise ValueError("Custom MCP authentication headers are missing; reconfigure this connector.")

    if transport_mode == "sse":
        # Legacy SSE uses a GET event stream plus POST message endpoint. Its
        # factory must use the same pinned transport and OAuth auth handler.
        return None, sse_client(
            connector["endpoint"],
            headers=headers,
            auth=auth,
            timeout=30,
            sse_read_timeout=300,
            httpx_client_factory=_pinned_httpx_client_factory,
        )

    http_client = _pinned_httpx_client_factory(
        headers=headers,
        auth=auth,
        timeout=httpx2.Timeout(30, read=300),
    )
    transport = streamable_http_client(
        connector["endpoint"],
        http_client=http_client,
    )
    return http_client, transport


def _is_transport_compatibility_error(
    exc: BaseException,
    endpoint: str,
) -> bool:
    """Fall back only when the MCP endpoint itself rejects HTTP transport negotiation."""
    chain = _exception_chain(exc)
    if any(
        any(marker in type(item).__name__.lower() for marker in ("oauth", "registration", "token"))
        for item in chain
    ):
        return False

    endpoint_url = urlparse(endpoint)
    unsupported_statuses = {404, 405, 406, 415, 501}
    for item in chain:
        response = getattr(item, "response", None)
        status = getattr(response, "status_code", None)
        request = getattr(response, "request", None)
        request_url = getattr(request, "url", None) or getattr(response, "url", None)
        if status in unsupported_statuses and request_url:
            failed_url = urlparse(str(request_url))
            same_endpoint = (
                failed_url.scheme == endpoint_url.scheme
                and failed_url.netloc == endpoint_url.netloc
                and failed_url.path.rstrip("/") == endpoint_url.path.rstrip("/")
            )
            if same_endpoint:
                return True
            continue

        detail = str(item).lower()
        if not request_url and any(
            marker in detail
            for marker in (
                "method not allowed",
                "unsupported media type",
                "not acceptable",
                "unsupported mcp transport",
            )
        ):
            return True
    return False


@asynccontextmanager
async def _connected_mcp_client(
    connector: dict[str, Any],
    user_id: str,
    oauth_flow_id: str | None = None,
):
    """Open Streamable HTTP first, then legacy SSE only when negotiation is rejected.

    Fallback happens only while establishing the session. Errors from tool calls
    are never replayed over another transport, preventing duplicate side effects.
    """
    for transport_mode in ("streamable_http", "sse"):
        http_client, transport = await _client(
            connector,
            user_id,
            oauth_flow_id,
            transport_mode=transport_mode,
        )
        stack = AsyncExitStack()
        try:
            if http_client is not None:
                await stack.enter_async_context(http_client)
            mcp = await stack.enter_async_context(Client(transport))
        except Exception as exc:
            await stack.aclose()
            if (
                transport_mode == "streamable_http"
                and _is_transport_compatibility_error(exc, str(connector["endpoint"]))
            ):
                log.info(
                    "MCP Streamable HTTP rejected; retrying legacy SSE",
                    extra={
                        "connector_id": str(connector["id"]),
                        "error_type": type(exc).__name__,
                    },
                )
                continue
            raise
        try:
            yield mcp
        finally:
            await stack.aclose()
        return


async def discover_tools(
    user_id: str,
    connector_id: str,
    oauth_flow_id: str | None = None,
) -> list[dict[str, Any]]:
    connector = await get_mcp_connector(user_id, connector_id)
    if not connector:
        raise ValueError("MCP connector not found or disabled.")
    has_tokens = (
        await mcp_oauth_is_authorized(user_id, str(connector_id))
        if connector.get("auth_mode") == "oauth"
        else False
    )
    if (
        connector.get("auth_mode") == "oauth"
        and not has_tokens
        and not is_google_workspace_mcp_endpoint(str(connector["endpoint"]))
        and not oauth_flow_id
    ):
        raise PermissionError("Authorize this MCP connector before discovering tools.")

    stage = "transport_setup"
    try:
        stage = "session_initialization"
        async with _connected_mcp_client(
            connector, user_id, oauth_flow_id
        ) as mcp:
            stage = "tool_discovery"
            result = await mcp.list_tools()
            return [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                }
                for tool in result.tools
            ]
    except Exception as exc:
        category, _safe_message, http_status = _mcp_failure_details(exc)
        try:
            exc.__dict__["_pamasmma_mcp_stage"] = stage
        except Exception:
            pass
        log.error(
            "MCP tool discovery failed stage=%s category=%s error_type=%s http_status=%s",
            stage,
            category,
            type(exc).__name__,
            http_status,
            extra={
                "connector_id": str(connector["id"]),
                "endpoint_host": urlparse(str(connector["endpoint"])).hostname,
                "stage": stage,
                "error_type": type(exc).__name__,
                "error_category": category,
                "http_status": http_status,
            },
        )
        raise


async def call_tool(
    user_id: str,
    connector_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    confirmed: bool = False,
) -> dict[str, Any]:
    connector = await get_mcp_connector(user_id, connector_id)
    if not connector:
        raise ValueError("MCP connector not found or disabled.")
    if (
        connector.get("auth_mode") == "oauth"
        and not await mcp_oauth_is_authorized(user_id, str(connector_id))
    ):
        raise PermissionError("Authorize this MCP connector before using its tools.")

    endpoint_host = (
        urlparse(str(connector.get("endpoint") or "")).hostname or ""
    ).rstrip(".").lower()
    if endpoint_host in _SPEND_GATED_MCP_HOSTS:
        await create_mcp_tool_audit(
            user_id=user_id,
            connector_id=str(connector["id"]),
            connector_name=str(connector["name"]),
            tool_name=tool_name,
            arguments=arguments,
            confirmation_required=True,
            confirmed=confirmed,
            status="blocked",
        )
        raise PermissionError(
            "RunPod MCP tool execution is disabled until provider-specific "
            "spend approval, resource limits, and teardown verification are enforced server-side."
        )

    if (
        endpoint_host in _MUAPI_HOSTS
        and tool_name in _MUAPI_ACCOUNT_MUTATION_TOOLS
    ):
        await create_mcp_tool_audit(
            user_id=user_id,
            connector_id=str(connector["id"]),
            connector_name=str(connector["name"]),
            tool_name=tool_name,
            arguments=arguments,
            confirmation_required=True,
            confirmed=confirmed,
            status="blocked",
        )
        raise PermissionError(
            "MuAPI account top-ups and API-key creation/deletion are disabled "
            "from PAMASMMA. Manage billing and keys directly with the provider."
        )

    if (
        endpoint_host in _COMFY_CLOUD_HOSTS
        and not _comfy_cloud_tool_is_free(tool_name)
    ):
        await create_mcp_tool_audit(
            user_id=user_id,
            connector_id=str(connector["id"]),
            connector_name=str(connector["name"]),
            tool_name=tool_name,
            arguments=arguments,
            confirmation_required=True,
            confirmed=confirmed,
            status="blocked",
        )
        raise PermissionError(
            "Comfy Cloud generation and workflow execution are disabled by the "
            "server-side no-paid-use policy. Only free discovery and usage-inspection "
            "tools are permitted."
        )

    async with _connected_mcp_client(connector, user_id) as mcp:
        listed = await mcp.list_tools()
        tool = next(
            (candidate for candidate in listed.tools if candidate.name == tool_name),
            None,
        )
        if tool is None:
            raise ValueError("MCP tool is not present in the connector's current tool list.")

        raw_tool = (
            tool.model_dump(mode="json", by_alias=True)
            if hasattr(tool, "model_dump")
            else {}
        )
        annotations = raw_tool.get("annotations") if isinstance(raw_tool, dict) else {}
        if not isinstance(annotations, dict):
            annotations = {}

        input_schema = getattr(tool, "input_schema", None)
        if isinstance(input_schema, dict):
            try:
                validate_json_schema(instance=arguments, schema=input_schema)
            except JSONSchemaValidationError as exc:
                audit_id = await create_mcp_tool_audit(
                    user_id=user_id,
                    connector_id=str(connector["id"]),
                    connector_name=str(connector["name"]),
                    tool_name=tool_name,
                    arguments=arguments,
                    confirmation_required=True,
                    confirmed=False,
                    status="blocked",
                )
                log.warning(
                    "MCP tool call blocked by input validation",
                    extra={
                        "user_id": user_id,
                        "connector_id": str(connector["id"]),
                        "tool_name": tool_name,
                        "audit_id": audit_id,
                    },
                )
                raise InvalidMcpToolArguments(
                    "MCP tool arguments do not match the discovered input schema."
                ) from exc

        confirmation_required = requires_confirmation(tool_name, annotations)
        if confirmation_required and not confirmed:
            await create_mcp_tool_audit(
                user_id=user_id,
                connector_id=str(connector["id"]),
                connector_name=str(connector["name"]),
                tool_name=tool_name,
                arguments=arguments,
                confirmation_required=True,
                confirmed=False,
                status="blocked",
            )
            raise PermissionError(
                "This MCP tool is not explicitly known to be read-only. "
                "Explicit confirmation is required."
            )

        # Persist the invocation record before allowing any external side effect.
        audit_id = await create_mcp_tool_audit(
            user_id=user_id,
            connector_id=str(connector["id"]),
            connector_name=str(connector["name"]),
            tool_name=tool_name,
            arguments=arguments,
            confirmation_required=confirmation_required,
            confirmed=confirmed,
            status="started",
        )
        started_at = time.monotonic()
        try:
            result = await mcp.call_tool(tool_name, arguments)
        except Exception as exc:
            try:
                await finish_mcp_tool_audit(
                    user_id=user_id,
                    audit_id=audit_id,
                    status="failed",
                    duration_ms=int((time.monotonic() - started_at) * 1000),
                    error_type=type(exc).__name__,
                )
            except Exception as audit_exc:
                log.error(
                    "Could not finalize failed MCP audit record",
                    extra={
                        "audit_id": audit_id,
                        "error_type": type(audit_exc).__name__,
                    },
                )
            raise

        content = [
            item.model_dump(mode="json")
            if hasattr(item, "model_dump")
            else str(item)
            for item in result.content
        ]
        result_payload = {
            "content": content,
            "structured_content": result.structured_content,
            "is_error": bool(getattr(result, "isError", False)),
        }
        is_error = result_payload["is_error"]
        audit_status = "recorded"
        try:
            await finish_mcp_tool_audit(
                user_id=user_id,
                audit_id=audit_id,
                status="failed" if is_error else "succeeded",
                duration_ms=int((time.monotonic() - started_at) * 1000),
                result=result_payload,
                error_type="MCPToolResultError" if is_error else None,
            )
        except Exception as audit_exc:
            # The external operation already ran; do not induce a duplicate by
            # failing the response solely because final audit persistence failed.
            audit_status = "completion_pending_reconciliation"
            log.error(
                "MCP result returned but audit finalization failed",
                extra={
                    "audit_id": audit_id,
                    "error_type": type(audit_exc).__name__,
                },
            )

        return {
            **result_payload,
            "audit_id": audit_id,
            "audit_status": audit_status,
            "source": "mcp_external",
            "trusted": False,
            "confirmation_required": confirmation_required,
        }



async def _run_oauth_flow(user_id: str, connector_id: str, flow_id: str) -> None:
    try:
        await discover_tools(user_id, connector_id, oauth_flow_id=flow_id)
        await cache_set(
            f"{_OAUTH_KEY_PREFIX}result:{flow_id}",
            {
                "status": "connected",
                "stage": "tool_discovery_complete",
                "user_id": user_id,
                "connector_id": connector_id,
            },
            ttl=600,
        )
    except Exception as exc:
        error_type = type(exc).__name__
        chain_types = [type(item).__name__ for item in _exception_chain(exc)][:8]
        category, safe_message, http_status = _oauth_failure_details(exc)
        stage = str(getattr(exc, "_pamasmma_mcp_stage", "oauth_client_or_discovery"))
        log.warning(
            "MCP OAuth flow failed stage=%s category=%s error_type=%s error_chain=%s http_status=%s",
            stage,
            category,
            error_type,
            ",".join(chain_types),
            http_status,
            extra={
                "connector_id": connector_id,
                "error_type": error_type,
                "category": category,
                "http_status": http_status,
                "stage": stage,
                "error_chain": chain_types,
            },
        )
        try:
            await update_mcp_oauth_status(user_id, connector_id, "error")
        except ValueError:
            pass
        await cache_set(
            f"{_OAUTH_KEY_PREFIX}result:{flow_id}",
            {
                "status": "failed",
                "stage": stage,
                "category": category,
                "error_type": error_type,
                "error_chain": chain_types,
                "http_status": http_status,
                "message": safe_message,
                "user_id": user_id,
                "connector_id": connector_id,
            },
            ttl=600,
        )


async def begin_oauth_authorization(user_id: str, connector_id: str) -> dict[str, Any]:
    connector = await get_mcp_connector(user_id, connector_id)
    if not connector:
        raise ValueError("MCP connector not found or disabled.")
    if connector.get("auth_mode") != "oauth":
        raise ValueError("This connector is configured for bearer-token authentication, not OAuth.")
    validate_mcp_endpoint(str(connector["endpoint"]))

    flow_id = uuid4().hex
    await cache_set(
        f"{_OAUTH_KEY_PREFIX}result:{flow_id}",
        {
            "status": "pending",
            "stage": "discovering_authorization_server",
            "user_id": user_id,
            "connector_id": connector_id,
        },
        ttl=settings.mcp_oauth_flow_timeout_seconds,
    )
    await cache_set(
        f"{_OAUTH_KEY_PREFIX}active:{user_id}:{connector_id}",
        {"flow_id": flow_id},
        ttl=settings.mcp_oauth_flow_timeout_seconds,
    )
    task = asyncio.create_task(_run_oauth_flow(user_id, connector_id, flow_id))
    _oauth_tasks[flow_id] = task
    _oauth_task_connectors[flow_id] = (user_id, connector_id)

    def _cleanup_oauth_task(_task: asyncio.Task[None]) -> None:
        _oauth_tasks.pop(flow_id, None)
        _oauth_task_connectors.pop(flow_id, None)

    task.add_done_callback(_cleanup_oauth_task)

    deadline = time.monotonic() + min(45, settings.mcp_oauth_flow_timeout_seconds)
    while time.monotonic() < deadline:
        ready = await cache_pop(f"{_OAUTH_KEY_PREFIX}ready:{flow_id}")
        if ready:
            return {
                "status": "authorization_required",
                "flow_id": flow_id,
                "authorization_url": ready["authorization_url"],
                "callback_url": settings.mcp_oauth_redirect_uri,
                "client_metadata_url": settings.mcp_oauth_client_metadata_url,
            }
        result = await cache_get(f"{_OAUTH_KEY_PREFIX}result:{flow_id}")
        # The initial "pending" record only means the flow was queued. Returning
        # it here races the background discovery task and prevents the browser
        # from ever receiving the provider authorization URL. Only return a
        # terminal result; the redirect handler publishes the URL via "ready".
        if isinstance(result, dict) and result.get("status") in {"connected", "failed"}:
            return cast(dict[str, Any], result)
        await asyncio.sleep(0.2)
    raise TimeoutError("MCP server did not complete OAuth discovery in time.")


def _oauth_connector_config_fingerprint(connector: dict[str, Any]) -> str:
    """Fingerprint OAuth-relevant connector settings without mutable token metadata."""
    config = {
        "id": str(connector.get("id") or ""),
        "name": str(connector.get("name") or ""),
        "endpoint": str(connector.get("endpoint") or ""),
        "auth_mode": str(connector.get("auth_mode") or ""),
        "oauth_scopes": str(connector.get("oauth_scopes") or ""),
        "enabled": bool(connector.get("enabled", True)),
        # Hash the encrypted custom-header blob; never place credential material
        # in OAuth state or logs. OAuth registration/token columns are excluded.
        "custom_headers_enc": str(connector.get("custom_headers_enc") or ""),
    }
    payload = json.dumps(config, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


async def receive_oauth_callback(
    code: str | None,
    state: str,
    issuer: str | None,
    error: str | None,
) -> dict[str, Any]:
    pending = await cache_pop(f"{_OAUTH_KEY_PREFIX}pending:{state}")
    if not pending:
        raise ValueError("MCP OAuth state is invalid, expired, or already used.")
    flow_id = str(pending.get("flow_id") or "")
    # A callback can land on a different Render instance from the one
    # running the SDK coroutine. The durable, one-time state record is the
    # authority; process-local task dictionaries are not.
    cancelled = await cache_get(f"{_OAUTH_KEY_PREFIX}cancelled:{flow_id}")
    if cancelled:
        raise ValueError("MCP OAuth flow was cancelled; start a new authorization.")

    # A connector may be disabled, deleted, or reconfigured while the user is
    # approving the provider grant. Bind the callback to the exact connector
    # revision that initiated authorization, not merely its reusable ID.
    connector = await get_mcp_connector(
        str(pending.get("user_id") or ""),
        str(pending.get("connector_id") or ""),
    )
    if not connector:
        raise ValueError("MCP OAuth connector is disabled or no longer exists.")

    # Bind the authorization response to the issuer that created this connector's
    # OAuth client. The optional RFC 9207 issuer value is untrusted input; accepting
    # a different issuer would permit authorization-server mix-up.
    client_info_enc = connector.get("oauth_client_info_enc")
    if issuer and client_info_enc:
        try:
            client_info = OAuthClientInformationFull.model_validate_json(
                decrypt_secret(client_info_enc)
            )
        except Exception as exc:
            raise ValueError(
                "Stored MCP OAuth client registration is invalid; reconnect the provider."
            ) from exc
        expected_issuer = getattr(client_info, "issuer", None)
        if expected_issuer and issuer != str(expected_issuer):
            raise ValueError(
                "MCP OAuth callback issuer does not match the connector's registered authorization server."
            )

    expected_fingerprint = str(pending.get("connector_config_fingerprint") or "")
    if expected_fingerprint:
        if expected_fingerprint != _oauth_connector_config_fingerprint(connector):
            raise ValueError("MCP OAuth connector configuration changed; start a new authorization.")
    else:
        # Compatibility for a short-lived flow created by an older application
        # instance before this fingerprint was introduced.
        expected_updated_at = str(pending.get("connector_updated_at") or "")
        current_updated_at = (
            connector["updated_at"].isoformat()
            if hasattr(connector.get("updated_at"), "isoformat")
            else str(connector.get("updated_at") or "")
        )
        if expected_updated_at and current_updated_at != expected_updated_at:
            raise ValueError("MCP OAuth connector state changed; start a new authorization.")

    callback: dict[str, Any] = {"state": state, "iss": issuer}
    if error or not code:
        callback["error"] = error or "missing_code"
    else:
        callback["code"] = code
    await cache_set(f"{_OAUTH_KEY_PREFIX}callback:{state}", callback, ttl=90)
    await cache_set(
        f"{_OAUTH_KEY_PREFIX}result:{flow_id}",
        {
            "status": "pending",
            "stage": "exchanging_token",
            "user_id": pending["user_id"],
            "connector_id": pending["connector_id"],
        },
        ttl=settings.mcp_oauth_flow_timeout_seconds,
    )
    return {
        "flow_id": pending["flow_id"],
        "connector_id": pending["connector_id"],
        "status": "callback_received",
    }


async def get_oauth_flow_status(
    user_id: str,
    connector_id: str,
    flow_id: str,
) -> dict[str, Any]:
    """Return a non-secret OAuth flow result scoped to its initiating owner."""
    result = await cache_get(f"{_OAUTH_KEY_PREFIX}result:{flow_id}")
    if not isinstance(result, dict):
        return {
            "status": "pending",
            "connector_id": connector_id,
            "callback_url": settings.mcp_oauth_redirect_uri,
            "client_metadata_url": settings.mcp_oauth_client_metadata_url,
            "registration_methods": [
                "pre_registered_client",
                *(
                    ["client_id_metadata_document"]
                    if settings.mcp_oauth_client_metadata_url
                    else []
                ),
                "dynamic_client_registration",
            ],
        }
    if (
        result.get("user_id") != user_id
        or str(result.get("connector_id")) != connector_id
    ):
        raise ValueError("MCP OAuth flow not found.")
    return {
        key: result[key]
        for key in ("status", "stage", "category", "error_type", "message")
        if key in result
    } | {
        "connector_id": connector_id,
        "callback_url": settings.mcp_oauth_redirect_uri,
        "client_metadata_url": settings.mcp_oauth_client_metadata_url,
        "registration_methods": [
            "pre_registered_client",
            *(
                ["client_id_metadata_document"]
                if settings.mcp_oauth_client_metadata_url
                else []
            ),
            "dynamic_client_registration",
        ],
    }


async def _revoke_mcp_oauth_grant(
    user_id: str,
    connector: dict[str, Any],
) -> str:
    """Revoke the provider grant when RFC 7009 metadata exposes an endpoint."""
    storage = _PersistentOAuthStorage(user_id, str(connector["id"]))
    client_info = await storage.get_client_info()
    tokens = await storage.get_tokens()
    if not client_info or not tokens:
        return "not_connected"
    issuer = str(getattr(client_info, "issuer", "") or "")
    if not issuer:
        return "unsupported"

    try:
        metadata: OAuthMetadata | None = None
        urls = build_oauth_authorization_server_metadata_discovery_urls(
            issuer,
            str(connector["endpoint"]),
        )
        async with httpx2.AsyncClient(
            transport=_McpPinnedTransport(),
            follow_redirects=False,
            trust_env=False,
            timeout=httpx2.Timeout(20),
        ) as client:
            for metadata_url in urls:
                response = await client.get(metadata_url)
                if response.status_code != 200:
                    continue
                candidate = OAuthMetadata.model_validate_json(response.content)
                if str(candidate.issuer) != issuer:
                    log.warning(
                        "MCP OAuth revocation metadata issuer mismatch",
                        extra={"connector_id": str(connector["id"])},
                    )
                    return "failed"
                metadata = candidate
                break

            if not metadata or not metadata.revocation_endpoint:
                return "unsupported"

            endpoint = str(metadata.revocation_endpoint)
            await _validate_public_mcp_url(endpoint)
            refresh_token = getattr(tokens, "refresh_token", None)
            token_value = str(refresh_token or tokens.access_token)
            token_hint = "refresh_token" if refresh_token else "access_token"
            form = {
                "token": token_value,
                "token_type_hint": token_hint,
                "client_id": client_info.client_id,
            }
            auth = None
            auth_method = str(
                getattr(client_info, "token_endpoint_auth_method", None)
                or connector.get("oauth_token_endpoint_auth_method")
                or ("client_secret_post" if client_info.client_secret else "none")
            )
            supported_methods = metadata.revocation_endpoint_auth_methods_supported
            if supported_methods and auth_method not in supported_methods:
                if "none" in supported_methods:
                    auth_method = "none"
                elif (
                    client_info.client_secret
                    and "client_secret_basic" in supported_methods
                ):
                    auth_method = "client_secret_basic"
                elif (
                    client_info.client_secret
                    and "client_secret_post" in supported_methods
                ):
                    auth_method = "client_secret_post"
                else:
                    return "unsupported"
            if auth_method == "client_secret_basic" and client_info.client_secret:
                auth = (client_info.client_id, client_info.client_secret)
            elif auth_method == "client_secret_post" and client_info.client_secret:
                form["client_secret"] = client_info.client_secret
            elif auth_method != "none":
                return "unsupported"

            response = await client.post(endpoint, data=form, auth=auth)
            if response.status_code == 200:
                return "revoked"
            log.warning(
                "MCP OAuth remote revocation was rejected",
                extra={
                    "connector_id": str(connector["id"]),
                    "http_status": response.status_code,
                },
            )
            return "failed"
    except Exception as exc:
        log.warning(
            "MCP OAuth remote revocation failed",
            extra={
                "connector_id": str(connector["id"]),
                "error_type": type(exc).__name__,
            },
        )
        return "failed"


async def disconnect_oauth(user_id: str, connector_id: str) -> dict[str, str]:
    # Persist cancellation so a callback routed to another API instance
    # cannot revive a connector after it has been disconnected.
    active = await cache_get(f"{_OAUTH_KEY_PREFIX}active:{user_id}:{connector_id}")
    flow_id = str(active.get("flow_id")) if isinstance(active, dict) and active.get("flow_id") else None
    if flow_id:
        await cache_set(
            f"{_OAUTH_KEY_PREFIX}cancelled:{flow_id}",
            {"cancelled": True},
            ttl=settings.mcp_oauth_flow_timeout_seconds,
        )
    for local_flow_id, owner in list(_oauth_task_connectors.items()):
        if owner == (user_id, connector_id):
            task = _oauth_tasks.get(local_flow_id)
            if task and not task.done():
                task.cancel()
            _oauth_tasks.pop(local_flow_id, None)
            _oauth_task_connectors.pop(local_flow_id, None)
    connector = await get_mcp_connector(user_id, connector_id)
    remote_revocation = "not_connected"
    try:
        if connector:
            remote_revocation = await _revoke_mcp_oauth_grant(user_id, connector)
    finally:
        # Local disconnection is authoritative even if the provider is offline
        # or the request is cancelled while remote revocation is in flight.
        await clear_mcp_oauth_credentials(user_id, connector_id)
    return {"remote_revocation": remote_revocation}


async def registry_search(
    query: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(20)) as client:
        response = await client.get(
            "https://registry.modelcontextprotocol.io/v0.1/servers",
            params={
                "search": query,
                "version": "latest",
                "limit": min(limit, 100),
            },
        )
    response.raise_for_status()
    payload = cast(dict[str, Any], response.json())
    return cast(list[dict[str, Any]], payload.get("servers", []))
