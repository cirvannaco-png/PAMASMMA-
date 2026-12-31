"""Provider-specific validation and reusable authentication profiles for remote MCPs.

The generic connection path stays provider-neutral. Only providers with hard
requirements receive a dedicated adapter; unknown hosts remain connectable
through standard MCP authentication and the user's own endpoint configuration.
"""
import dataclasses
import re
from urllib.parse import urlparse

_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_GOOGLE_WORKSPACE_MCP_HOSTS = {
    "gmailmcp.googleapis.com",
    "drivemcp.googleapis.com",
    "docsmcp.googleapis.com",
    "sheetsmcp.googleapis.com",
    "slidesmcp.googleapis.com",
    "calendarmcp.googleapis.com",
    "chatmcp.googleapis.com",
    "tasksmcp.googleapis.com",
    "people.googleapis.com",
}


def is_google_workspace_mcp_endpoint(endpoint: str) -> bool:
    """Identify Google's documented Workspace MCP endpoints, not arbitrary Google APIs."""
    parsed = urlparse(endpoint)
    host = (parsed.hostname or "").lower().rstrip(".")
    return (
        parsed.scheme == "https"
        and host in _GOOGLE_WORKSPACE_MCP_HOSTS
        and parsed.path.startswith("/mcp/")
    )


_BLOCKED_CUSTOM_HEADERS = {
    "accept",
    "connection",
    "content-length",
    "content-type",
    "expect",
    "host",
    "keep-alive",
    "mcp-protocol-version",
    "mcp-session-id",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


def normalize_custom_mcp_headers(
    headers: object,
    *,
    block_authorization: bool = False,
) -> dict[str, str]:
    """Validate user-provided HTTP headers without allowing transport overrides."""
    if not isinstance(headers, dict) or not headers:
        raise ValueError("Custom-header authentication requires at least one HTTP header.")
    if len(headers) > 20:
        raise ValueError("A maximum of 20 custom MCP headers is supported.")

    normalized: dict[str, str] = {}
    seen: set[str] = set()
    for raw_name, raw_value in headers.items():
        if not isinstance(raw_name, str) or not isinstance(raw_value, str):
            raise ValueError("Custom MCP header names and values must be strings.")
        name = raw_name.strip()
        lowered = name.lower()
        if not name or not _HEADER_NAME.fullmatch(name):
            raise ValueError(f"Invalid custom MCP header name: {raw_name!r}.")
        if lowered in _BLOCKED_CUSTOM_HEADERS:
            raise ValueError(f"The {name} header is managed by PAMASMMA's MCP transport.")
        if block_authorization and lowered == "authorization":
            raise ValueError("The Authorization header is managed by the selected Bearer/OAuth authentication mode.")
        if lowered in seen:
            raise ValueError("Custom MCP header names must be unique, ignoring case.")
        if not raw_value or len(raw_value) > 8192:
            raise ValueError(f"The {name} header value must contain 1–8192 characters.")
        if any(ord(char) < 32 or ord(char) == 127 for char in raw_value):
            raise ValueError(f"The {name} header value contains a prohibited control character.")
        seen.add(lowered)
        normalized[name] = raw_value
    return normalized


@dataclasses.dataclass(frozen=True)
class McpProviderAdapter:
    """A narrow provider override layered on top of generic MCP support."""

    provider_id: str
    hostnames: tuple[str, ...]
    required_auth_mode: str | None = None
    requires_client_id: bool = False
    requires_client_secret: bool = False
    required_issuer: str | None = None
    required_token_endpoint_auth_method: str | None = None

    def matches(self, hostname: str) -> bool:
        host = hostname.lower().rstrip(".")
        return any(host == domain or host.endswith("." + domain) for domain in self.hostnames)

    def validate(
        self,
        *,
        auth_mode: str,
        oauth_client_id: str | None,
        oauth_client_secret: str | None,
        oauth_issuer: str | None,
        oauth_token_endpoint_auth_method: str,
    ) -> None:
        if self.required_auth_mode and auth_mode != self.required_auth_mode:
            raise ValueError(
                f"{self.provider_id} MCP requires {self.required_auth_mode.upper()} authentication."
            )
        if (
            self.requires_client_id
            and self.requires_client_secret
            and (not oauth_client_id or not oauth_client_secret)
        ):
            raise ValueError(
                f"{self.provider_id} requires a pre-registered MCP connector client ID and secret."
            )
        if self.requires_client_id and not oauth_client_id:
            raise ValueError(
                f"{self.provider_id} requires a pre-registered MCP connector client ID."
            )
        if self.requires_client_secret and not oauth_client_secret:
            raise ValueError(
                f"{self.provider_id} requires a pre-registered MCP connector client secret."
            )
        if self.required_issuer and oauth_issuer != self.required_issuer:
            raise ValueError(
                f"{self.provider_id}'s OAuth issuer must be exactly {self.required_issuer}."
            )
        if (
            self.required_token_endpoint_auth_method
            and oauth_token_endpoint_auth_method != self.required_token_endpoint_auth_method
        ):
            raise ValueError(
                f"{self.provider_id} requires "
                f"{self.required_token_endpoint_auth_method} token endpoint authentication."
            )


MCP_PROVIDER_ADAPTERS: tuple[McpProviderAdapter, ...] = (
    McpProviderAdapter(
        provider_id="HubSpot",
        hostnames=("mcp.hubspot.com",),
        required_auth_mode="oauth",
        requires_client_id=True,
        requires_client_secret=True,
        required_issuer="https://mcp.hubspot.com",
        required_token_endpoint_auth_method="client_secret_post",
    ),
)


def get_mcp_provider_adapter(endpoint: str) -> McpProviderAdapter | None:
    hostname = (urlparse(endpoint).hostname or "").lower().rstrip(".")
    return next((adapter for adapter in MCP_PROVIDER_ADAPTERS if adapter.matches(hostname)), None)


def validate_mcp_provider_auth(
    *,
    endpoint: str,
    auth_mode: str,
    oauth_client_id: str | None,
    oauth_client_secret: str | None,
    oauth_issuer: str | None,
    oauth_token_endpoint_auth_method: str,
) -> McpProviderAdapter | None:
    """Apply only the auth constraints explicitly required by a known provider."""
    adapter = get_mcp_provider_adapter(endpoint)
    if adapter:
        adapter.validate(
            auth_mode=auth_mode,
            oauth_client_id=oauth_client_id,
            oauth_client_secret=oauth_client_secret,
            oauth_issuer=oauth_issuer,
            oauth_token_endpoint_auth_method=oauth_token_endpoint_auth_method,
        )
    return adapter
