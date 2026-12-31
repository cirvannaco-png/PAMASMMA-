# PAMASMMA Cloudflare frontend migration

## Deployment boundary

- **Next.js frontend:** Cloudflare Workers using the OpenNext adapter.
- **FastAPI API:** remains on the existing Render Free staging service at `pamasmma-api-staging-free.onrender.com` during this phase.
- **Relational state:** existing Neon PostgreSQL remains unchanged.
- **Image/object storage:** private Cloudflare R2 buckets remain accessed by FastAPI through the S3-compatible R2 adapter and environment-specific credentials.
- **Rollback:** retain existing Render services until Cloudflare frontend acceptance is complete.

This PR intentionally does not deploy FastAPI to Python Workers. PAMASMMA's API uses asynchronous SQLAlchemy throughout its database layer and starts a PostgreSQL LISTEN/NOTIFY event-bus listener during application lifespan. Cloudflare documents that async SQLAlchemy is not supported in Python Workers, although asyncpg can connect directly through Hyperdrive. The current FastAPI/SQLAlchemy application therefore cannot be deployed unchanged. A separate backend migration must replace or isolate the ORM and move long-lived event listeners to a request-driven service such as Queues or Workflows. Do not route API traffic to a Python Worker until that work is independently tested.

## Frontend setup

The frontend uses the OpenNext Cloudflare adapter with the Node.js compatibility runtime. OpenNext supports Next.js 16 and the App Router.

The active staging API is the existing Render Free service `pamasmma-api-staging-free`. Its API base URL is:

`https://pamasmma-api-staging-free.onrender.com/api/v1`

From `frontend/`:

```sh
npm install --include=dev
NEXT_PUBLIC_API_URL=https://pamasmma-api-staging-free.onrender.com/api/v1 npm run cf:build
npm run cf:preview
NEXT_PUBLIC_API_URL=https://pamasmma-api-staging-free.onrender.com/api/v1 npm run cf:deploy:staging
```

For production, rebuild with the production API URL before deploying:

```sh
NEXT_PUBLIC_API_URL=https://<production-api-host>/api/v1 npm run cf:build
npm run cf:deploy:production
```

The API URL is a Next.js public build-time value. Build staging and production separately; never reuse a staging artifact for production. Keep the Cloudflare staging deployment workflow and its CI build validation pinned to the same active staging API hostname.

The connected Cloudflare Workers Builds integration is registered against the staging script name `pamasmma`. The Wrangler `staging` environment must therefore deploy `pamasmma` to avoid the integration overriding the configured name. The separate production environment remains `pamasmma-web`. The staging deployment is tagged `cf:environment=staging`; do not treat the shared base script name as permission to deploy production.

Set the Workers Builds project root to `frontend/`, use Node.js `22.19.0` or later, install dependencies with `npm install --include=dev`, and run `npm run cf:build`. The connected staging build deploy command is `npx wrangler deploy --env staging`. Do not run Wrangler from the monorepo root.

## R2 and Neon

The frontend Worker does not need direct R2 credentials. Image Studio uploads go through the authenticated FastAPI API, which writes private objects to the configured environment's R2 bucket. Keep `pamasmma-staging` and `pamasmma-production` private and keep their credentials separate. Never expose S3 keys, Neon credentials, or founder bootstrap secrets to Next.js public environment variables.

Neon remains the relational source of truth. No database migration or database replacement is part of this frontend deployment.

## Release gates

1. Build and preview the frontend Worker.
2. Verify staging frontend-to-Render API requests, strict CORS, founder sign-in and session refresh.
3. Verify Image Studio upload, retrieval and deletion through the authenticated API/R2 path.
4. Verify JARVIS/Gemini and MCP OAuth flows from the Cloudflare frontend origin.
5. Confirm production API URL and origin allowlists before production build.
6. Attach the production custom domain only after staging acceptance and rollback checks.

No production route is switched by this PR. Worker deployment and domain configuration remain account-owned actions.
