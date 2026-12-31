# Buffer-first social workflow

Buffer is PAMASMMA's primary social publishing destination. The Social Command Center's Content tab now opens the Buffer Studio rather than the legacy Postiz content studio.

## Current behaviour

- Buffer is registered through the official remote MCP endpoint: `https://mcp.buffer.com/mcp`.
- The studio starts the existing PAMASMMA MCP OAuth flow and uses the encrypted, user-scoped connector credential store.
- After authorisation, PAMASMMA runs a health check and discovers the tools actually exposed to that Buffer account.
- The persona profile and saved brand voice are used by the existing content-generation endpoint to create editable, platform-oriented copy.
- The studio displays discovered Buffer tool names and their input schemas. A user selects a tool, supplies its arguments, and must confirm before the remote call is executed.
- PAMASMMA does not infer tool names or fabricate Buffer arguments. The available capabilities depend on Buffer's live MCP catalogue and account permissions.
- The user must verify the result in Buffer. A successful MCP response is not represented as proof of a post being published or scheduled.

## Required deployment and account setup

1. Deploy the PAMASMMA version containing this workflow.
2. Ensure the public MCP OAuth callback and client metadata settings are configured for the same deployment origin, and that the callback URL is HTTPS.
3. In the PAMASMMA Social Command Center, open Content and connect Buffer.
4. Complete Buffer's OAuth consent, return to PAMASMMA, then run Test connection.
5. Confirm the expected Buffer tools appear before attempting any write operation.

No Buffer access token is embedded in source code or committed to the repository. Users authorise their own Buffer account.

## Safety and limitations

- OAuth tokens remain server-side in the encrypted MCP credential store.
- Every remote tool call is made through PAMASMMA's existing MCP broker, audit path and explicit confirmation gate.
- Tool discovery is read-only. Draft creation, scheduling, publishing and media upload are exposed only if the connected Buffer server advertises those tools.
- The current studio intentionally uses a schema-driven action interface rather than guessing provider-specific argument shapes. This avoids sending malformed or unsafe payloads when Buffer changes its MCP tool schema.
- No post is auto-published by content generation.
- The existing Postiz API adapter is retained for backward compatibility but is no longer the primary content-studio interface. It is not required for the Buffer workflow.
- A live Buffer OAuth round-trip and a real account write cannot be truthfully certified by CI alone; they require a Buffer account and the deployment's configured public OAuth callback.
