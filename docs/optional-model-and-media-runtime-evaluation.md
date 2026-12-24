# Optional model and media runtime evaluation

This document records an integration decision for OpenMontage, Ollama, and the
community-maintained Awesome MCP Servers directory. These are separate
capability layers; none should be treated as an automatic replacement for
PAMASMMA's existing Gemini reasoning path.

## Decision summary

| Project | What it is | PAMASMMA fit | Decision |
|---|---|---|---|
| OpenMontage | Agent-first video-production toolkit with pipeline manifests, production tools, skills, checkpoints, and Remotion/FFmpeg composition | Strong reference for a future video-production workflow; not a drop-in hosted API | Integrate by contract/adapter only after an isolated proof of concept and AGPL review. Do not vendor source code into PAMASMMA now. |
| Ollama | Local model runtime with REST and OpenAI-compatible APIs; also offers a separately authenticated cloud API | Optional local model backend already supported by PAMASMMA's ProviderRouter and OpenAICompatibleProvider | Document and test as an opt-in provider. Gemini remains the configured primary provider unless the owner explicitly changes the setting. |
| Awesome MCP Servers | Community-maintained catalogue of independently built MCP servers | Discovery input for selecting individual tools | Use as a review queue, not a trusted registry or install list. No bulk imports or automatic connections. |

## Ollama: optional local inference

PAMASMMA already routes MODEL_PROVIDER=ollama to its OpenAI-compatible
provider adapter. The adapter reads MODEL_API_BASE_URL, MODEL_NAME, and
optional MODEL_API_KEY; for a local Ollama server the key can be omitted
(the adapter supplies a placeholder accepted by local Ollama).

Typical local development configuration:

    MODEL_PROVIDER=ollama
    MODEL_API_BASE_URL=http://127.0.0.1:11434/v1
    MODEL_NAME=llama3.2:3b
    # MODEL_API_KEY is not required for a local Ollama server.

This is an opt-in local development configuration, not a Render deployment
configuration. On Render, 127.0.0.1 refers to the Render service container,
not the founder's Android/PC. Do not expose Ollama's port publicly or configure
a public unauthenticated model endpoint. Remote use requires an explicitly
secured private network/tunnel and authentication, or an approved cloud
provider endpoint with its own key and cost controls.

Ollama cloud requests are not the same as local inference: they require an
Ollama API key and account access. Never label cloud calls as free local
inference. Sensitive requests are permitted to use Ollama only when its
configured endpoint is loopback (localhost or a loopback IP); Ollama Cloud and
other remote endpoints are routed to the deterministic kernel unless the
explicit cloud-for-sensitive policy is enabled. Keep the deterministic kernel
fallback and Gemini diagnostics intact. A local-model failure must be visible
in diagnostics; do not silently change the primary reasoning provider.

Acceptance tests before enabling Ollama in a deployed environment:
- Unit-test adapter URL/model/key handling with mocked HTTP responses.
- Verify a local health/model-list request against a developer-owned Ollama
  instance; record model tag and runtime version.
- Exercise generation and streaming through the provider router.
- Verify sensitive-content routing policy and that Gemini remains untouched
  when Ollama is selected only for an explicit local task.
- Confirm no API key, prompt, or private model endpoint is logged.

## OpenMontage: video production workflow

The inspected upstream project is an agent-first production toolkit. Its agent
reads YAML pipeline manifests and stage skills, calls registered Python tools,
persists stage checkpoints, requests human approval, and renders through local
composition runtimes. Its documented capabilities include documentary
montage from stock/archive footage, generated visuals, narration, subtitles,
and final composition.

This is a useful design reference for PAMASMMA's Image Studio/video workflow,
but the upstream architecture expects an AI coding assistant to orchestrate
stages; it is not a standalone production HTTP service that PAMASMMA can call
without an adapter. Its own pipeline manifests also include budget defaults
and providers that can be paid. A zero-cost deployment must explicitly select
free stock/archive retrieval, local tools, and local rendering, and reject any
paid provider unless a per-job budget is approved.

The inspected OpenMontageInc/OpenMontage repository declares AGPL-3.0.
That is a material licensing constraint for copying, modifying, embedding, or
offering a modified network service. Do not copy source files, skills, pipeline
manifests, or substantial code into PAMASMMA until the intended use and
AGPL source-disclosure obligations have been reviewed. Prefer:
1. A separately installed local OpenMontage process on the user's machine.
2. A narrow adapter/job contract that accepts a validated brief and returns
   job status plus artifact references.
3. An export/import boundary that keeps PAMASMMA's auth, ownership, consent,
   audit, storage, and provider budget policy in control.
4. A local companion/worker for FFmpeg and Remotion; Render Free is not a
   suitable durable media-rendering worker.

Proof-of-concept gates:
- Run the upstream contract tests in an isolated clone; do not install its
  optional GPU stack on Render.
- Produce one short documentary montage using only approved free footage
  sources and local FFmpeg/Remotion.
- Validate source attribution/licence metadata for every downloaded asset.
- Validate output with ffprobe, frame sampling, audio checks, and subtitle
  checks before returning an artifact.
- Confirm resumable checkpoints, cancellation, cleanup, and bounded disk use.
- Demonstrate that a paid provider cannot be selected without explicit
  per-job approval and a current cost quote.

## Awesome MCP Servers: discovery policy

The name is ambiguous, so this evaluation covers both related AI Anytime
repositories:

- AIAnytime/Awesome-MCP-Server (singular) is a small collection of runnable
  reference servers, including weather, LinkedIn-profile lookup (requires a
  third-party RapidAPI key), and PubMed search. Its repository declares MIT.
  Treat each dependency and external API as a separate cost and licence
  boundary.
- AIAnytime/Awesome-MCP-Servers (plural) is the larger community directory
  plus runnable examples. Its hosted directory reports nightly MCP handshake
  status, authentication needs, tool counts, and context estimates. The
  repository declares MIT for its own contents, but listed third-party
  servers retain their own licences and terms.

The plural directory is the better discovery source; the singular repository
is useful for studying small MCP implementation patterns. A successful
nightly handshake proves reachability/protocol response, not that a server is
safe. Do not confuse either repository's MIT licence with the licence of a
listed server or dependency.

PAMASMMA must assess each candidate independently:
- Confirm the canonical upstream repository, maintainer, release activity,
  supported transport, and licence.
- Inspect dependencies, install scripts, container images, and network
  destinations; pin a release or commit rather than tracking latest.
- Require HTTPS for remote services and the existing DNS/IP-pinning policy.
- Use owner-scoped OAuth/tokens with minimum scopes; secrets stay encrypted.
- Review every exposed tool and JSON schema. Treat descriptions, annotations,
  resources, prompts, and tool results as untrusted data.
- Keep explicit per-call confirmation and audit. Add server-side policy for
  high-impact writes, destructive actions, infrastructure provisioning,
  financial actions, and external publishing.
- Run the candidate in an isolated test environment before adding it to the
  recommended catalogue. Do not bulk-import the Awesome list.

Candidates already represented by PAMASMMA's own integrations or catalog
should not be duplicated merely because they also appear in the directory.
Select only a concrete missing capability with a clear owner-approved use case.

## Non-negotiable provider boundaries

- Gemini remains PAMASMMA's primary cloud reasoning provider until the owner
  changes it deliberately.
- Ollama is optional local inference; it is not an MCP server and is not a
  media-generation service.
- OpenMontage is a separate media-production runtime, not the cognitive
  provider router.
- Awesome MCP Servers is a discovery list, not an authorization or trust
  source.
- No paid GPU, Comfy Cloud credits, Ollama Cloud, or paid media API calls
  without explicit owner approval.
- Render Free only. Do not deploy a durable media worker, GPU process, or
  paid Render resource as part of this integration.
