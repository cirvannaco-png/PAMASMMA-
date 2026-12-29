# MCP provider authentication guide

PAMASMMA does not force every remote MCP provider through one authentication method. Choose the method the provider actually supports.

| Provider / server type | PAMASMMA connection method | Notes |
|---|---|---|
| Any standards-compatible remote MCP | Auto-negotiated Streamable HTTP, with legacy HTTP+SSE fallback | Add a public HTTPS endpoint. PAMASMMA validates DNS/IP destinations and pins outbound connections. Unknown providers are not rejected merely because they are absent from the curated catalog. |
| OAuth-protected MCP | Pre-registered client, Client ID Metadata Document (CIMD), then DCR compatibility fallback | OAuth must be supported by the authorization server. PAMASMMA validates PKCE/state, issuer, callback and token binding. Providers that require a registered application must issue credentials to the PAMASMMA client. |
| Bearer/API-token MCP | Encrypted Bearer credential | Use the provider-issued token with the narrowest available scopes. |
| API-key/custom-header MCP | Encrypted custom HTTP headers | Choose **Custom HTTP headers** and enter a JSON object such as `{"X-API-Key":"provider-issued-key"}` or `{"Authorization":"Basic …"}`. Transport-managed headers cannot be overridden. |
| Public MCP | No authentication | Only for endpoints explicitly designed to be public. |
| GitHub remote MCP | Fine-grained PAT as Bearer token | GitHub remote OAuth for custom hosts requires a host-registered GitHub App or OAuth App. Use least-privilege scopes. |
| Apify | Public discovery, OAuth, or API token | Use `https://mcp.apify.com?tools=search-actors,fetch-actor-details,search-apify-docs,fetch-apify-docs` for free discovery-only tools. Actor execution and storage can consume Apify usage. |
| Buffer | OAuth or API-token fallback | Official endpoint: `https://mcp.buffer.com/mcp`. Buffer API tokens can have broad account reach; keep explicit approval for writes. |
| Hugging Face | User access token as Bearer | Official endpoint: `https://huggingface.co/mcp`. Do not place tokens in URLs. |
| Figma | Provider-approved client | Figma's client approval policy cannot be bypassed by a generic MCP gateway. |
| HubSpot | Pre-registered OAuth client | PAMASMMA validates HubSpot's required client ID, secret, issuer and token-authentication method in its provider adapter. |
| Google Workspace MCP | Pre-registered Google OAuth client | Requires enabled Google MCP APIs and an OAuth client configured for PAMASMMA's exact callback URI. |

## Repairing existing failed connectors

Authentication mode is stored with each connector. Changing the recommended profile does not mutate an existing connector. For an old connector configured with the wrong mode:

1. Disable or remove the failed connector in PAMASMMA.
2. Select the provider's **Configure** option in Recommended MCP connections.
3. Confirm the endpoint and authentication mode shown in the form.
4. Enter any provider token directly into PAMASMMA's encrypted credential field. Never paste tokens into chat or append them to endpoint URLs.
5. Add the connector, authorize if OAuth is selected, then run tool discovery.
6. Test with a read-only tool before enabling write-capable workflows.

Do not bypass provider consent, disable TLS validation, or relax PAMASMMA's private-network egress protections. A provider restriction is not an OAuth bug that can safely be bypassed.
