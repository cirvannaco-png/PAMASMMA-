# Cloudflare Workers AI and AI Gateway

PAMASMMA uses Gemini as its configured reasoning provider. Cloudflare Workers AI is also enabled as the routine/moderate fast path by default when the authenticated edge worker or direct Workers AI credentials are configured. Complex and strategic requests remain on Gemini.

## Preferred configuration: shared Cloudflare edge worker

The deployed \`pamasmma-browser\` Worker exposes an authenticated \`POST /v1/infer\` route using a Workers AI binding and the \`pamasmma\` AI Gateway. This avoids placing a separate Cloudflare API token in Render: the backend reuses the existing server-side browser-worker URL and bearer secret.

Configure the API service with:

- \`CLOUDFLARE_AI_ROUTINE_ENABLED=true\`
- \`CLOUDFLARE_AI_MODERATE_ENABLED=true\`
- \`CLOUDFLARE_AI_FALLBACK_ENABLED=true\` to enable Cloudflare as a fallback when Gemini generation fails
- \`CLOUDFLARE_AI_MODEL=@cf/zai-org/glm-4.7-flash\` (optional)
- \`CLOUDFLARE_AI_MAX_OUTPUT_TOKENS=1536\` (bounded fast-path output; default 1,536)
- \`CLOUDFLARE_AI_TIMEOUT_SECONDS=25\` (per-request deadline; default 25 seconds)
- \`BROWSER_WORKER_URL=https://pamasmma-browser.cirvanna-co.workers.dev\`
- \`BROWSER_WORKER_TOKEN=<same secret configured on the Worker>\`

The Worker requires both the \`BROWSER\` and \`AI\` bindings. Never expose its bearer secret to the frontend or commit it to source control.

## Optional direct Workers AI mode

For deployments without the shared Worker, configure \`CLOUDFLARE_AI_ACCOUNT_ID\` and \`CLOUDFLARE_AI_API_TOKEN\` with Workers AI:Run permission only. Do not grant account administration, billing, or deployment permissions.

## Routing and privacy

- Routine and moderate non-sensitive requests use Workers AI when its fast-path controls are enabled. Routine requests skip parallel specialist model calls and a second model-based revision round-trip; deterministic critic and evidence checks still run.
- Complex and strategic requests use Gemini.
- If the Cloudflare fast path fails, PAMASMMA retries the request through Gemini.
- If Gemini fails, Cloudflare is attempted only when \`CLOUDFLARE_AI_FALLBACK_ENABLED=true\`; otherwise the request fails rather than silently substituting a local low-quality answer.
- Requests marked sensitive continue to use the local deterministic kernel unless \`INTELLIGENCE_CLOUD_FOR_SENSITIVE=true\`.
- Cloudflare requests are bounded by the provider adapter and do not include provider credentials in request payloads.
- Logs must not include prompts, generated content, or credentials.

## Free-tier safety

Workers AI includes a shared account allocation of 10,000 Neurons per day on Workers Free. After that, inference fails until the UTC daily reset; Workers Paid charges beyond the included allocation. AI Gateway core analytics, caching, and rate limiting are available on all plans. This integration does not change the Cloudflare plan or enable paid billing. Keep the account on Workers Free and monitor account-wide usage. Browser Run has a separate daily free allowance and separate concurrency/start-rate limits.
