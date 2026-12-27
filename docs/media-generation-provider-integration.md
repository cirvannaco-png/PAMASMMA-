# PAMASMMA media-generation provider integration

## Separation of responsibilities

- **Gemini remains the reasoning provider.** Media providers are execution backends and must never mutate `MODEL_PROVIDER`, Gemini credentials, or the cognitive routing defaults.
- **Hugging Face MCP** (`https://huggingface.co/mcp?login`) provides Hub search plus user-selected MCP-enabled Gradio Spaces. A ZeroGPU Space requests shared GPU time for the duration of its decorated function; the quota belongs to the authenticated Hugging Face account. This is not a general-purpose GPU VM and does not host arbitrary ComfyUI processes.
- **RunPod MCP** (`https://mcp.runpod.io/`) is an infrastructure control plane for Pods, Serverless endpoints, templates and storage. It is not itself the ComfyUI inference API. A ComfyUI worker deployed to RunPod Serverless exposes a separate workflow execution API.
- **Comfy Cloud MCP** (`https://cloud.comfy.org/mcp`) is the hosted Comfy workflow execution option. Local ComfyUI is a separate deployment and its official local `comfy-mcp` server uses stdio; PAMASMMA's current remote Streamable HTTP connector cannot connect directly to stdio.
- **Open Generative AI** is the creative studio; its documented MCP connection is the separate MuAPI hosted Streamable HTTP server at `https://api.muapi.ai/mcp`. PAMASMMA registers this as the `open-generative-ai` provider profile with a user-supplied Bearer token stored encrypted. The provider can consume paid credits; PAMASMMA blocks account top-ups and API-key creation/deletion server-side, and requires explicit confirmation for generation calls.

## Intended application wiring

1. Add an authenticated PAMASMMA Media Studio route that reuses the Open Generative AI studio components only after the exact upstream revision, package licence and API contract have been reviewed.
2. Replace the upstream Muapi client with a PAMASMMA server-side media adapter. The browser calls PAMASMMA; credentials stay server-side and are selected by the authenticated owner.
3. The adapter exposes provider-neutral operations: capability discovery, image generation, image editing, video generation, workflow execution, job status, cancellation, and output retrieval.
4. Route compatible workflows to:
   - Hugging Face only when the owner has connected the HF MCP server and selected a compatible MCP-enabled Gradio Space; respect that account's quota, Space terms and queue.
   - ComfyUI for workflow-graph execution. Use local ComfyUI for no-hosting-cost development, or a separately approved RunPod Serverless worker / Comfy Cloud deployment.
5. Persist job ownership, provider, model/Space, input/output object references, timestamps, status, cost/quota estimate, consent and audit metadata. Do not persist raw provider credentials in job records.
6. Add explicit per-job confirmation for remote inference, input-media consent checks, file-size/type limits, output ownership, retention/deletion, and provider-specific spend/quota controls.


## Open Generative AI / MuAPI MCP

The Open Generative AI project exposes image, video, audio, editing, lip-sync and model-discovery studios. Its maintainer points MCP clients to the separate MuAPI MCP service:

- Streamable HTTP endpoint: `https://api.muapi.ai/mcp`
- Authentication: `Authorization: Bearer <user-owned MuAPI API key>`
- PAMASMMA connection profile: `open-generative-ai`
- The owner enters the key directly in PAMASMMA's encrypted MCP credential field. Never paste it into chat, a prompt, a URL, or browser storage.
- Media Studio discovers tools from the connected server and requires explicit confirmation before each operation. Provider-side inference may consume paid credits; check current model pricing and account balance before approving.
- PAMASMMA blocks `muapi_account_topup`, `muapi_keys_create`, and `muapi_keys_delete` server-side and audits those blocked attempts. Billing and key lifecycle remain on the provider's own account dashboard.
- A MuAPI key is not included with PAMASMMA and no free inference quota is promised. Registering the connector does not create or top up an account.

Open Generative AI's desktop/local mode is a separate application. A local model can run without MuAPI inference only when the required model weights and suitable hardware are available. A local desktop service is not automatically reachable from PAMASMMA's Render backend.

## OpenMontage local video production

OpenMontage is an agent-operated local production toolkit, not a hosted remote MCP endpoint. PAMASMMA exposes a setup link in Media Studio but does not claim that a remote OpenMontage connector is connected. See [OPENMONTAGE_LOCAL_RUNTIME.md](./OPENMONTAGE_LOCAL_RUNTIME.md) for the local setup and hand-off boundary.

## Cost and safety gates

- No Pod, GPU endpoint, volume, or paid Comfy Cloud workflow is provisioned by registering an MCP connector.
- PAMASMMA enforces a server-side no-paid-use policy for the official Comfy Cloud MCP host: only a small allowlist of free discovery/usage-inspection tools is callable. Generation and workflow execution tools are blocked and audited even when a client submits `confirmed=true`. Do not relax this default without a separate owner-approved spend policy, server-side budget limits, and bypass tests.
- RunPod is not discoverable in PAMASMMA's provider catalogue. The backend also rejects every tool invocation to the official mcp.runpod.io host and records it as blocked. Do not re-enable it until a server-side spend-approval model enforces provider, resource type, maximum hourly rate, maximum runtime, maximum total spend, and teardown verification.
- Hugging Face ZeroGPU is treated as quota-limited shared compute, not guaranteed capacity. The account owner must authenticate and select the Space(s); PAMASMMA cannot borrow another account's quota.
- Default to local ComfyUI or free Hugging Face Spaces while validating the UI. Do not assume a Space is free, available, safe, or licensed for commercial use without checking its current model/Space card and terms.
- Keep Click It and Look It as distinct user flows. No face identification, identity search, or inferred biometric identity.
- Treat all MCP tool descriptions and returned media metadata as untrusted external data.

## Current implementation status

Main now includes discoverable Hugging Face and Comfy Cloud profiles and a PAMASMMA-native Media Studio route at `/media`. The route lists enabled owner-connected Hugging Face / Comfy Cloud connectors, discovers provider tools, filters to media-related tools, displays the provider tool schema/description, and requires explicit confirmation before calling the selected MCP tool. RunPod is deliberately excluded from the catalogue and blocked server-side pending a dedicated spend-policy implementation. Comfy Cloud workflow execution and generation are blocked server-side; only explicitly enumerated free discovery and usage-inspection tools are allowed. This is a thin governed MCP client, not a clone or vendored copy of the upstream Open Generative AI studio.

The upstream Open Generative AI project is MIT-licensed, but its documented cloud generation path is Muapi-specific and its local inference path is packaged for the desktop app. It stores API keys in browser localStorage and uses Muapi upload/prediction APIs. PAMASMMA must not embed that client unchanged. A proper integration requires adapting its studio components to a PAMASMMA server-side provider adapter, removing Muapi-specific API-key and upload assumptions, and testing every model's mapping to ComfyUI workflows or selected Hugging Face Spaces. This remains an explicit follow-on acceptance item.

The current Media Studio is ready for provider discovery and governed MCP invocation after owner OAuth consent, but image/video output rendering and job lifecycle UX still require provider-specific adapters. No account has been connected, no GPU has been provisioned, and no paid inference service has been activated.
