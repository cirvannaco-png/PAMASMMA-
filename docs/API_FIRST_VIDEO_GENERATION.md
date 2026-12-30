# PAMASMMA API-first video generation

## Decision
Hosted video-generation APIs are the default execution plane. No persistent GPU server is provisioned. Render Free remains the authenticated control plane; Cloudflare remains the edge and private asset-storage layer; inference runs on provider infrastructure.

## Provider choices
- **fal.ai Model APIs — primary.** Asynchronous generation queue, status polling and broad hosted model catalogue.
- **Open Generative AI via MuAPI MCP — existing governed creative studio integration.** Owner-authorized connector and per-tool spend confirmation remain required.
- **RunPod Serverless — optional future adapter.** Infrastructure API is not the same as a ready-made video model API. Keep disabled until a bounded spend policy and tested endpoint exist.
- **Vast.ai — experimental GPU marketplace.** Host availability, reliability, storage and bandwidth vary; not part of the default production path.

## Initial models
- **fal-ai/pixverse/v6/text-to-video**: short-form and general-purpose generation, 1–15 seconds. Published 720p pricing: $0.045/second without generated audio and $0.060/second with audio.
- **fal-ai/veo3.1/fast**: cinematic generation. The adapter uses a conservative $1.20 eight-second estimate. Recheck provider model pricing and request schema before enabling production.

Prices are estimates, not guarantees. Each paid request requires explicit confirmation and a maximum-cost ceiling at least as high as the server estimate.

## Request lifecycle
1. Authenticated owner selects a model and prompt.
2. PAMASMMA computes the estimate and requires a per-job spend ceiling.
3. Backend writes an owner-scoped job row before provider submission.
4. Backend submits asynchronously to fal. API keys remain server-side.
5. Frontend polls the PAMASMMA job endpoint; backend polls fal.
6. On completion, the backend returns only an HTTPS URL from an allowlisted provider media host.
7. Provider failures are recorded with stable non-secret error codes.

## API
- GET /api/v1/media/providers
- POST /api/v1/media/jobs
- GET /api/v1/media/jobs
- GET /api/v1/media/jobs/{job_id}

## Secrets and deployment
Add FAL_API_KEY (also accepts FAL_KEY and FAL_AI_KEY) (preferred) or FAL_KEY (OpenMontage/fal SDK-compatible alias) only to the staging API service secret store. Never use a frontend-prefixed variable, browser storage, source code or CI log. No production key is enabled by this change.

## Open Generative AI
The upstream studio is separate from its hosted MuAPI inference service. PAMASMMA already has the owner-authorized open-generative-ai MCP profile. Keep that approval and credential boundary; do not embed the upstream client unchanged because it stores keys in browser localStorage and assumes direct MuAPI calls.

## OpenMontage
OpenMontage is an agent-first production toolkit, not a hosted generation API or remote MCP endpoint. Its agent orchestrates pipeline manifests and tools; generation is performed by configured providers. Keep upstream source separate under its AGPL-3.0 licence (https://github.com/OpenMontageInc/OpenMontage). PAMASMMA can use hosted APIs for generated shots and pass approved briefs/assets into an OpenMontage production workflow. A fully automated OpenMontage executor still needs a compatible isolated Python/Node/FFmpeg runtime and authenticated job bridge; it is not run on Render Free or a standard Worker.

## Cloudflare and Render
- No GPU inference or video rendering runs on Render Free.
- Keep Cloudflare Workers as the edge/control-plane layer and existing private R2 buckets as the durable asset target.
- Generated video outputs are copied to the existing private R2 bucket through a bounded 64 MiB streaming transfer when R2 is configured. Larger outputs remain at the provider URL; do not increase the cap or introduce unbounded buffering on Render Free.
- Do not enable existing queue consumers until a trusted executor and staging end-to-end verification exist.
- Keep staging and production secrets, queues and R2 credentials isolated.

## Acceptance checklist
- [ ] Apply migration 028 in staging.
- [ ] Add staging-only FAL_API_KEY (also accepts FAL_KEY and FAL_AI_KEY).
- [ ] Verify unauthenticated access is rejected.
- [ ] Verify missing provider key fails closed.
- [ ] Verify unconfirmed requests and insufficient cost ceilings are rejected.
- [ ] Verify user ownership isolation and idempotency.
- [ ] Verify queued, in-progress, completed and failed provider states.
- [ ] Verify untrusted output URLs are rejected.
- [ ] Run backend/frontend/Docker CI and staging UI tests.
- [ ] Run one deliberately low-cost generation only after the owner approves the provider spend.

This is an integration foundation, not evidence of a live provider account, credits, deployed studio, or remote OpenMontage runtime.
