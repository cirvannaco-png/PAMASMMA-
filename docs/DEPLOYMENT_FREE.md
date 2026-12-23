# PAMASMMA free Render deployment

This is an **alternative blueprint**. It deliberately does not modify `render.yaml`, which currently provisions paid Render services. It is intended for a fresh Render workspace. The current live deployment already uses the `pamasmma-api-free` and `pamasmma-web-free` service names; do not create a second copy of these services. For the existing workspace, use this file as a configuration reference and update the existing services deliberately.

## Resource model

- Two Render Free web services: API and Next.js frontend. Free web services can sleep when idle; cold starts are expected.
- External PostgreSQL is required. Neon is a suitable free-tier candidate; paste its connection string into the API service's `DATABASE_URL`. Use a PostgreSQL URL compatible with the application's SQLAlchemy driver and keep the credential private.
- No Render PostgreSQL, Render Key Value, or always-on Render worker is created. Current session, cache, OAuth-flow and scheduler delivery state use PostgreSQL-backed persistence.
- Gemini is the primary model provider. Set `GEMINI_API_KEY` in the API service environment.
- QStash is the external delivery mechanism for scheduled jobs. Set its current/next signing keys, then enable `QSTASH_SCHEDULER_ENABLED=true` only after creating the QStash schedules targeting `https://pamasmma-api-free.onrender.com/internal/qstash/scheduler/J1` through `J8`. QStash requests may cold-start the Render API; configure retries and a timeout appropriate for cold starts.
- MCP connectors currently use Streamable HTTP. Public HTTPS MCP and OAuth hosts are validated through DNS resolution and IP pinning; private, local, reserved and non-HTTPS destinations are rejected, and redirects are not followed. Legacy SSE-only servers are not supported yet. Owner consent and provider-specific OAuth app credentials may still be required.
- The OAuth callback and client-metadata URLs are fixed to the API hostname in this blueprint. If you rename the Render services or attach custom domains, update these URLs, the provider-side registered callback, WebAuthn RP/origin, CORS origins, and frontend API URL together.

## Built-in QStash schedule manifest

Create one QStash schedule per job. Each schedule must issue an HTTP **POST** to the corresponding API path. The cron expressions below are UTC; Nairobi uses UTC+3.

| Job | Endpoint suffix | UTC cron | Nairobi execution |
|---|---|---|---|
| J1 memory purge | `/J1` | `0 23 * * *` | Daily 02:00 |
| J2 session cleanup | `/J2` | `*/30 * * * *` | Every 30 minutes |
| J3 behavioral audit | `/J3` | `0 3 * * *` | Daily 06:00 |
| J4 market digest | `/J4` | `0 4 * * *` | Daily 07:00 |
| J5 narrative coherence | `/J5` | `0 5 * * 1` | Mondays 08:00 |
| J6 health report | `/J6` | `*/15 * * * *` | Every 15 minutes |
| J7 due social posts | `/J7` | `* * * * *` | Every minute |
| J8 engagement sync | `/J8` | `*/10 * * * *` | Every 10 minutes |

**Implementation boundary:** J1, J2, J6, J7 and J8 invoke concrete maintenance/health/social functions. J3, J4 and J5 currently publish scheduler events that are logged by the event handler; they do not yet perform a full behavioral audit, market digest or narrative-coherence analysis. Do not treat those three as completed business workflows.

Use the full destination `https://pamasmma-api-free.onrender.com/internal/qstash/scheduler/Jx` for each job. Keep the current and next QStash signing keys synchronized with the API environment. Test each job with a single controlled delivery before leaving its recurring schedule enabled. Do not enable J7/J8 until the relevant social provider credentials and account permissions have been configured; these jobs process real queued social work.

## Deploy procedure

1. Create the external PostgreSQL database and keep its connection URL ready.
2. In Render, create a Blueprint from this repository and select `render.free.yaml`. Review the two services before applying.
3. Set the prompted secrets: `DATABASE_URL`, `GEMINI_API_KEY`, `PAMASMMA_BOOTSTRAP_TOKEN`, and both QStash signing keys. Do not put secrets in Git.
4. Confirm the API is healthy at `/health/ready`, then confirm the frontend can reach it.
5. Set the exact API OAuth callback URL in each provider's OAuth application. Providers without dynamic client registration may require provider-issued client ID/secret configured in the connector.
6. Add QStash schedules for the built-in job IDs J1–J8. Set `QSTASH_SCHEDULER_ENABLED=true` only after validating signatures and one delivery per job.
7. Register the provider public HTTPS Streamable HTTP endpoint, complete its OAuth consent flow, then verify callback, token persistence and tool discovery before enabling it. DNS pinning blocks private/internal destinations; it does not remove the need to review provider trust and permissions.

## Free-tier caveats

Render Free services sleep after inactivity and have resource limits. External providers' free quotas and retention policies can change. This blueprint does not promise always-on execution, unlimited storage, or zero cold-start latency. Do not deploy it over an existing production environment until the external database, secrets, OAuth callback registrations, and QStash schedules have been prepared.
