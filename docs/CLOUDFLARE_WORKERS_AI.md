# Cloudflare Workers AI through AI Gateway

PAMASMMA keeps Gemini as its primary reasoning provider. Cloudflare Workers AI is an opt-in fallback and is disabled unless explicitly enabled.

## Configuration

Set these server-side environment variables on the PAMASMMA API service:

- `CLOUDFLARE_AI_FALLBACK_ENABLED=true`
- `CLOUDFLARE_AI_ACCOUNT_ID=<Cloudflare account ID>`
- `CLOUDFLARE_AI_API_TOKEN=<token with AI Gateway Run permission>`
- `CLOUDFLARE_AI_GATEWAY_ID=pamasmma` (optional; defaults to `pamasmma`)
- `CLOUDFLARE_AI_MODEL=@cf/meta/llama-3.3-70b-instruct-fp8-fast` (optional)
- `CLOUDFLARE_AI_TIMEOUT_SECONDS=60` (optional)

Never expose the token to the frontend or commit it to the repository. Create a narrowly scoped token with **AI Gateway Run** permission for the `pamasmma` gateway. Do not grant billing, account administration, or deployment permissions.

## Routing and privacy

- Gemini remains primary; Cloudflare is attempted only after Gemini generation fails and the fallback flag is enabled.
- Requests marked sensitive continue to use the local deterministic kernel unless `INTELLIGENCE_CLOUD_FOR_SENSITIVE=true`.
- Workers AI requests pass through the `pamasmma` AI Gateway using the universal `/ai/run` endpoint. Gateway caching, rate limiting, retries, and operational logging apply.
- Request/response payload logging is explicitly disabled by the adapter; gateway telemetry records operational metadata and usage only.
- If Cloudflare is unavailable or fails, PAMASMMA fails closed for the Gemini request rather than silently substituting a lower-quality answer.
- The adapter sends a bounded text prompt and returns text only; tool execution and streaming are not delegated to this provider.
- Logs include provider-reported neuron/token usage and model identity, never prompts, generated content, or credentials.

## Free-tier safety

Cloudflare's account-level free allocation and plan determine whether inference is free. This integration does not change the Cloudflare plan, enable billing, or bypass quotas. Keep the Cloudflare account on Workers Free and monitor account-wide Workers AI usage in Cloudflare. If the account is on a paid Workers plan, requests beyond the included allocation may be billable; the application cannot independently verify or lock the account's billing plan. Cloudflare may reject requests when free-tier limits are reached.

The default fallback model is the non-reasoning `@cf/meta/llama-3.3-70b-instruct-fp8-fast`; reasoning-only outputs are rejected rather than exposed as answers. The gateway is configured with a 300-second cache TTL, sliding rate limit, bounded retries, and a 100,000-log rolling cap. These controls do not authorize paid billing or model usage beyond the free allocation.

This fallback is opt-in. Do not enable it until the account's Workers plan and usage limits have been checked.
