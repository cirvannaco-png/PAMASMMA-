# PAMASMMA Production Launch Contract

This document separates controls PAMASMMA can enforce in code from controls owned by external platforms or the production environment.

## 1. Backend callback URLs

For the default Render deployment, the OAuth callback pattern is:

`https://pamasmma-api.onrender.com/api/v1/social/oauth/{platform}/callback`

Use the exact URL for each OAuth provider:

- Meta / Instagram: `https://pamasmma-api.onrender.com/api/v1/social/oauth/facebook/callback` and `.../instagram/callback`
- TikTok: `https://pamasmma-api.onrender.com/api/v1/social/oauth/tiktok/callback`
- YouTube: `https://pamasmma-api.onrender.com/api/v1/social/oauth/youtube/callback`
- LinkedIn: `https://pamasmma-api.onrender.com/api/v1/social/oauth/linkedin/callback`
- X: `https://pamasmma-api.onrender.com/api/v1/social/oauth/x/callback`
- Threads: `https://pamasmma-api.onrender.com/api/v1/social/oauth/threads/callback`
- Pinterest: `https://pamasmma-api.onrender.com/api/v1/social/oauth/pinterest/callback`
- Reddit: `https://pamasmma-api.onrender.com/api/v1/social/oauth/reddit/callback`

Telegram and WhatsApp do not use this user-OAuth callback flow in the current adapter boundary; they require bot/business credentials and provider-specific configuration.

If a custom API domain is introduced, replace the host everywhere and register the exact resulting callback URI with each provider. Do not use wildcard callback URLs.

## 2. Required secret variables

Inject secrets through the production secret store. Never commit them.

### Meta / Instagram
`SOCIAL_META_CLIENT_ID`
`SOCIAL_META_CLIENT_SECRET`
`SOCIAL_META_REDIRECT_URI`
`SOCIAL_META_SCOPES`
`SOCIAL_META_GRAPH_VERSION`

### TikTok
`SOCIAL_TIKTOK_CLIENT_KEY`
`SOCIAL_TIKTOK_CLIENT_SECRET`
`SOCIAL_TIKTOK_REDIRECT_URI`
`SOCIAL_TIKTOK_SCOPES`

### YouTube / Google
`SOCIAL_YOUTUBE_CLIENT_ID`
`SOCIAL_YOUTUBE_CLIENT_SECRET`
`SOCIAL_YOUTUBE_REDIRECT_URI`
`SOCIAL_YOUTUBE_SCOPES`

### LinkedIn
`SOCIAL_LINKEDIN_CLIENT_ID`
`SOCIAL_LINKEDIN_CLIENT_SECRET`
`SOCIAL_LINKEDIN_REDIRECT_URI`
`SOCIAL_LINKEDIN_SCOPES`
`SOCIAL_LINKEDIN_VERSION`

The default scope includes `rw_ads` because PAMASMMA exposes LinkedIn advertising capability.

### X
`SOCIAL_X_CLIENT_ID`
`SOCIAL_X_CLIENT_SECRET`
`SOCIAL_X_REDIRECT_URI`
`SOCIAL_X_SCOPES`

X uses a server-held PKCE verifier per OAuth transaction.

### Threads
`SOCIAL_THREADS_CLIENT_ID`
`SOCIAL_THREADS_CLIENT_SECRET`
`SOCIAL_THREADS_REDIRECT_URI`
`SOCIAL_THREADS_SCOPES`

### Pinterest
`SOCIAL_PINTEREST_APP_ID`
`SOCIAL_PINTEREST_APP_SECRET`
`SOCIAL_PINTEREST_REDIRECT_URI`
`SOCIAL_PINTEREST_SCOPES`

### Reddit
`SOCIAL_REDDIT_CLIENT_ID`
`SOCIAL_REDDIT_CLIENT_SECRET`
`SOCIAL_REDDIT_REDIRECT_URI`
`SOCIAL_REDDIT_SCOPES`

### Telegram / WhatsApp
`SOCIAL_TELEGRAM_BOT_TOKEN`
`SOCIAL_WHATSAPP_ACCESS_TOKEN`
`SOCIAL_WHATSAPP_PHONE_NUMBER_ID`
`SOCIAL_WHATSAPP_APP_SECRET`
`SOCIAL_WHATSAPP_WEBHOOK_VERIFY_TOKEN`
`SOCIAL_WHATSAPP_CUSTOMER_CONTEXT` (approved business facts only)

Use additional provider-specific identifiers through the account metadata / platform options boundary rather than hard-coding a single account.

## 3. Provider approval requirements

PAMASMMA does not and cannot bypass external approval.

Before public operation, obtain the provider-side permissions required by the chosen capability set. TikTok's Direct Post integration in this repository is designed around the `video.publish` scope and creator-info flow. Public visibility can remain restricted until the provider-side review/audit requirements for the client are satisfied.

LinkedIn Marketing API campaign management requires the appropriate advertising permission, including `rw_ads` for the campaign-management boundary, and the target ad account must be authorized for the application.

Pinterest advertising endpoints require the corresponding ads scopes/access, while organic Pin operations use the Pin/board permissions.

## 4. Account linking behavior

PAMASMMA supports multiple authorized accounts on the same platform.

The flow is:

`OAuth authorization → provider account discovery → explicit account selection when multiple accounts exist → encrypted server-side token storage`

The browser receives account identity metadata, not access or refresh tokens.

## 5. Advertising safety boundary

PAMASMMA can plan campaigns and persist an approval state. Campaign execution remains explicitly gated. Autonomous ad spending stays disabled unless the operator deliberately enables it and the external ad account grants the corresponding permission.

## 6. Process topology and scheduler ownership

The current Render Free deployment uses two services: the API and frontend. It does **not** require or provision an always-on Render worker.

- **API** — HTTP, OAuth callbacks, authenticated commands, liveness/readiness, and signed QStash job delivery.
- **QStash** — invokes the API's internal scheduler routes over HTTPS. Delivery signatures, PostgreSQL-backed idempotency claims, advisory locks, and retries protect execution.
- **APScheduler worker mode** — remains available for deployments that deliberately provision a separate worker. In that topology, keep `SCHEDULER_ENABLED=false` on every API replica and `SCHEDULER_ENABLED=true` on exactly one worker.

For the Render Free topology, keep `SCHEDULER_ENABLED=false`, set `QSTASH_SCHEDULER_ENABLED=true`, configure both QStash signing keys, and set `QSTASH_SCHEDULER_BASE_URL` to the production API origin. Never enable the in-process scheduler on multiple API replicas.

## 7. Production database and cache

Required:

`PERSISTENCE_MODE=postgres`
`DATABASE_URL=<isolated PAMASMMA PostgreSQL>`
`REDIS_URL=<isolated PAMASMMA Key Value / Redis-compatible instance>`

The current schema head is migration `033`.

Run:

`cd backend && alembic upgrade head`

before traffic admission.

## 8. Scheduled delivery guarantees

Scheduled social posts use:

`queued → processing → published`

Transient failures use bounded exponential backoff and a worker lease. Stale leases are recoverable. The scheduler is intentionally at-least-once across external APIs; exactly-once cannot be guaranteed generically when a provider may accept a request but the network fails before PAMASMMA records the response.

For the current QStash Free schedule, the intended production cadence is:

| Job | Cadence | Time zone |
|---|---|---|
| J1 memory purge | Daily at 02:00 | Africa/Nairobi |
| J2 session cleanup | Hourly | UTC (hourly cadence is zone-independent) |
| J3 behavioral audit | Daily at 06:00 | Africa/Nairobi |
| J4 market digest | Daily at 07:00 | Africa/Nairobi |
| J5 narrative coherence | Mondays at 08:00 | Africa/Nairobi |
| J6 health report | Every 6 hours | UTC |
| J7 due social posts | Every 5 minutes | UTC |
| J8 social engagement sync | Every 30 minutes | UTC |
| J9 WhatsApp inbox recovery | Every 5 minutes (only after Meta credentials are configured) | UTC |

This cadence is intentionally bounded to remain below the QStash Free allowance under normal operation. Retries consume additional messages; monitor delivery failures and daily usage. Staging schedules remain paused until staging scheduler credentials and isolation are deliberately enabled.

## 9. Final production verification

The codebase must pass:

- backend Ruff
- backend mypy
- backend pytest
- durable PostgreSQL + Valkey migration/smoke tests
- frontend type-check
- frontend lint
- frontend production build
- Docker backend build
- Docker frontend build

Then run live provider tests for every platform whose credentials are configured:

`authorize → callback → discovery → selection → encrypted persistence → token refresh → publish → provider response → persisted outcome`

For scheduled delivery:

`queue → scheduler claim → provider publish → persisted success`

For failure handling:

`provider transient error → retry state → backoff → retry → terminal success/failed state`

For observability:

`/health` for liveness and `/health/ready` for durable dependency readiness.


## 10. Render infrastructure contract

The committed `render.yaml` / `render.free.yaml` defines the current Free topology: production API and frontend services in Frankfurt, with PostgreSQL supplied externally. No paid Render database, Key Value, or background worker is provisioned. Recurring jobs are delivered through QStash; do not add a Render worker unless the deployment budget and plan explicitly change.

OAuth client credentials, callback URIs, bot tokens, QStash signing keys, and advertising credentials are secrets and must be entered in the appropriate provider or Render secret store.

The production API runs the migration command before deploy admission:

`cd backend && alembic upgrade head`

The frontend uses `NEXT_PUBLIC_API_URL` and never receives provider OAuth secrets or access tokens.
