# PAMASMMA Infrastructure Manager

## ChatGPT plugin

The private Plugin Creator package is published as:

- Plugin: `pamasmma-infrastructure-manager`
- Version: `1.0.1`
- Plugin ID: `plugins_6b2e7c5a588c8191a70927c61984f1ac`
- URL: https://chatgpt.com/plugins/plugins_6b2e7c5a588c8191a70927c61984f1ac

The ChatGPT package supplies PAMASMMA-specific operating policy and uses the connected Render app for live Render operations. It contains no Render API key.

## PAMASMMA connector setup

PAMASMMA already has a governed MCP connector UI and API. The Render profile is discoverable as `render-infrastructure` and uses:

- Endpoint: `https://mcp.render.com/mcp`
- Authentication: bearer token
- Provider: Render's official hosted MCP server

The owner must create a Render API key and enter it directly into PAMASMMA's authenticated Integrations page. Do not send the key through chat, commit it, or expose it in browser storage. Render's documentation describes the official endpoint and API-key authentication: https://render.com/docs/mcp-server.

Before the first live connection, verify that the deployment's exact-host MCP allowlist includes `mcp.render.com`. The existing `MCP_ALLOWED_HOSTS` variable name is present on the Render API service, but its value is intentionally not read or changed here. Any allowlist change must be made in a staging environment first.

## Fixed operating scope

- Render workspace: `PAMASMMA_FREE`
- Backend: `pamasmma-api-free` (Free plan)
- Frontend: `pamasmma-web-free` (Free plan)
- Official Render MCP endpoint: `https://mcp.render.com/mcp`

Every remote MCP invocation remains behind PAMASMMA's explicit confirmation and audit flow. Read-only inspection is the default. Deploys, environment changes, plan changes, resource creation/deletion, and traffic changes require a fresh approval for the exact target and action.

## Staging and production boundary

At implementation time, the selected Render workspace contains only the existing frontend and API services. Both services have Render PR previews disabled. There is no independent staging API service in this workspace. Therefore, this change is validated through the isolated GitHub PR CI pipeline; it is not a live staging deployment and must not be deployed to the existing production API merely to claim staging validation.

No production service settings, secrets, database, plan, deploy, or traffic were changed while preparing this integration.
