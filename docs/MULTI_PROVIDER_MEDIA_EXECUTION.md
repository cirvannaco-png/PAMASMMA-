# Multi-provider media execution architecture

## Decision

PAMASMMA will expose one governed media-job interface backed by multiple independently connectable execution adapters. No renderer is the mandatory or exclusive provider. Gemini remains the reasoning/orchestration model; it is not silently replaced by a media vendor.

This is a provider integration boundary, not a promise that every vendor is free or that every provider supports every capability.

## Provider classes

Keep generation and composition/rendering separate:

| Provider | Class | Initial capabilities | Connection |
|---|---|---|---|
| Gemini Image | Native generation | Image generation/editing | Existing server-side Gemini configuration |
| Open Generative AI / MuAPI | Hosted generation | Provider-exposed image, video, audio and editing models | Existing remote MCP profile and encrypted owner Bearer credential; direct API adapter can be added where the API contract is stable |
| Hugging Face Spaces | Hosted/community inference | Space-specific image/video/workflow inference | Existing MCP profile; require user-selected Space and quota/terms disclosure |
| Comfy Cloud | Hosted workflow execution | ComfyUI graphs and supported media workflows | Existing MCP profile; preserve current server-side no-paid-execution policy until a budget gate exists |
| JSON2Video | Composition/rendering | Scene composition, captions, voiceover and MP4 render | Direct API adapter using a least-privilege Render key |
| Shotstack | Composition/rendering | Timeline/edit JSON and render | Direct API adapter; sandbox and production environments remain distinct |
| Creatomate | Template rendering | Template-driven image/video exports | Direct API adapter; free preview limits must be visible |
| OpenMontage | Full production pipeline | Research/asset selection, script/narration, subtitles, review and FFmpeg/Remotion render | Separate cloud worker runtime; not represented as a remote MCP endpoint unless upstream provides one |

Provider discovery and registration must not imply that credentials exist, a provider is connected, quota is available, or a paid action is approved.

## Provider-neutral job contract

Implement a common interface with these operations:

- `capabilities()`: report supported operations, accepted media types, formats, duration/resolution bounds and whether execution is local, hosted API, or cloud worker.
- `submit(job, credential_context)`: validate and submit one job; return a provider job ID and normalized state.
- `get_status(provider_job_id)`: return queued/running/succeeded/failed/cancelled plus safe progress metadata.
- `cancel(provider_job_id)`: best-effort cancellation with explicit provider capability reporting.
- `fetch_result(provider_job_id)`: return validated output metadata and a controlled download stream/reference.

Normalized job states: `awaiting_approval`, `queued`, `running`, `succeeded`, `failed`, `cancel_requested`, `cancelled`, `expired`.

Every job records owner, provider, operation, model/template/workflow, input asset IDs, output asset IDs, provider job ID, timestamps, retry count, estimated/actual cost where supplied, approval ID, consent metadata, and sanitized error code. Never store raw API keys in jobs or logs.

## Routing and fallback

1. Select only providers that advertise the requested capability and pass current health/configuration checks.
2. Prefer the user's explicit provider choice. If automatic routing is enabled, rank by user-selected quality, latency, quota and cost preferences.
3. Never switch to a potentially billable provider silently. Fallback across providers requires the same approval scope and a cost ceiling that covers the fallback.
4. Never route a workflow to a provider whose license, content policy, data region, or quota requirements are not satisfied.
5. Do not treat a catalogue entry or an MCP tool description as a trusted provider, capability declaration, or spend authorization.

## Cloud OpenMontage worker

OpenMontage is an agent-first local toolkit with Python, Node.js, FFmpeg and Remotion dependencies. It is not a hosted HTTP MCP service. Its documented architecture relies on an AI agent as the control plane, so simply running its repository in a container does not make it an automated PAMASMMA service.

The target design is:

`PAMASMMA API / Gemini orchestrator -> durable job queue -> authenticated OpenMontage worker -> R2 object storage -> PAMASMMA asset library`

The worker must:

- Run in an isolated Linux container with pinned Python/Node/FFmpeg versions and non-root execution.
- Pull only user-authorized input assets from private object storage using short-lived signed URLs or scoped object credentials.
- Execute one bounded job in a temporary workspace with CPU, memory, disk, wall-clock and output-size limits.
- Have no general-purpose cloud credentials, no access to PAMASMMA database credentials, and no unrestricted inbound network.
- Require explicit per-job approval before paid model calls, stock downloads with uncertain licences, external publishing, or overwriting assets.
- Upload output to R2 using scoped credentials and return a signed result manifest; PAMASMMA validates the manifest and file type before importing assets.
- Support heartbeat, cancellation, timeout, retry/idempotency, cleanup, audit and worker-version reporting.
- Keep OpenMontage upstream source separate from PAMASMMA. Review the upstream AGPL-3.0 obligations before modifying or offering a network-hosted derivative.

### Cloud runtime choice

Cloudflare Containers is the preferred first deployment target because PAMASMMA already uses Cloudflare services and Containers can run full Linux/container workloads. It is available on the Workers Paid plan, not the free Workers plan. Use Workers/Queues for dispatch and R2 for durable media; container-local disk is scratch space only.

Alternatives:
- RunPod Pods support custom Docker images and persistent volumes and are suitable for burst compute, but compute and storage are metered. A GPU is not required for basic FFmpeg/Remotion rendering; GPU is only justified for selected local inference workloads.
- A DigitalOcean Droplet is a conventional always-on Linux VM option. It is not free and needs enough RAM/disk for Node, Python, FFmpeg and intermediate video files. Avoid the smallest memory tier for production rendering.

Do not provision any paid container, VM, GPU, volume or paid plan without a separate explicit spend approval. Keep the PAMASMMA API on Render Free; do not move video rendering onto Render.

## Security and spend controls

- API keys are stored in the existing encrypted per-user credential system, never browser localStorage, query strings, job payloads or logs.
- Use minimum provider permissions (for example JSON2Video Render role, not Editor/Manager) and separate staging/production keys.
- Require a fresh approval record before each potentially billable job. The approval includes provider, operation, maximum estimated cost, currency, duration/resolution limits and expiry.
- Enforce server-side maximum spend and maximum job duration; do not trust frontend confirmation alone.
- Restrict outbound fetches to approved provider endpoints and validated asset hosts; defend against SSRF, redirects to private addresses, oversized downloads and MIME spoofing.
- Verify provider webhooks and signed worker manifests. Polling is the fallback where signed webhooks are unavailable.
- Keep publishing separate: a completed video enters the user's private asset library and is not auto-published.

## Delivery sequence and acceptance gates

1. **Adapter contract and job persistence:** migrations, provider registry, common schemas, ownership checks, audit and approval linkage.
2. **Hosted render adapters:** JSON2Video, Shotstack and Creatomate; mocked contract tests, real sandbox connection tests, status polling/webhooks, cancellation behavior and output import.
3. **OpenMontage cloud worker:** container image, authenticated dispatch, queue, scoped R2 transfer, worker heartbeat, safe execution limits, result verification and cleanup.
4. **Media Studio UI:** provider selection, capability display, cost/quota disclosure, job progress, cancellation, retry and asset preview.
5. **Acceptance:** backend and frontend tests, provider contract tests, security tests, CI green, staging deployment verified by exact commit, live sandbox render from each configured provider, and a real OpenMontage worker job. Production rollout follows staging acceptance.

No integration is considered complete merely because a connector appears in the catalogue, a key is saved, a branch is merged, or a deployment has started.


## Implemented in PAMASMMA

The current implementation is split by execution class:

- **Generative video:** the existing fal.ai adapter retains explicit model/cost confirmation and Cloudflare Queue ingress where configured.
- **Hosted composition:** JSON2Video, Shotstack and Creatomate have server-side submit/status adapters. Credentials are optional deployment secrets and are never returned to the browser.
- **Durable lifecycle:** composition requests are stored in `pamasmma_media_generation_jobs`; idempotency is owner-scoped; scheduled reconciliation checks provider state; completed MP4/WebM outputs are copied into private R2 and registered in Asset Memory.
- **Device-local OpenMontage-compatible renderer:** Media Studio can build a text storyboard, render WebM with the browser's Canvas/MediaRecorder APIs, and upload the result to private R2 Asset Memory. This is a lightweight PAMASMMA renderer, not a deployment of the full upstream OpenMontage repository.
- **Cloudflare media gateway:** Queue ingress and authenticated relay remain separate from the provider API. Queue messages contain opaque job references, not prompts or provider secrets.

### Optional environment configuration

Set these only in the backend secret store:

- `JSON2VIDEO_API_KEY`
- `SHOTSTACK_API_KEY` and `SHOTSTACK_ENVIRONMENT=stage` (use `v1` only after a production provider account is approved)
- `CREATOMATE_API_KEY`

Provider keys are not required for the device-local browser renderer. Hosted provider submission remains disabled until the relevant key is present.

### Spend and runtime limits

The user must supply a current provider estimate and explicitly approve a maximum for each hosted composition job. PAMASMMA records this approval ceiling; it is **not** a vendor-side hard billing cap. Provider pricing, quotas and free tiers remain controlled by each provider. PAMASMMA does not provision paid Cloudflare Containers, GPUs, VMs or Render plans. Browser rendering uses the user's device and exports WebM; it is not a replacement for the complete upstream OpenMontage toolchain.

### Remaining live acceptance

Mocked adapter contracts and CI are not equivalent to live provider acceptance. A sandbox render for JSON2Video, Shotstack and Creatomate requires each provider's API key and an approved provider account. The full upstream OpenMontage cloud worker remains intentionally unavailable until a separate execution host and spend approval exist.
