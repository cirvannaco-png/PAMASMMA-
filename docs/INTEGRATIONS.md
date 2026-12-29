# PAMASMMA Integrations

## Google Workspace

PAMASMMA supports a user-authorized Google connection with Gmail and Drive read/write operations. OAuth tokens are encrypted at rest and refresh tokens remain server-side.

The configured OAuth request uses Gmail gmail.modify and Drive drive scopes, plus OpenID identity scopes. Google documents gmail.modify as allowing reading, composing and sending mail; Drive drive permits full Drive file management. These are sensitive/restricted permissions and public deployments may require Google's OAuth verification and, for restricted data handling, additional security assessment.

Endpoints:
- GET /api/v1/integrations/google/start
- GET /api/v1/integrations/google/callback
- Gmail list/get/send under /api/v1/integrations/google/{account_id}/gmail/...
- Drive list/get/upload/delete under /api/v1/integrations/google/{account_id}/drive/...

## MCP connector fabric

Migration `026` adds encrypted custom HTTP-header authentication; migration `027` adds optional per-connector OAuth scope requests.

PAMASMMA can register owner-authorized remote MCP servers per user, discover their tools, search the official MCP Registry, and invoke selected tools. The gateway opens Streamable HTTP first and automatically falls back to legacy HTTP+SSE only when the initial transport negotiation is rejected. It does not retry or replay a tool invocation over a second transport.

Every remote MCP tool invocation requires explicit confirmation before execution. PAMASMMA does not treat registry presence or remote tool annotations as a security approval: a registry entry is discovery metadata, and annotations are hints rather than trustworthy authorization policy. The official registry exposes an unauthenticated, read-only discovery API under /v0.1/servers.

Authentication modes are public/no-auth, Bearer/API token, OAuth, and encrypted custom HTTP headers. OAuth connectors can also carry a validated, provider-specific space-separated scope list, persisted per connector and supplied to the authorization request. Custom headers support provider-specific schemes such as X-API-Key and Basic authorization without exposing values in connector-list APIs. Transport-managed headers cannot be overridden. These modes cannot bypass provider authentication, application registration, account approval, scopes, or terms.

The connector uses the official MCP Python SDK v2 with Streamable HTTP and the deprecated legacy HTTP+SSE client transport for backward compatibility. A provider adapter registry holds only genuinely provider-specific constraints (currently including HubSpot's pre-registered OAuth requirements); all other public HTTPS MCP hosts remain eligible for owner-configured connections. Endpoint and OAuth request destinations are DNS-validated and pinned to public IPs, TLS verification stays on, and redirects are constrained by the SDK and gateway policy.

PAMASMMA remains model-provider neutral: OpenAI-compatible, Anthropic and local providers can consume the normalized MCP capability layer.

## Curated MCP connection catalog

PAMASMMA now exposes a curated discovery catalog at /api/v1/integrations/mcp/recommended. The initial catalog covers GitHub, GitLab, Google Workspace, Notion, Slack, Linear, Jira, Sentry, Grafana, HubSpot, Figma, Canva, Google Analytics 4, Google Search Console, Apify and Buffer.

The catalog is not an auto-installer. Registry presence is discovery metadata only. A user or operator must still select the server endpoint, authenticate it, satisfy provider scopes and approvals, and explicitly enable the resulting connector.

The catalog prioritizes integrations that fit PAMASMMA's operating surface: personal assistant, executive operations, marketing, customer support, content creation, relationship management, knowledge and observability.

The Awesome MCP directory search endpoint is backed by the mcpHQ JSON catalogue (`https://mcphq.org/api/servers.json`) and cached briefly by the backend. It is a discovery index, not an authorization source. Remote HTTPS entries can use the gateway's supported HTTP transports. Local stdio servers require a separately managed, user-controlled bridge/runtime; the hosted Render service does not execute arbitrary provider commands or binaries. See https://github.com/mcpHQ/awesome-mcp-servers.

Open Generative AI is represented by the `open-generative-ai` profile, which connects to the separate MuAPI hosted MCP endpoint `https://api.muapi.ai/mcp` using a user-supplied Bearer API key. Generation may consume paid credits. PAMASMMA blocks MuAPI billing top-ups and API-key create/delete tools server-side; the owner must manage account billing directly with MuAPI. See [media-generation-provider-integration.md](./media-generation-provider-integration.md).

OpenMontage is not listed as a hosted remote MCP connector because upstream is a local agent-operated video-production toolkit. A stdio/local MCP can be reached through a separately managed, user-controlled bridge; PAMASMMA on Render Free does not spawn arbitrary user commands. Media Studio documents the local hand-off procedure in [OPENMONTAGE_LOCAL_RUNTIME.md](./OPENMONTAGE_LOCAL_RUNTIME.md).

Google Workspace is already implemented natively for Gmail and Drive. The Google Workspace MCP profile is an optional expansion path for Calendar, Docs and Sheets. Avoid enabling duplicate permission surfaces without a deliberate reason.

The official MCP Registry supports remote Streamable HTTP servers through the remotes property. PAMASMMA remains compatible with that transport, while treating every remote endpoint and credential as independently governed.

## Registry-verified MCP profiles — October 2026

The following requested connections are represented as governed discovery profiles. Registry identity is recorded for operator review; it is not an authorization grant.

| Service | MCP Registry server | Verified version |
|---|---|---:|
| Google Workspace expansion | `com.proscendia/google-workspace` | 1.0.0 |
| Notion | `com.notion/mcp` | 1.0.1 |
| Slack | `com.mcparmory/slack` | 1.0.1 |
| Linear | `app.linear/linear` | 1.0.1 |
| Sentry | `io.github.getsentry/sentry-mcp` | 0.41.0 |
| HubSpot | `io.github.mindstone/mcp-server-hubspot` | 0.4.1 |
| Figma | `com.figma.mcp/mcp` | 1.0.3 |
| Canva | `com.canva.mcp/mcp` | 1.0.0 |
| Buffer | `com.buffer/mcp` | Official remote MCP endpoint; no registry version asserted |
| Google Analytics 4 | `com.getmcpads/google-analytics` | 2.0.1 |
| Google Search Console | `com.getmcpads/google-search-console` | 2.0.1 |
| Jira | `io.github.proprock/jira-mini-mcp` | 1.3.0 |
| Grafana | `io.github.grafana/mcp-grafana` | 1.6.0 |
| Apify | `com.apify/apify-mcp-server` | 0.17.4 |

Google Workspace already has a native PAMASMMA OAuth path for Gmail and Drive. The MCP profile is therefore treated as an expansion path for broader Workspace services, rather than an instruction to duplicate existing credential surfaces.

The catalog intentionally separates **discoverable**, **connected**, and **enabled** states. No listed MCP server is automatically connected, trusted, or granted write access.


## MCP OAuth lifecycle and egress policy

PAMASMMA now offers three authentication modes per MCP connector:

- **No authentication (public MCP)** for endpoints explicitly intended for unauthenticated public access. This skips OAuth discovery and client registration entirely; it does not grant access to private provider resources.
- **Bearer token / API token** for an operator-supplied provider token.
- **MCP OAuth** through the official MCP Python SDK `OAuthClientProvider`. It uses protected-resource and authorization-server discovery, PKCE/state handling, authorization-code exchange, persisted client registration metadata, token refresh and issuer checks provided by the SDK.

OAuth access/refresh token data and OAuth client registration information are encrypted at rest with PAMASMMA's existing secret-encryption boundary. Plain credentials are never returned by connector-list APIs. The transient authorization code, SDK state, issuer and connector/user association are stored in the Redis-backed single-use callback flow with a bounded expiry. In multi-instance production the API and OAuth flow workers must share the configured Redis-compatible store.

Endpoints:

- `POST /api/v1/integrations/mcp/{connector_id}/oauth/start` — initiate an OAuth flow and return an authorization URL.
- `GET /api/v1/integrations/mcp/oauth/cimd/callback` — receive the authorization-server callback, validated against the SDK-generated state and issuer.
- `POST /api/v1/integrations/mcp/{connector_id}/oauth/disconnect` — clear PAMASMMA's locally stored OAuth tokens while retaining encrypted OAuth client-registration metadata for reconnect. This does not revoke the remote authorization-server grant; use the provider's account-security page for remote grant revocation where available.

Configure `MCP_OAUTH_REDIRECT_URI` to the exact public HTTPS callback URL registered with the authorization server. PAMASMMA supports pre-registered clients, MCP Dynamic Client Registration, and Client ID Metadata Documents (CIMD) when the provider advertises support. For CIMD, the callback path includes `/cimd/` so the authorization server can use issuer identification. PAMASMMA displays the deployment's exact callback and public client-metadata URL in Integrations.

### First-party Google Workspace OAuth setup

Google's hosted Workspace MCP servers do not support OAuth Dynamic Client Registration. Register a Google Cloud OAuth 2.0 Web application client, enable the required Workspace APIs and MCP services, and register this exact callback URI:

`https://pamasmma-api-free.onrender.com/api/v1/integrations/mcp/oauth/cimd/callback`

Outbound requests to Google's authorization and token hosts (`accounts.google.com` and `oauth2.googleapis.com`) are subject to the same HTTPS, DNS/IP and redirect validation as the MCP endpoint. PAMASMMA does not require operators to pre-enumerate every public provider hostname. PAMASMMA must be configured with the registered client ID and secret before Google Workspace OAuth can complete. The user must still consent to the requested scopes; tool discovery alone does not mean the connection is authorized.

### Outbound MCP endpoint controls

MCP registration and every MCP tool invocation validate the target endpoint. PAMASMMA accepts arbitrary public HTTPS hostnames rather than requiring a fixed `MCP_ALLOWED_HOSTS` list. It requires HTTPS on port 443, rejects embedded URL credentials/fragments and non-canonical IPv4 literals, and blocks localhost, internal hostnames, and private/loopback/link-local/reserved IP literals. DNS is resolved and public addresses are pinned for outbound connections to reduce DNS-rebinding and SSRF risk. Redirects are disabled; OAuth metadata, authorization and token destinations are independently validated and must also resolve to public addresses. This makes custom public MCP endpoints easy to add without trusting arbitrary network destinations.

MCP tool invocation is fail-closed: every remote tool requires explicit confirmation. The server-provided `readOnlyHint`, `destructiveHint` and `openWorldHint` fields may inform display/risk context but never bypass approval, because remote annotations are untrusted.


## Provider endpoint profiles

The Integrations page exposes an explicit **Configure** action for known Streamable HTTP endpoints. Selecting an endpoint only pre-fills the connection form; it does not connect or authorize it. The operator must confirm the hostname allowlist, select the appropriate auth mode, provide registered OAuth credentials when required, add the connector, and then explicitly start authorization.

| Service | Remote endpoint profile | Auth / prerequisites |
|---|---|---|
| Google Workspace expansion | Google Calendar `https://calendarmcp.googleapis.com/mcp/v1`; Docs `https://docsmcp.googleapis.com/mcp/v1`; Sheets `https://sheetsmcp.googleapis.com/mcp/v1`; Slides `https://slidesmcp.googleapis.com/mcp/v1`; Chat `https://chatmcp.googleapis.com/mcp/v1`; People `https://people.googleapis.com/mcp/v1` | Google requires Workspace API enablement and a registered OAuth client ID/secret. Gmail and Drive remain available through PAMASMMA's existing native integration, so don't connect duplicate paths without a reason. |
| Notion | `https://mcp.notion.com/mcp` | Authorize the specific workspace and required pages. Confirm the currently supported OAuth registration mode for the Notion account. |
| Slack | `https://mcp.slack.com/mcp` | Pre-register a Slack OAuth app/client; Slack remote MCP does not support dynamic client registration. Use the exact redirect URI and minimum scopes. |
| Linear | `https://mcp.linear.app/mcp` | OAuth authorization is required; server behavior determines whether dynamic registration can be used or pre-registered client information is needed. |
| Sentry | `https://mcp.sentry.dev/mcp` | Authorize the intended Sentry organization/project and restrict tool permissions. |
| HubSpot | `https://mcp.hubspot.com` | Create a HubSpot MCP Auth App with client ID/secret. HubSpot requires OAuth with PKCE. |
| Figma | `https://mcp.figma.com/mcp` | Sign in to Figma and confirm the organization's account/client access eligibility before rollout. |
| Canva | `https://api.canva.com/connect/v1/mcp` | Official Canva Connect MCP endpoint. Requires a Canva developer app with MCP enabled, registered OAuth redirect URI and user authorization. Do not use the retired waitlist endpoint. |
| Buffer | `https://mcp.buffer.com/mcp` | OAuth or a personal Buffer API key as `Authorization: Bearer`. For PAMASMMA, use the bearer-token mode to avoid dynamic client registration. Treat as critical risk: connector access spans the account's organizations/channels; require explicit confirmation and audit for all writes. |
| Jira / Atlassian | `https://mcp.atlassian.com/v2/mcp` | Authorize the intended Atlassian site(s) and Jira product; use least privilege. |
| Grafana Cloud | `https://mcp.grafana.com/mcp/<YOUR-STACK>.grafana.net` | Hosted Grafana Cloud endpoint with OAuth 2.1. Replace the placeholder with the real stack host. Self-hosted Grafana needs its own MCP server deployed behind an approved HTTPS endpoint. |
| Apify | `https://mcp.apify.com` | Supports OAuth or an Apify API token. Enforce execution, data-volume and spend limits for Actors. |
| Google Analytics 4 | No first-party Google-hosted remote MCP endpoint confirmed in this catalog. | Select an independently reviewed third-party MCP server or deploy a PAMASMMA-managed adapter using Google Analytics APIs. Verify its source and permissions before use. |
| Google Search Console | No first-party Google-hosted remote MCP endpoint confirmed in this catalog. | Select an independently reviewed third-party MCP server or deploy a PAMASMMA-managed adapter using Search Console APIs. Verify its source and permissions before use. |
| Hugging Face | `https://huggingface.co/mcp` | Official MCP accepts a Hugging Face user access token as a Bearer token; the interactive `?login` URL is an alternative. Use a least-privilege token and observe ZeroGPU quotas. |

Provider endpoints and auth requirements change independently of PAMASMMA. The table is an operational starting point; verify the current provider registration and access requirements before production enablement.

### Registered OAuth client fields

When adding an OAuth connector, PAMASMMA accepts a pre-registered `oauth_client_id`, an optional provider-issued `oauth_client_secret`, and the token-endpoint authentication method (`none`, `client_secret_post`, or `client_secret_basic`). Client information and tokens are encrypted at rest. These fields support servers that do not offer dynamic client registration; leaving the client ID blank delegates registration to the MCP SDK/server only when that server explicitly supports it.

### Production outbound policy

`MCP_ALLOWED_HOSTS` is not required for ordinary public MCP connections in this implementation. PAMASMMA instead validates every target at registration and request time, requires public HTTPS on port 443, resolves and pins public IP addresses, blocks private/internal destinations, and disables redirects. This permits user-selected public MCP hosts while preserving SSRF protections. Private/local MCP servers require a separately designed authenticated bridge; do not weaken the public outbound policy to reach them.

### Operational status

A profile in the catalog means only that PAMASMMA has a reviewed discovery record. A service is **not connected** until the user's connector has been registered; it is **not authenticated** until the provider's OAuth or token exchange succeeds; and it is **not production-ready** until scopes, provider-side approval, allowlisting, tool-level policy and end-to-end tests are complete. In particular, Google Analytics 4 and Search Console remain provider-adapter choices rather than claimed official hosted integrations.


## MCP Tool Audit

Each tool execution creates a durable audit record before a tool capable of side effects is invoked. The audit records the authenticated PAMASMMA user, connector, tool name, status, whether confirmation was required/provided, timing, error class, and SHA-256 fingerprints of arguments/results. It does **not** persist raw tool arguments, raw tool results, or connector tokens.

- `GET /api/v1/integrations/mcp/audit?limit=50` returns audit entries for the current authenticated user; optional `connector_id` narrows the view.
- `POST /api/v1/integrations/mcp/{connector_id}/health-check` performs live tool discovery and reports healthy, authorization-required, or unhealthy status without exposing provider response bodies.
- `DELETE /api/v1/integrations/mcp/{connector_id}` removes the user's connector and encrypted credentials. Audit history is retained; the connector foreign key is nulled on deletion.

Tool calls are fail-closed for authorization: PAMASMMA requires explicit confirmation for every remote MCP invocation and never uses remote annotations or tool names to waive it. Tool arguments are validated against the latest discovered JSON Schema before execution. External MCP tool output is returned with `source="mcp_external"` and `trusted=false` so downstream cognitive systems can handle it as untrusted evidence.

The audit row is persisted in `pamasmma_mcp_tool_audit` before an external call. If the provider action succeeds but final audit update fails, the tool result is still returned with `audit_status="completion_pending_reconciliation"` to avoid prompting unsafe duplicate retries; the stale `started` row remains available for operator reconciliation.


## HubSpot remote MCP (pre-registered OAuth)

HubSpot's remote CRM MCP server is `https://mcp.hubspot.com`. It uses OAuth 2.1 authorization-code flow with PKCE S256 and requires a HubSpot-issued MCP connector/Auth App. HubSpot's documented setup provides a client ID and client secret; do not expect anonymous DCR to create credentials for this provider.

In HubSpot, open **Development → MCP Connectors** (some account UIs/documentation label this MCP Auth Apps), create a connector, and register the exact PAMASMMA callback shown below. Copy the generated client ID and client secret from the connector details.

Production:
- MCP endpoint: `https://mcp.hubspot.com`
- Authorization-server issuer: `https://mcp.hubspot.com`
- OAuth token endpoint authentication: `client_secret_post`
- Redirect URI: `https://pamasmma-api-free.onrender.com/api/v1/integrations/mcp/oauth/cimd/callback`

Staging:
- MCP endpoint: `https://mcp.hubspot.com`
- Authorization-server issuer: `https://mcp.hubspot.com`
- OAuth token endpoint authentication: `client_secret_post`
- Redirect URI: `https://pamasmma-api-staging-free.onrender.com/api/v1/integrations/mcp/oauth/cimd/callback`

In PAMASMMA Integrations, choose **Use HubSpot OAuth preset**, enter the HubSpot-issued client ID and secret, keep token endpoint authentication set to **Client secret in POST body**, and add the connector. Then choose **Authorize connection**, sign in to HubSpot, select the account, and approve the requested permissions. After connection, discover tools and verify `get_user_details`.

The client secret is stored encrypted by PAMASMMA. Do not paste it into chat, source control, logs, or public issue reports. HubSpot's permissions and the signed-in user's account permissions govern what the resulting tools can read or change. Treat write-capable tools as external side effects and review PAMASMMA's confirmation prompt before execution.

HubSpot's official setup and authentication requirements:
- https://developers.hubspot.com/docs/apps/developer-platform/build-apps/integrate-with-the-remote-hubspot-mcp-server
- https://developers.hubspot.com/docs/apps/developer-platform/build-apps/create-a-custom-mcp-connector


## Public MCP and Awesome MCP discovery

PAMASMMA supports three explicit remote MCP authentication modes:

- `none`: only for a provider endpoint intentionally exposed without authentication.
- `bearer`: for provider-issued API/access tokens, encrypted at rest and scoped to the owning PAMASMMA user.
- `oauth`: for MCP servers using OAuth authorization.

The Integrations page includes an Awesome MCP server directory backed by the mcpHQ JSON catalogue (`https://mcphq.org/api/servers.json`). It is a discovery source, not an execution runtime or trust authority. Search results show provider, transport, auth, pricing and source metadata. Only entries advertising a remote Streamable HTTP endpoint can be prefilled into the connector form. Local `stdio` servers are displayed as discovery-only because PAMASMMA's Render Free API does not launch arbitrary local processes or install third-party packages.

A catalogue entry marked `auth: none` may preselect public/no-auth mode. Missing or ambiguous auth metadata must never be interpreted as public access. Every endpoint still passes PAMASMMA's HTTPS, DNS/IP, redirect and outbound-request validation before connection. Catalogue membership does not imply that an endpoint is safe, available, free, or officially operated by its listed project. The user must review the provider's own documentation and grant explicit permission before adding it.

Public mode removes only the provider login requirement. PAMASMMA founder authentication, per-user connector ownership, audit records, input-schema validation, outbound network protections and explicit confirmation for actions that may write or otherwise have side effects remain enabled. Public endpoints should be treated as untrusted and rate-limited; no-auth is not a reason to allow unrestricted tool execution.


The mcpHQ catalogue is published as static JSON without an API key or rate limit and is MIT-licensed. PAMASMMA consumes it as a discovery index only; the catalogue's own quality review and listing are not a substitute for validating the live endpoint, its ownership, its current availability, or the permissions requested at connection time.
