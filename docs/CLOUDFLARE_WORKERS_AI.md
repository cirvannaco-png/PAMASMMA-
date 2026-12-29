# Cloudflare Workers AI and AI Gateway

PAMASMMA keeps Gemini as its primary reasoning provider. Cloudflare Workers AI is an opt-in fallback and is disabled unless explicitly enabled.

## Preferred configuration: shared Cloudflare edge worker

The deployed `pamasmma-browser` Worker exposes an authenticated `POST /v1/infer` route using a Workers AI binding and the `pamasmma` AI Gateway. This avoids placing a separate Cloudflare API token in Render: the backend reuses the existing server-side browser-worker URL and bearer secret.

Set on the staging API service:

- `CLOUDFLARE_AI_FALLBACK_ENABLED=true`
- `CLOUDFLARE_AI_MODEL=@cf/zai-org/glm-4.7-flash` (optional)
- `BROWSER_WORKER_URL=https://pamasmma-browser.cirvanna-co.workers.dev`
- `BROWSER_WORKER_TOKEN=<same secret configured on the Worker>`

The worker requires both the `BROWSER` and `AI` bindings. Never expose its bearer secret to the frontend or commit it to source control.

## Optional direct Workers AI mode

For deployments without the shared worker, configure `CLOUDFLARE_AI_ACCOUNT_ID` and `CLOUDFLARE_AI_API_TOKEN` (Workers AI:Run permission only). Do not grant account administration, billing, or deployment permissions.

## Routing and privacy

- Gemini remains primary; Cloudflare is attempted only after Gemini generation fails and the fallback flag is enabled.
- Requests marked sensitive continue to use the local deterministic kernel unless `INTELLIGENCE_CLOUD_FOR_SENSITIVE=true`.
- Cloudflare requests are bounded to 20 messages, 12,000 characters per message, and 4,096 output tokens.
- If Cloudflare is unavailable or quota-limited, PAMASMMA fails closed for the Gemini request rather than silently substituting a lower-quality answer.
- Logs must not include prompts, generated content, or credentials.

## Free-tier safety

Workers AI includes a shared account allocation of 10,000 Neurons per day on Workers Free. After that, inference fails until the UTC daily reset; Workers Paid charges beyond the included allocation. AI Gateway's core analytics, caching, and rate-limiting features are available on all plans. This integration does not change the Cloudflare plan or enable paid billing. Keep the account on Workers Free and monitor account-wide usage. Browser Run has a separate daily free allowance and separate concurrency/start-rate limits.
