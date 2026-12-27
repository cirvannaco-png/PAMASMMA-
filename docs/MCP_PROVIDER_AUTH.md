# MCP provider authentication guide

PAMASMMA does not force every remote MCP provider through one authentication method. Choose the method the provider actually supports.

| Provider | PAMASMMA connection method | Notes |
|---|---|---|
| GitHub remote MCP | Fine-grained PAT as Bearer token | GitHub remote OAuth for custom hosts requires a host-registered GitHub App or OAuth App. Use a least-privilege PAT instead of assuming DCR. |
| Apify | Public discovery (no auth), OAuth via DCR, or API token | Use `https://mcp.apify.com?tools=search-actors,fetch-actor-details,search-apify-docs,fetch-apify-docs` for free discovery-only tools. Actor execution and storage require OAuth or a Bearer API token and can consume Apify usage. |
| Buffer | OAuth via DCR; API-token fallback | Official endpoint: `https://mcp.buffer.com/mcp`. Buffer's API token can have account-wide reach; keep explicit approval for writes. |
| Hugging Face | User access token as Bearer | Official endpoint: `https://huggingface.co/mcp`. The `?login` URL is a browser sign-in path for compatible clients; do not put tokens in URLs. |
| Figma | Not currently connectable from PAMASMMA | Figma's remote MCP currently allows only clients in its official catalog. A new client must join the waitlist and receive approval. |
| Sentry | OAuth | Already verified connected in the current deployment. |
| Google Drive / Calendar | Pre-registered Google OAuth client | Requires Google Cloud OAuth credentials and enabled MCP APIs. Do not retry generic DCR without those credentials. |

## Repairing existing failed connectors

Authentication mode is stored with each connector. Changing the recommended profile does not mutate an existing connector. For an old connector configured with the wrong mode:

1. Disable or remove the failed connector in PAMASMMA.
2. Select the provider's **Configure** option in Recommended MCP connections.
3. Confirm the endpoint and authentication mode shown in the form.
4. Enter any provider token directly into PAMASMMA's encrypted credential field. Never paste tokens into chat or append them to endpoint URLs.
5. Add the connector, authorize if OAuth is selected, then run tool discovery.
6. Test with a read-only tool before enabling write-capable workflows.

Do not bypass provider consent, disable TLS validation, or relax PAMASMMA's private-network egress protections. A provider restriction is not an OAuth bug that can safely be bypassed.
