# PAMASMMA free Render deployment

The default `render.yaml` and this explicit `render.free.yaml` blueprint both provision only two Render Free web services. Neither creates a paid Render database, Key Value instance, or worker. The current live deployment already uses the `pamasmma-api-free` and `pamasmma-web-free` service names; do not create a second copy of these services. For the existing workspace, use these files as configuration references and update the existing services deliberately.

## Resource model

- Two Render Free web services: API and Next.js frontend. Free web services can sleep when idle; cold starts are expected.
- External PostgreSQL is required. Neon is a suitable free-tier candidate; paste its connection string into the API service's `DATABASE_URL`. Use a PostgreSQL URL compatible with the application's SQLAlchemy driver and keep the credential private.
- No Render PostgreSQL, Render Key Value, or always-on Render worker is created. Current session, cache, OAuth-flow and scheduler delivery state use PostgreSQL-backed persistence.
- Gemini is the primary model provider. Set `GEMINI_API_KEY` in the API service environment.
- QStash is the external delivery mechanism for scheduled jobs. Set its current/next signing keys and use low-frequency schedules so periodic work does not keep a Free Render service or Neon compute awake. QStash requests may cold-start the Render API.
- MCP connectors currently use Streamable HTTP. Public HTTPS MCP and OAuth hosts are validated through DNS resolution and IP pinning; private, local, reserved and non-HTTPS destinations are rejected, and redirects are not followed. Legacy SSE-only servers are not supported yet. Owner consent and provider-specific OAuth app credentials may still be required.
- The OAuth callback and client-metadata URLs are fixed to the API hostname in this blueprint. If you rename the Render services or attach custom domains, update these URLs, the provider-side registered callback, WebAuthn RP/origin, CORS origins, and frontend API URL together.

## Free-tier QStash schedule manifest

Use the low-frequency schedule below for the production Free API. The cron expressions are UTC; Nairobi uses UTC+3. This cadence leaves long idle windows so Neon can scale to zero and Render Free can sleep between scheduled invocations.

| Job | Endpoint suffix | UTC cron | Nairobi execution |
|---|---|---|---|
| J1 memory purge | `/J1` | `0 23 * * *` | Daily 02:00 |
| J2 session cleanup | `/J2` | `0 * * * *` | Every hour |
| J6 health report | `/J6` | `0 */6 * * *` | Every 6 hours |

Do not create recurring schedules for J3, J4 or J5 yet: they currently emit logged events rather than performing their intended behavioral-audit, market-digest or narrative-coherence workflows. J7 and J8 have working social queue/sync functions but should not be polled continuously on a Free web service. Implement event-driven one-time QStash dispatch for due posts and configure social provider credentials before enabling those jobs.

Use the full destination `https://pamasmma-api-free.onrender.com/internal/qstash/scheduler/Jx` for each active job. Keep the current and next QStash signing keys synchronized with the API environment. Test each job with a single controlled delivery before leaving its recurring schedule enabled.

## Deploy procedure

1. Create the external PostgreSQL database and keep its connection URL ready.
2. In Render, create a Blueprint from this repository using the default `render.yaml` (or select `render.free.yaml` explicitly). Review the two Free services before applying.
3. Set the prompted secrets: `DATABASE_URL`, `GEMINI_API_KEY`, `PAMASMMA_BOOTSTRAP_TOKEN`, and both QStash signing keys. Do not put secrets in Git.
4. Confirm the API is healthy at `/health/ready`, then confirm the frontend can reach it.
5. Set the exact API OAuth callback URL in each provider's OAuth application. Providers without dynamic client registration may require provider-issued client ID/secret configured in the connector.
6. Add only the low-frequency QStash schedules documented above. Set `QSTASH_SCHEDULER_ENABLED=true` after validating the signing keys and one controlled delivery per enabled job.
7. Register the provider public HTTPS Streamable HTTP endpoint, complete its OAuth consent flow, then verify callback, token persistence and tool discovery before enabling it. DNS pinning blocks private/internal destinations; it does not remove the need to review provider trust and permissions.

## Free-tier caveats

Render Free services sleep after inactivity and have resource limits. External providers' free quotas and retention policies can change. This blueprint does not promise always-on execution, unlimited storage, or zero cold-start latency. Do not deploy it over an existing production environment until the external database, secrets, OAuth callback registrations, and QStash schedules have been prepared.
