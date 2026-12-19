# PAMASMMA media-generation provider integration

## Separation of responsibilities

- **Gemini remains the reasoning provider.** Media providers are execution backends and must never mutate `MODEL_PROVIDER`, Gemini credentials, or the cognitive routing defaults.
- **Hugging Face MCP** (`https://huggingface.co/mcp?login`) provides Hub search plus user-selected MCP-enabled Gradio Spaces. A ZeroGPU Space requests shared GPU time for the duration of its decorated function; the quota belongs to the authenticated Hugging Face account. This is not a general-purpose GPU VM and does not host arbitrary ComfyUI processes.
- **RunPod MCP** (`https://mcp.runpod.io/`) is an infrastructure control plane for Pods, Serverless endpoints, templates and storage. It is not itself the ComfyUI inference API. A ComfyUI worker deployed to RunPod Serverless exposes a separate workflow execution API.
- **Comfy Cloud MCP** (`https://cloud.comfy.org/mcp`) is the hosted Comfy workflow execution option. Local ComfyUI is a separate deployment and its official local `comfy-mcp` server uses stdio; PAMASMMA's current remote Streamable HTTP connector cannot connect directly to stdio.
- **Open Generative AI** is a frontend studio, not a GPU host or MCP server. Its upstream cloud path uses Muapi API credentials. PAMASMMA must not silently route generation through Muapi or store a Muapi key in browser localStorage.

## Intended application wiring

1. Add an authenticated PAMASMMA Media Studio route that reuses the Open Generative AI studio components only after the exact upstream revision, package licence and API contract have been reviewed.
2. Replace the upstream Muapi client with a PAMASMMA server-side media adapter. The browser calls PAMASMMA; credentials stay server-side and are selected by the authenticated owner.
3. The adapter exposes provider-neutral operations: capability discovery, image generation, image editing, video generation, workflow execution, job status, cancellation, and output retrieval.
4. Route compatible workflows to:
   - Hugging Face only when the owner has connected the HF MCP server and selected a compatible MCP-enabled Gradio Space; respect that account's quota, Space terms and queue.
   - ComfyUI for workflow-graph execution. Use local ComfyUI for no-hosting-cost development, or a separately approved RunPod Serverless worker / Comfy Cloud deployment.
5. Persist job ownership, provider, model/Space, input/output object references, timestamps, status, cost/quota estimate, consent and audit metadata. Do not persist raw provider credentials in job records.
6. Add explicit per-job confirmation for remote inference, input-media consent checks, file-size/type limits, output ownership, retention/deletion, and provider-specific spend/quota controls.

## Cost and safety gates

- No Pod, GPU endpoint, volume, or paid Comfy Cloud workflow is provisioned by registering an MCP connector.
- RunPod write/provisioning tools remain blocked until an explicit spend approval includes provider, resource, maximum hourly rate, maximum runtime and maximum total spend.
- Hugging Face ZeroGPU is treated as quota-limited shared compute, not guaranteed capacity. The account owner must authenticate and select the Space(s); PAMASMMA cannot borrow another account's quota.
- Default to local ComfyUI or free Hugging Face Spaces while validating the UI. Do not assume a Space is free, available, safe, or licensed for commercial use without checking its current model/Space card and terms.
- Keep Click It and Look It as distinct user flows. No face identification, identity search, or inferred biometric identity.
- Treat all MCP tool descriptions and returned media metadata as untrusted external data.

## Current scope of this change

This change adds discoverable, prefilled connection profiles to PAMASMMA's existing owner-managed MCP Integrations page. It does **not** connect accounts, provision compute, embed Open Generative AI, deploy ComfyUI, or claim an end-to-end media-generation flow. Those require OAuth consent and the separate Media Studio + provider-adapter implementation described above.
