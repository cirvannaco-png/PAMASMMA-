# PAMASMMA v4.2 — Deployment Guide

PAMASMMA is deployed as two independently deployable services:

- **API:** FastAPI
- **Web:** Next.js

The canonical deployment target is Render. Baseline PAMASMMA operation is provider-neutral and
can run without vendor model credentials by using the Intelligence Kernel and local embeddings.

 
## First administrator enrollment

The founder sign-in screen accepts the existing `PAMASMMA_BOOTSTRAP_TOKEN` directly and exchanges it for a normal server-side session. The token is checked by the API, rate-limited, and is never stored by the browser. Do not replace or regenerate that Render secret unless you intend to rotate founder access. If the
existing value is unavailable to the application, issue a short-lived fallback
credential from a trusted operator machine after confirming that the deployed
database has applied Alembic migrations through revision `015`. Use the production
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

- PAMASMMA-specific PostgreSQL database with pgvector support
- PAMASMMA-specific durable Redis-compatible Key Value store
- Isolated from other repositories and applications
- API environment: `PERSISTENCE_MODE=postgres`

Required API variables:

```text
APP_ENV=production
DEBUG=false
SECRET_KEY=<generated secret, at least 32 characters>
PERSISTENCE_MODE=postgres
DATABASE_URL=<PAMASMMA PostgreSQL connection string>
REDIS_URL=<PAMASMMA Redis-compatible connection string>
MODEL_PROVIDER=gemini
GEMINI_API_KEY=<Render secret>
GEMINI_MODEL=gemini-3.5-flash-lite
INTELLIGENCE_CLOUD_FOR_SENSITIVE=true
EMBEDDING_PROVIDER=local
SCHEDULER_ENABLED=true
WEBAUTHN_RP_ID=<production web domain>
WEBAUTHN_RP_NAME=PAMASMMA
WEBAUTHN_ORIGIN=https://<production web domain>
ALLOWED_ORIGINS=["https://<production web domain>"]
```

Gemini is the configured production model provider. Set GEMINI_API_KEY as a Render secret on the API and make it available to the worker if the worker runs model-backed jobs. INTELLIGENCE_CLOUD_FOR_SENSITIVE=true explicitly permits sensitive requests to be sent to Gemini; when false, the privacy policy routes those requests to the local kernel instead. Gemini initialization or generation errors fail closed and are not silently replaced by kernel output.

### Ephemeral validation

Use this mode for demonstrations, CI, and staging:

```text
APP_ENV=staging
PERSISTENCE_MODE=memory
MODEL_PROVIDER=kernel
EMBEDDING_PROVIDER=local
SCHEDULER_ENABLED=false
```

The application uses bounded in-process state and deliberately does not claim
durability.

## 2. Render services

The repository root contains `render.yaml`.

It defines:

- `pamasmma-api`
- `pamasmma-web`

The API is a Python 3.11.9 deployment. Render admits production traffic only when `/health/ready` reports the Postgres and Valkey dependencies as available.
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

The production Blueprint uses a pre-deploy Alembic migration command. The API is pinned
to one instance while the scheduler remains embedded in the API process.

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
