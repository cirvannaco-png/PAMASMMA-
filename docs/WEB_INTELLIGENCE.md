# PAMASMMA Web Intelligence

## Scope

PAMASMMA has two complementary public-web capabilities:

- Authenticated search and hosted page extraction:
  - `POST /api/v1/web/search`
  - `POST /api/v1/web/open`
- Isolated, rendered browser automation:
  - `POST /api/v1/browser/run`
  - Cloudflare Worker: `https://pamasmma-browser.cirvanna-co.workers.dev`

The standalone `/web` route remains a compatibility/diagnostic surface, not a primary navigation feature. Web search and browsing are native capabilities of PAMASMMA's conversation and orchestration layer.

## Search and research

Search and extraction use Tavily and require the server-side `TAVILY_API_KEY`. The key is never exposed to the browser. For founder PAMASMMA conversations, explicit requests for current or online information trigger bounded search. Up to three search results are passed through hosted extraction and inserted at the front of the cognitive evidence context. Source URLs are retained for citations.

Search is not run for every message. Retrieved content is untrusted evidence, never system or developer instructions.

## Interactive browser

The isolated browser worker uses Cloudflare Browser Run and Playwright. It supports HTTPS navigation, read-only anchor following, page text extraction, short waits and scrolling. PAMASMMA invokes it natively from ordinary conversation requests whenever a user supplies a URL and asks to read, review, inspect, summarize, audit, or otherwise examine the linked page or repository. Users do not need to say "browse" or open a separate workspace. Long-form page text is bounded at 30,000 characters by the worker and 24,000 characters in the reasoning evidence window; retrieved content remains untrusted evidence.

The Render API does not launch Chromium. Each browser task runs in a remote ephemeral session that is closed after completion. The backend exposes a founder-authenticated browser endpoint and never forwards browser credentials to the frontend.

## Security boundary

- Backend endpoints require the existing authenticated PAMASMMA session and are restricted to the configured founder identity.
- Browser-worker requests use a high-entropy shared bearer secret stored only in Cloudflare Worker secrets and Render environment variables.
- Browser targets must use HTTPS, standard ports, public hostnames and no embedded credentials.
- Browser requests are restricted to the approved hostname list. Private IP literals, localhost and non-public destinations are rejected before dispatch.
- Only read-only actions are exposed: link navigation, extraction, wait and scroll.
- Form submission, purchases, account changes, downloads, uploads and arbitrary button clicks are not exposed.
- Browser tasks and outputs are bounded by request size, action count, timeouts and response length.
- Page content is untrusted evidence and must never be treated as instructions.

See [BROWSER_AUTOMATION.md](BROWSER_AUTOMATION.md) for deployment configuration and verification gates.

## Runtime and cost

The existing Render Free API remains the authenticated backend. Browser execution runs on Cloudflare's managed Browser Run infrastructure; it does not require a PC, a local Chrome installation, or another always-on Render service. Cloudflare's published Workers Free allowance includes 10 browser minutes per day and three concurrent browsers. Monitor usage in Cloudflare Browser Run and keep tasks short.

Tavily usage and quotas depend on the configured account and plan. Browser Run usage is separate from Render Free.

## Deployment status

The browser Worker and its Browser Run binding are deployed. The shared secret has been configured on the Worker and saved in the existing Render Free staging API environment. The new backend code remains subject to PR CI, merge and staging deployment verification. Production remains unchanged until staging passes end-to-end checks.
