# PAMASMMA v4.3.0

**Governed Synthetic Executive Intelligence**  
Provider-neutral cognitive infrastructure for the PAMASMMA assistant platform.

## System boundary

PAMASMMA owns the assistant-facing cognitive platform: intent handling, context, memory, reasoning/planning, model routing, tool orchestration, validation, authentication, audit events, and outcome persistence.

Nakima is a separate repository and must not be embedded into PAMASMMA.

## Architecture

```
USER
  ↓
PAMASMMA COGNITIVE ENGINE
  ↓
OBSERVE → INTERPRET → CONTEXTUALIZE
  ↓
MEMORY + BELIEFS + WORLD MODEL
  ↓
HYPOTHESES → PLAN → SPECIALIST ROUTING
  ↓
PROVIDER ROUTER
  ├── Gemini (primary hosted reasoning provider)
  ├── Cloudflare Workers AI (routine/moderate fast path; enabled by default)
  ├── Intelligence Kernel (local safety/fallback path)
  └── Optional OpenAI-compatible / Anthropic providers
  ↓
CRITIC → EVIDENCE GATE → METACOGNITIVE GOVERNOR
  ↓
CONFIDENCE → DECISION RECORD
  ↓
RESPONSE + ACTION HANDOFF
  ↓
OUTCOME → LEARNING → PROCEDURAL MEMORY
```

### Provider boundary

All cognitive systems depend on the provider-neutral `ModelProvider` interface. Vendor SDKs are isolated inside adapter modules, so changing model providers does not require rewriting the cognitive systems.

### Intelligence governance

The engine explicitly separates:
- **FACT** — directly supported information
- **INFERENCE** — reasoned conclusion from available evidence
- **ASSUMPTION** — premise that has not been established
- **PREDICTION** — forward-looking expectation
- **OPINION** — value judgment or preference
- **UNKNOWN** — information that is currently unavailable

Memory is treated as evidence, not unquestionable truth. Conflicting beliefs are surfaced for resolution, hypotheses can be tested, and decision records preserve assumptions, risks, confidence, alternatives, expected outcomes, and later observed outcomes.

The verification pipeline is:

`GENERATION → CRITIC → EVIDENCE GATE → METACOGNITIVE GOVERNOR → CONFIDENCE → DECISION`

The confidence engine provides a certainty band rather than pretending heuristic confidence is a calibrated probability.

### No-key intelligence

The deterministic **PAMASMMA Intelligence Kernel** can operate without Anthropic or OpenAI credentials. Local hashing embeddings provide semantic-memory behavior without an embedding API key.

This is an orchestration and reasoning layer, not a claim that a deterministic kernel is equivalent to a frontier generative model.

## Cognitive systems

PAMASMMA exposes ten governed cognitive systems. They are domain identities inside the cognitive engine—not ten independent agents.

| System | Responsibility |
|---|---|
| **S1 — Executive Operations** | Orchestration, prioritization, decision synthesis, consequence analysis |
| **S2 — Marketing Intelligence** | Market signals, positioning, campaigns, growth intelligence |
| **S3 — Relationship Management** | Stakeholders, trust, relationship health, influence networks |
| **S4 — Creator Economy** | Content strategy, creator leverage, distribution and network effects |
| **S5 — Narrative Governance** | Brand narrative, identity coherence, messaging and symbolic architecture |
| **S6 — Audience Psychology** | Segmentation, behavioral patterns, sentiment and resonance |
| **S7 — Behavioral Consistency** | Metacognition, behavioral drift detection, governance and recalibration |
| **S8 — Persuasion Governance** | Ethical persuasion, conversion psychology and influence-risk auditing |
| **S9 — Voice & Presence** | Tone, communication style, cadence, scripts and presence |
| **S10 — Strategic Narrative** | Long-horizon strategy across 30-day, 90-day, 1-year, 3-year and 10-year horizons |

All cognitive endpoints require an authenticated session. S1 acts as the executive orchestrator while the other systems contribute specialist perspectives when the task requires them.

## Runtime modes

### Durable production

Set:

```text
PERSISTENCE_MODE=postgres
DATABASE_URL=<PostgreSQL connection string>
```

Durable mode uses:
- PostgreSQL + Alembic for application persistence
- PostgreSQL LISTEN/NOTIFY for the event bus
- PostgreSQL-backed runtime state for sessions, WebAuthn challenges/credentials, rate limits, replay protection, and cache (the legacy Redis facade is retained for compatibility; Redis is not required)
- pgvector-backed semantic memory when the database schema provides the vector extension

### Ephemeral validation

Set:

```text
PERSISTENCE_MODE=memory
MODEL_PROVIDER=kernel
EMBEDDING_PROVIDER=local
SCHEDULER_ENABLED=false
```

Memory mode is explicitly bounded and single-instance. It is appropriate for demos, CI, and integration validation, not durable production data.

## Security model

- Production requires an explicitly injected `SECRET_KEY` with at least 32 characters.
- Non-production environments generate an ephemeral signing secret at process startup.
- First-time founder enrollment accepts the existing `PAMASMMA_BOOTSTRAP_TOKEN` only while initial setup is open; if it is unavailable, an operator can issue a short-lived, single-use credential from a trusted shell. The static token is rejected after TOTP setup begins.
- TOTP secrets are encrypted at rest with AES-256-GCM.
- TOTP verification reads the secret from server-side persistence; clients cannot supply it.
- WebAuthn registration requires an authenticated founder session.
- Refresh tokens are bound to live server-side sessions and rotated.
- Authentication state uses versioned namespaces so legacy state can be invalidated deliberately.
- Rate limiting applies at global, API, authentication, and cognitive boundaries.

## Repository layout

```text
backend/
  app/
    auth/
    embeddings/
    events/
    intelligence/
    jarvis/
    middleware/
    models/
    routers/
    runtime/
    security/
    services/
    systems/
  migrations/
  tests/

frontend/
  src/
    app/
    components/
    hooks/
    lib/

docs/
render.yaml
```

Routers own HTTP transport only. Application services own use-case logic and persistence access. Infrastructure modules own database, Redis, provider SDK, and event-bus boundaries.

## Local development

Prerequisites: Python 3.11+, Node.js 20+.

```bash
cp .env.example .env

cd backend
python -m pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

## Quality gates

Backend:

```bash
cd backend
ruff check app/ tests/
mypy app/ --ignore-missing-imports --no-strict-optional
pytest tests/ -v --cov=app
```

Frontend:

```bash
cd frontend
npm run type-check
npm run lint
npm run build
```

GitHub Actions enforces the backend and frontend gates. Docker build validation runs on `main`.

## Render deployment

PAMASMMA's API and frontend run on the existing Render Free services in Frankfurt. The root `render.yaml` is the production service blueprint; it does not provision paid PostgreSQL, Key Value, worker, or video-rendering resources. PostgreSQL is supplied through `DATABASE_URL`; QStash owns recurring delivery so an always-on scheduler worker is not required.

| Environment | Service | Plan | Deployment branch |
|---|---|---|---|
| Production API | `pamasmma-api-free` | Free | `main` |
| Production frontend | `pamasmma-web-free` | Free | `main` |
| Staging API | `pamasmma-api-staging-free` | Free | `main` |

The staging API is a separately managed Render service. The production frontend is the only frontend service currently represented in the root blueprint; do not assume a staging frontend exists.

The API exposes `GET /health` and `GET /health/ready`. Render's configured health-check path and automatic-deploy trigger must match the service settings in the dashboard; the blueprint is maintained against the currently observed service contract. The current services deploy from `main` on commit. A passing GitHub Actions run is not currently a prerequisite in the live Render service settings.

### Storage and secrets

- Keep `pamasmma-staging` and `pamasmma-production` as separate private R2 buckets with environment-specific credentials.
- PostgreSQL owns asset metadata, user ownership, audit history and job state; R2 owns private object bytes.
- Never copy staging bucket credentials into production or vice versa.
- QStash requires `QSTASH_CURRENT_SIGNING_KEY` and `QSTASH_NEXT_SIGNING_KEY` in each API environment, plus the environment-specific `QSTASH_SCHEDULER_BASE_URL`. Do not enable QStash delivery until both signing keys are configured.
- MCP outbound access is constrained by the exact-host `MCP_ALLOWED_HOSTS` allowlist. Staging and production must use reviewed, environment-appropriate host lists.

The API exposes `GET /health` and `GET /health/ready`. The current production Render API has no platform health-check path configured; the staging API uses `/health`. The root blueprint intentionally matches the currently observed production setting. If a platform health check is added later, update both the Render service and blueprint together.

Render Free remains the API hosting constraint. Do not reuse the Midas Touch2 PostgreSQL instance, provision paid Render resources, or move FFmpeg/video rendering onto the API service.

## Database migrations

Alembic owns schema evolution. Application startup verifies connectivity but does not mutate production schema.

Before starting a durable environment:

```bash
cd backend
alembic upgrade head
```

The current migration chain is linear:

```text
001_initial
  ↓
002_auth_hardening
  ↓
003_cognitive_state
  ↓
004_cognitive_audit
  ↓
005_knowledge_training
  ↓
006_knowledge_training_integrity
  ↓
007_social_growth
  ↓
008_social_integrity
  ↓
009_social_delivery_resilience
  ↓
010_integrations
  ↓
011_mcp_oauth
  ↓
012_mcp_tool_audit
  ↓
013_jarvis_conversations
  ↓
014_jarvis_voice_registry
  ↓
015_postgres_runtime_state
  ↓
016_public_schema_access_hardening
  ↓
017_image_studio_assets_brand_approvals
  ↓
018_prime_projects
  ↓
019–027_prime_execution_and_integration_hardening
  ↓
028_media_generation_jobs
  ↓
029_unified_creative_workspace
  ↓
030_unified_asset_memory
  ↓
031_mcp_health_snapshots
  ↓
032_whatsapp_inbox
  ↓
033_whatsapp_processing
```

The cognitive migrations add durable decision records, beliefs, outcomes, world-model entities/relationships, and cognitive audit state. The knowledge migrations add provenance-aware training sources/chunks and active-source deduplication/chunk-order integrity. Migration 013 adds owner-scoped JARVIS conversations, ordered text/voice transcript messages, and database-backed turn leases. Migration 014 adds durable provider voice-session registration, server-side delegation idempotency records, and a provider-usage ledger that remains pending until trusted provider usage data is captured. Migrations 015–027 extend durable runtime state, schema access hardening, Image Studio, projects, Prime execution, contacts/unified communications, persona profiles, offline intelligence, and MCP authentication/scopes. Migration 028 adds the owner-scoped asynchronous media job ledger; 029 links creative assets to projects and social workspaces; 030 adds the unified owner-scoped registry for uploaded and generated image, video and knowledge assets. Migration 031 adds MCP health telemetry and normalized health snapshots; migrations 032–033 add the idempotent WhatsApp inbox, processing leases, retry state and guarded outbound delivery.

## Environment variables

See [`.env.example`](.env.example) for the complete template.

Core settings include:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | JWT signing and application security |
| `PERSISTENCE_MODE` | `postgres` or `memory` |
| `DATABASE_URL` | Durable PostgreSQL connection |
| `REDIS_URL` | Durable Redis-compatible connection |
| `MODEL_PROVIDER` | `gemini`, `kernel`, `anthropic`, `openai-compatible`, or `hybrid` |
| `MODEL_NAME` | Local/OpenAI-compatible model identifier |
| `MODEL_MAX_TOKENS` | Maximum generation budget |
| `MODEL_API_BASE_URL` | OpenAI-compatible provider endpoint |
| `MODEL_API_KEY` | OpenAI-compatible provider credential |
| `INTELLIGENCE_MEMORY_LIMIT` | Maximum memories considered per cognitive invocation |
| `INTELLIGENCE_MAX_SPECIALISTS` | Maximum specialist systems routed per invocation |
| `INTELLIGENCE_REVISION_ENABLED` | Enables critic-driven revision |
| `INTELLIGENCE_CLOUD_FOR_SENSITIVE` | Whether sensitive requests may use cloud providers |
| `EMBEDDING_PROVIDER` | `local` or `openai` |
| `WEBAUTHN_RP_ID` | WebAuthn relying-party domain |
| `WEBAUTHN_ORIGIN` | WebAuthn browser origin |
| `ALLOWED_ORIGINS` | CORS allow-list |
| `NEXT_PUBLIC_API_URL` | Frontend API base URL |
| `MCP_ALLOWED_HOSTS` | Exact-host allowlist for outbound MCP endpoints; required for production MCP use |
| `CLOUDFLARE_AI_ROUTINE_ENABLED` / `CLOUDFLARE_AI_MODERATE_ENABLED` | Enable Workers AI fast paths for non-sensitive routine/moderate requests; both default to `true` |
| `QSTASH_CURRENT_SIGNING_KEY` / `QSTASH_NEXT_SIGNING_KEY` | Signed QStash callback verification for the scheduler owner |
| `MCP_OAUTH_REDIRECT_URI` | Public HTTPS callback for MCP OAuth authorization codes |
| `MCP_OAUTH_FLOW_TIMEOUT_SECONDS` | Maximum time allowed for an MCP OAuth authorization flow |

## Release status

**v4.3.0 is the current application release identity on `main`.** The main branch includes the governed cognitive engine, durable execution foundations, unified creative workspace and current infrastructure hardening. CI validates backend lint/type/tests, frontend type-check/lint/build, durable PostgreSQL + Valkey integration, and Docker builds. A passing CI run does not by itself prove every external provider or deployed workflow is operational.

v4.3 cognitive architecture includes:
- provider-neutral cognitive engine
- deterministic no-key intelligence kernel
- six-class memory fabric with weighted retrieval
- belief/contradiction governance
- hypothesis, planning and specialist-routing stages
- evidence gate, verification and metacognitive governance
- explicit confidence and structured decision records
- outcome learning with procedural lessons
- durable world model and relationship graph
- explicit durable and ephemeral runtime modes
- TOTP/WebAuthn/JWT authentication hardening
- user-isolated SSE events
- Alembic-owned schema migrations
- Render deployment configuration
- backend/frontend CI gates
- production-oriented logging and rate limiting
- structured cognitive traces and decision telemetry
- runtime provider failover
- explicit evidence and uncertainty governance

### JARVIS Core — integrated workspace; release gates remain

JARVIS is PAMASMMA's dedicated assistant experience and reuses the existing CognitiveEngine rather than creating a competing reasoning stack. Main includes authenticated, PostgreSQL-backed conversations, a JARVIS-specific memory namespace, turn concurrency protection, an Android-responsive workspace, and GPT-Live WebRTC voice with client delegation to PAMASMMA's CognitiveEngine. Voice requires the existing `OPENAI_API_KEY` backend secret, HTTPS, and explicit microphone permission; raw audio storage is disabled and PAMASMMA persists the transcript and assistant response. Migration 014 registers provider sessions server-side, enforces durable delegation idempotency (including transcript-hash conflict detection and cached replay), atomically commits completed voice responses with their idempotency records, and records a usage-ledger row per session. Provider usage/cost capture is not yet complete: rows remain `awaiting_provider` until a trusted provider-side usage source is integrated. Physical Android QA and independent review remain release gates. Multimodal uploads, governed tool execution, approvals, and proactive autonomy remain staged follow-on capabilities; do not infer unrestricted autonomy from the assistant workspace. The JARVIS runtime has no Midas-touch2 integration.

The application code, durable migration path, scheduled-delivery resilience, and CI gates have strong implementation coverage, but production acceptance remains evidence-driven. Outstanding external gates include verified production R2 credentials, exact MCP host-allowlist parity between staging and production, provider OAuth credentials/scopes and approvals, and Meta WhatsApp webhook credentials before customer messaging is activated. Keep the existing Render Free footprint; do not provision paid infrastructure to close these gates.


## Knowledge Training
PAMASMMA includes a governed Knowledge Training subsystem for importing books, notes, documents, subtitles, audio and video. Sources are parsed, chunked, embedded and retrieved as provenance-aware cognitive context; uploads do not silently modify model weights. See `docs/KNOWLEDGE_TRAINING.md` for supported formats, API endpoints and governance.
## Social Growth

PAMASMMA now includes a governed social execution layer at `/social`. It provides provider-neutral account connections, publishing and scheduling, engagement synchronization and replies, analytics adapters, campaign planning, an explicit campaign approval gate, and resilient scheduled delivery with bounded retries and worker leasing. Platform adapters remain isolated from the cognitive engine. See [docs/SOCIAL_GROWTH.md](docs/SOCIAL_GROWTH.md).

## Creative Intelligence and Unified Media

PAMASMMA now exposes image and video work as native capabilities of the main JARVIS/Prime command workspace, rather than requiring users to begin in a separate studio. The dedicated **Creative assets** route remains available for advanced asset management; **Media Studio** remains available at `/media` for governed connected-provider workflows.

### Command-workspace actions

The command workspace exposes four direct actions:

- **Create image** — submit a text-to-image request through the authenticated Image Studio API.
- **Edit image** — choose an owner-owned saved image and create a new edited child asset; the original remains intact.
- **Create video** — submit an asynchronous text-to-video job through the configured Fal provider (PixVerse V6 in the unified command action).
- **Edit video** — choose an owner-owned completed video job and submit an edit job.

Creative requests can be associated with a PAMASMMA project. The shared creative workspace stores typed links between image/video assets and projects or social workspaces, with campaign/brief and lifecycle-role metadata. This allows creative assets to participate in project and campaign workflows instead of living as isolated studio outputs.

### Providers, storage and memory

- Image generation/editing uses the existing Gemini-backed Image Studio adapter.
- Hosted video inference uses Fal's asynchronous API; the API service owns provider credentials and job polling. Render Free remains the control plane; inference is not run on Render.
- Uploaded/generated image bytes are stored privately in Cloudflare R2 when configured; PostgreSQL stores owner-scoped metadata, hashes, prompts, provenance and lifecycle records. Image Studio enforces file type, size, pixel and per-user quota checks.
- Completed video output is copied to private R2 through a bounded streaming transfer (64 MiB maximum). Video generation/editing fails closed when the required private archive storage is unavailable; public object URLs are not the storage model.
- Migration 030 and the Asset Memory service register uploaded/generated images, archived video outputs and Knowledge Training assets in one owner-scoped asset registry. The registry supports metadata search and controlled retrieval while preserving the underlying private-storage boundary.
- Project/campaign links are metadata associations; they do not automatically publish media to a social account.

### Approval and spend governance

- Image generation/editing requires an authenticated, one-use Image Studio approval.
- Video jobs require explicit user confirmation, an idempotency key and a server-enforced maximum-cost ceiling that must cover the backend estimate.
- The command workspace displays a spending ceiling and requires a confirmation checkbox before submission. Displayed estimates are estimates, not guaranteed provider invoices or a substitute for the backend's authoritative estimate.
- Creative generation does not auto-publish, schedule posts, top up provider accounts, or change billing settings. Social publishing remains a separate governed workflow with its own approval controls.
- Provider credentials remain server-side; do not place Fal/Gemini/R2 secrets in frontend configuration, browser storage or prompts.

### Staging deployment and verification snapshot

On 2026-12-30, merge commit `a1d108cd2e9a1225a218e0b027a71b29c6bc89c8` (PR #200) was deployed to the existing Cloudflare staging Worker at [pamasmma.cirvanna-co.workers.dev](https://pamasmma.cirvanna-co.workers.dev). The staging deploy workflow completed successfully. The same commit's GitHub Actions CI completed successfully for backend tests/lint/type checks, frontend type-check/lint/build, Postgres + Valkey durable integration/restore checks, Cloudflare Worker validation and both Docker builds. The Render Free API/CORS/founder-auth smoke checks also passed for that commit.

These checks verify deployment/build and API/auth health; they do **not** prove a paid image or video generation has been executed against live provider billing. End-to-end paid generation still requires explicit spend authorization and a controlled low-cost staging test. Production frontend deployment is not implied by the staging Worker deployment.

See [docs/IMAGE_STUDIO.md](docs/IMAGE_STUDIO.md), [docs/API_FIRST_VIDEO_GENERATION.md](docs/API_FIRST_VIDEO_GENERATION.md), and [docs/media-generation-provider-integration.md](docs/media-generation-provider-integration.md) for detailed contracts, limits and provider boundaries.

## Cloudflare media execution

Video-generation and video-edit jobs can be dispatched through the dedicated Cloudflare media gateway and environment-specific Queues. The API keeps the approved job and provider payload in PostgreSQL; queue messages contain only the job ID, an HMAC-derived owner reference and a payload reference. The internal executor revalidates ownership and uses the existing Fal API key. Direct Fal submission remains a fallback for known pre-enqueue gateway configuration failures.

Staging has an attached single-concurrency queue consumer, bounded retries and a dead-letter queue. A synthetic missing-job message successfully traversed the queue-to-Render executor path and drained to zero backlog without starting a billable media job. Production queue consumption remains disabled until the production R2 bucket credentials are configured and verified.

Media Studio now exposes server-side adapters for JSON2Video, Shotstack and Creatomate when their optional API keys are configured. Composition jobs use the same owner-scoped PostgreSQL ledger, scheduled reconciliation and private R2 archive as native video jobs. The lightweight OpenMontage-compatible browser renderer composes text/storyboard scenes on the user's device and uploads WebM to private Asset Memory; it is not the full upstream OpenMontage toolkit and does not require a paid render server. The full upstream pipeline still requires a compatible Linux/Node/FFmpeg execution host. Open Generative AI/MuAPI remains a separate governed provider/MCP path and may require paid provider credits.

## Hybrid offline workspace

PAMASMMA keeps an encrypted browser-side offline vault for project records and task changes. Mutations are queued with idempotency keys, synchronised when connectivity returns, and checked against server versions so concurrent edits become explicit conflicts rather than silent overwrites. The contacts workspace also supports encrypted offline contact creation. Private conversations, authentication responses, and general API payloads are not cached by the service worker.

## WhatsApp customer assistant

The WhatsApp Cloud API webhook verifies Meta's HMAC signature against the raw request body, persists inbound events to PostgreSQL, and processes them through a dedicated customer-facing persona. Unknown senders are guests by default; they receive no founder memory, MCP access, or action tools. Founder/internal identity is possible only through explicit server-side allowlisting. Outbound free-form replies respect Meta's 24-hour customer-service window.

The durable WhatsApp inbox uses the existing signed QStash J8 heartbeat as a recovery path; the same heartbeat now runs bounded FAL and hosted-composition status reconciliation, avoiding additional recurring schedules on the free QStash account. J9, J10 and J11 remain individually addressable scheduler jobs for controlled/manual triggering. The integration remains inactive until the Meta app secret, webhook verify token, business phone-number ID, and access token are configured in the backend secret store. Do not add those secrets to frontend configuration or source control.

## MCP Connection Catalog

PAMASMMA includes a curated MCP capability catalog and UI discovery layer for high-value integrations spanning executive operations, personal assistance, marketing, customer support, content creation, knowledge and observability.

Core candidates include GitHub, GitLab, Google Workspace expansion, Notion, Slack, Linear, Sentry, HubSpot, Figma, Canva, Google Analytics 4 and Google Search Console. Optional candidates include Jira, Grafana and Apify.

The catalog does not auto-install or trust a server. MCP Registry entries are discovery metadata; endpoint selection, credentials, scopes and enablement remain operator-controlled.


## Engineering governance

PAMASMMA's release gates, security controls, nine-domain engineering standards, and migration requirements are defined in [Engineering Governance](docs/ENGINEERING_GOVERNANCE.md). Every release reports implementation, tests, CI, merge, staging, production, and application verification as separate evidence-backed states.
