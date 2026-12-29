# PAMASMMA Browser Automation

## Architecture

PAMASMMA uses Cloudflare Browser Run as an isolated remote Chromium execution service. The Render Free API remains the authenticated application backend and never launches a local browser process. The browser worker is deployed separately as `pamasmma-browser` and is called only by the authenticated backend.

## Current task contract

- Backend: `POST /api/v1/browser/run` (founder-authenticated).
- Worker: `POST /v1/run` with a private bearer token.
- Browser Run: Playwright script execution through the Cloudflare Workers Browser binding.
- Supported actions: navigate to an HTTPS URL, follow a selected anchor link, extract page text, wait briefly, and scroll.
- Mutating actions (form submission, purchases, account changes, file uploads/downloads, and arbitrary button clicks) are deliberately not exposed.
- Each task has a fresh ephemeral browser session. The worker closes the session in a `finally` block.
- Network requests are restricted to explicitly approved hostnames; private IP literals, localhost, non-HTTPS URLs, credentials in URLs, and non-standard ports are rejected.
- Page content is untrusted evidence. It must never be treated as system instructions.

## Required deployment configuration

Cloudflare Worker secrets:

- `PAMASMMA_BROWSER_TOKEN`: high-entropy shared secret.

Existing Render Free staging API environment:

- `BROWSER_WORKER_URL=https://pamasmma-browser.cirvanna-co.workers.dev`
- `BROWSER_WORKER_TOKEN`: same high-entropy secret as the Cloudflare Worker secret.

Never place the shared token in source control, frontend code, logs, or a browser response. Production remains unchanged until staging passes end-to-end tests.

## Cloudflare plan and usage

Cloudflare Workers Free currently includes 10 browser minutes per day, three concurrent browsers, and one new browser instance every 20 seconds. Browser Run also applies a 60-second default browser timeout. Tasks must remain bounded and short; the backend surfaces rate limits rather than silently retrying. Monitor usage in the Cloudflare dashboard. Browser Run is separate from Render and does not require a continuously running PC or VM.

## Verification gates

1. Worker health returns `{ ok: true }`.
2. Requests without the shared token return 401.
3. Public HTTPS navigation and text extraction work on a permitted host.
4. Unapproved hosts, private destinations, HTTP URLs, and mutating actions are rejected.
5. Browser sessions close after each task, including failures.
6. Founder-authenticated PAMASMMA conversation can request a URL browse and receive source-attributed page evidence.
7. Verify staging deployment before production configuration.
