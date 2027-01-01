# PAMASMMA v4.3.0 — Deployment Guide

PAMASMMA is deployed as two independently deployable services:

- **API:** FastAPI
- **Web:** Next.js

The canonical deployment target is Render. Baseline PAMASMMA operation is provider-neutral and
can run without vendor model credentials by using the Intelligence Kernel and local embeddings.

 
## First administrator enrollment

The founder sign-in screen accepts the existing `PAMASMMA_BOOTSTRAP_TOKEN` only while first-administrator enrollment is still open. The token is checked by the API, rate-limited, and is never stored by the browser. After TOTP or WebAuthn enrollment is complete, bootstrap login is disabled; subsequent founder sign-in must use the registered TOTP code or passkey. Do not replace or regenerate the Render secret unless you intend to rotate the initial-enrollment credential. If the
existing value is unavailable to the application, issue a short-lived fallback
credential from a trusted operator machine only while initial enrollment remains
open. Before doing so, confirm that the deployed database is at the current
Alembic head by comparing `alembic current` with `alembic heads`. Use the production
`DATABASE_URL` and `SECRET_KEY` in that machine's environment; never commit them
or paste them into chat. Replace the placeholders below in your local shell.

From the backend directory:

```bash
export APP_ENV=production
export PERSISTENCE_MODE=postgres
export DATABASE_URL="<production database URL>"
export SECRET_KEY="<production signing secret>"
python -m app.auth.bootstrap create --ttl-seconds 900
```

The command prints the fallback credential once. Enter it in the founder enrollment
screen promptly; it expires after 15 minutes. The database stores only its
SHA-256 digest and atomically deletes the matching live record on use. Invalid
attempts do not consume the credential. Reissuing a credential replaces the
previous one. Once TOTP setup has started or a passkey is configured, the CLI
refuses to issue another first-enrollment credential. Recovery must use the
authenticated recovery process, not this first-enrollment path.


## 1. Deployment modes

### Durable production

Use this mode for real production data.

Required infrastructure:

- Isolated PostgreSQL database with pgvector support, supplied through `DATABASE_URL`.
- Private Cloudflare R2 buckets with environment-specific S3 credentials for durable assets.
- Signed QStash callbacks for recurring delivery; no always-on Render worker is required.
- Keep all API services on the existing Render Free plan and avoid paid resource provisioning.

Required API variables:

```text
APP_ENV=production
DEBUG=false
SECRET_KEY=<generated secret, at least 32 characters>
PERSISTENCE_MODE=postgres
DATABASE_URL=<PAMASMMA PostgreSQL connection string>
REDIS_URL=<PAMASMMA Redis-compatible connection string>
MODEL_PROVIDER=gemini
EMBEDDING_PROVIDER=local
SCHEDULER_ENABLED=false
QSTASH_SCHEDULER_ENABLED=true
QSTASH_SCHEDULER_BASE_URL=<production API origin>
WEBAUTHN_RP_ID=<production web domain>
WEBAUTHN_RP_NAME=PAMASMMA
WEBAUTHN_ORIGIN=https://<production web domain>
ALLOWED_ORIGINS=["https://<production web domain>"]
```

Anthropic and OpenAI credentials are optional provider integrations. They are not
required when the kernel and local embeddings are selected.

### Ephemeral validation

Use this mode for local demonstrations and CI only. The live staging API uses durable PostgreSQL, so it can validate migrations and persistence:

```text
APP_ENV=staging
PERSISTENCE_MODE=postgres
MODEL_PROVIDER=gemini
EMBEDDING_PROVIDER=local
SCHEDULER_ENABLED=false
QSTASH_SCHEDULER_ENABLED=true
QSTASH_SCHEDULER_BASE_URL=<staging API origin>
```

The application uses bounded in-process state and deliberately does not claim
durability.

## 2. Render services

The repository root contains `render.yaml`.

It defines:

- `pamasmma-api-free` (production API)
- `pamasmma-web-free` (production frontend)
- `pamasmma-api-staging-free` (separately managed staging API)

The API is a Python 3.11.9 deployment. The API exposes `/health` and `/health/ready`. The staging API currently uses `/health` as its Render health check; the production API and frontend currently have no Render platform health-check path configured.
The frontend uses Next.js standalone output.

The production web command uses the standalone server directly:

```text
node .next/standalone/server.js
```

Do not change this back to `next start` while `output: standalone` is enabled.

## 3. Database migrations

Alembic owns all schema evolution.

Before a durable production API is started:

```bash
cd backend
alembic upgrade head
```

Application startup verifies connectivity only. It does not mutate the production
schema.

Migration `002_auth_hardening` creates the stable `user_key` identity column,
backfills it from the existing username, and adds uniqueness.

The live Render service start command runs `alembic upgrade head` before Uvicorn starts. QStash owns recurring production delivery; do not enable an in-process scheduler on API replicas. The existing production J8 heartbeat also performs WhatsApp inbox recovery and bounded FAL/composition reconciliation; do not add separate minute-level schedules on the free QStash plan.

## 4. Security

Production secrets must be supplied through the deployment platform's secret
configuration. Never commit real credentials.

Required controls:

- `SECRET_KEY` is mandatory in production.
- `PAMASMMA_BOOTSTRAP_TOKEN` is a reusable founder bearer credential for direct sign-in and must be kept private and rotated if exposed. The API rate-limits attempts and issues normal server-side sessions. The operator CLI's 15-minute, single-use fallback remains an enrollment-only recovery mechanism; only its SHA-256 digest is stored in PostgreSQL.
- TOTP secrets are encrypted with AES-256-GCM.
- TOTP verification reads the server-side secret.
- WebAuthn registration requires an authenticated session.
- Refresh tokens are bound to live server-side sessions and rotate on refresh.
- Rate limiting applies globally and at authentication/API/cognitive boundaries.
- CORS is an explicit allow-list.

## 5. Health and observability

The API exposes:

```text
GET /health
```

Durable production health should report:

```json
{
  "status": "healthy",
  "database": true,
  "redis": true,
  "persistence": "postgres",
  "intelligence": "kernel",
  "embeddings": "local"
}
```

The structured logger emits JSON request/start/end and lifecycle events.

Render logs and metrics are the first-line runtime observability surface.

## 6. Verification gates

Before release:

```bash
cd backend
ruff check app/ tests/
mypy app/ --ignore-missing-imports --no-strict-optional
pytest tests/ -v --cov=app

cd ../frontend
npm run type-check
npm run lint
npm run build
```

GitHub Actions must finish successfully for the release head.

After deployment:

1. Confirm the deployment is `live`.
2. Confirm `/health` is healthy.
3. Confirm there are no new runtime error logs.
4. Verify authentication and founder enrollment.
5. Verify authenticated cognitive system listing.
6. Invoke S1 using the kernel provider.
7. Verify SSE streaming.
8. Verify user-isolated action logs.
9. Verify token refresh and logout.
10. Verify persistent memory/action-log behavior in durable mode.

## 7. Staging validation completed

A Render staging deployment of the PAMASMMA branch has been exercised with:

- Python 3.11.9
- Kernel intelligence
- Local embeddings
- Ephemeral memory mode
- Next.js standalone frontend
- Structured startup/shutdown logging

The API and web staging services reached `live` state and the application startup
completed successfully.

## 8. Current infrastructure constraint

The current Render workspace already has one active free PostgreSQL instance owned
by another project. PAMASMMA must not reuse that database.

The workspace's free Key Value resource does not provide the persistence guarantees
required for durable production. A separate PAMASMMA PostgreSQL database and durable
Redis-compatible resource must therefore be provisioned before PAMASMMA is declared
durable production.

Do not bypass this requirement by sharing another repository's database or by
pretending memory-mode persistence is durable.

## 9. Rollback

Rollback the Render service to the last known-good deployment after preserving
application logs and identifying the triggering commit.

For database changes, use an explicit backward-compatible migration strategy.
Do not rely on application startup to reverse schema changes.

## 10. Repository boundary

PAMASMMA owns the assistant platform and its cognitive infrastructure.

Nakima is a separate repository and must remain outside the PAMASMMA deployment
boundary.
