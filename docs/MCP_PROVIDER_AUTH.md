# MCP provider authentication guide

PAMASMMA does not force every remote MCP provider through one authentication method. Choose the method the provider actually supports.

| Provider / server type | PAMASMMA connection method | Notes |
|---|---|---|
| Any standards-compatible remote MCP | Streamable HTTP, with guarded legacy HTTP+SSE fallback | Unknown providers are not rejected for being absent from PAMASMMA's curated catalog. Add a public HTTPS endpoint; the gateway performs DNS/IP validation and pins outbound requests. |
| OAuth-protected MCP | Pre-registered client, Client ID Metadata Document (CIMD), and DCR compatibility fallback | The provider decides which method it supports. PAMASMMA validates issuer, callback, state, PKCE and resource-bound tokens; provider application approval cannot be bypassed. |
| API-key/custom-header MCP | Encrypted custom HTTP headers | Use a JSON header map such as `{"X-API-Key":"provider-key"}` or the provider's documented authorization header. PAMASMMA blocks transport-managed headers and header injection. |
| Public MCP | No authentication | Only use for endpoints explicitly intended to be public. |
| OAuth scopes | Per-connector scope list | Optional, validated and persisted per MCP connector. Use exact provider-documented tokens; the Buffer preset requests publishing, ideas, account, assets and refresh-token scopes but excludes engagement scopes unavailable to App Clients. |
| GitHub remote MCP | Fine-grained PAT as Bearer token | GitHub remote OAuth for custom hosts requires a host-registered GitHub App or OAuth App. Use a least-privilege PAT instead of assuming DCR. |
| Apify | Public discovery (no auth), OAuth via DCR, or API token | Use `https://mcp.apify.com?tools=search-actors,fetch-actor-details,search-apify-docs,fetch-apify-docs` for free discovery-only tools. Actor execution and storage require OAuth or a Bearer API token and can consume Apify usage. |
| Buffer | Pre-registered OAuth App Client (preferred for PAMASMMA until DCR is verified); API-token fallback | Official endpoint: `https://mcp.buffer.com/mcp`; authorization-server issuer: `https://auth.buffer.com`. Create an App Client in Buffer Settings → API → App Clients, register PAMASMMA's exact callback shown in Integrations, then enter the issued client ID and secret in PAMASMMA using `client_secret_post`. Buffer documents DCR for generic MCP clients, but PAMASMMA's observed registration attempt returned `400 invalid_client_metadata`; do not retry blind DCR until a conformance test passes. Buffer API keys are account-wide; use only for a trusted founder-owned connection and retain approval for every write. |
| Hugging Face | User access token as Bearer | Official endpoint: `https://huggingface.co/mcp`. The `?login` URL is a browser sign-in path for compatible clients; do not put tokens in URLs. |
| Figma | Not currently connectable from PAMASMMA | Figma's remote MCP currently allows only clients in its official catalog. A new client must join the waitlist and receive approval. |
| Sentry | OAuth | Already verified connected in the current deployment. |
| Google Drive / Calendar | Pre-registered Google OAuth client | Requires Google Cloud OAuth credentials and enabled MCP APIs. Do not retry generic DCR without those credentials. |

## Supported MCP transports

PAMASMMA prefers Streamable HTTP. If the MCP endpoint itself rejects that transport during session establishment, PAMASMMA can fall back to legacy HTTP+SSE. For a legacy SSE server, enter the exact SSE endpoint URL supplied by its provider (often a path such as `/sse`). OAuth authorization-server errors do not trigger transport fallback, and PAMASMMA never retries a tool invocation over a second transport.

## Buffer registration recovery

1. In Buffer, open Settings → API → App Clients and create a PAMASMMA client.
2. Add the exact callback URL displayed in PAMASMMA Integrations. The production callback currently configured is `https://pamasmma-api-free.onrender.com/api/v1/integrations/mcp/oauth/cimd/callback`; do not substitute a guessed URL or add a trailing slash.
3. Copy the issued client ID and client secret into the Buffer OAuth preset in PAMASMMA. Keep the token endpoint authentication method at `client_secret_post` unless Buffer's client metadata explicitly specifies otherwise.
4. Use the exact issuer `https://auth.buffer.com`. Authorize, then verify that PAMASMMA reports connected and discovers Buffer tools before enabling write workflows.
5. If using a personal API token instead, choose the Buffer API-token fallback and store it only in PAMASMMA's encrypted bearer-token field. This credential reaches the whole Buffer account and is not equivalent to per-user OAuth consent.

## Repairing existing failed connectors

Authentication mode is stored with each connector. Changing the recommended profile does not mutate an existing connector. For an old connector configured with the wrong mode:

1. Disable or remove the failed connector in PAMASMMA.
2. Select the provider's **Configure** option in Recommended MCP connections.
3. Confirm the endpoint and authentication mode shown in the form.
4. Enter any provider token directly into PAMASMMA's encrypted credential field. Never paste tokens into chat or append them to endpoint URLs.
5. Add the connector, authorize if OAuth is selected, then run tool discovery.
6. Test with a read-only tool before enabling write-capable workflows.


For OAuth providers that require explicit permissions, enter the exact space-separated scope tokens in the connector form. PAMASMMA normalizes and validates the list, stores it with the connector, and includes it in both the registered-client metadata and the MCP OAuth authorization metadata. Request the least privilege needed; providers remain authoritative for available scopes and consent.
Do not bypass provider consent, disable TLS validation, or relax PAMASMMA's private-network egress protections. A provider restriction is not an OAuth bug that can safely be bypassed.
