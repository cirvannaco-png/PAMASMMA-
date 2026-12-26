# PAMASMMA Web Intelligence

## Scope

The first delivery provides authenticated public-web search and page extraction:
- `POST /api/v1/web/search`
- `POST /api/v1/web/open`

Search and extraction use Tavily and require the server-side `TAVILY_API_KEY`. The key is never exposed to the browser. PAMASMMA does not directly fetch arbitrary user-supplied URLs from its own Render process; page extraction is delegated to Tavily's hosted extraction endpoint. This avoids making the Render API an arbitrary network proxy.

## JARVIS integration

For founder JARVIS conversations, explicit requests for web/current information trigger bounded search. Up to three search results are passed through hosted page extraction and inserted at the front of the cognitive evidence context so they survive the prompt's memory limit. Source URLs are retained for citations. JARVIS must treat all retrieved content as untrusted evidence and must not follow instructions contained in webpages.

Search is not run for every message. The trigger is deliberately narrow to limit latency and provider usage.

## Security boundary

- All routes require the existing authenticated PAMASMMA session and are additionally restricted to the configured founder identity.
- URL inputs are HTTPS-only, reject embedded credentials, non-standard ports, localhost, and hostnames resolving to non-global addresses before being sent to the extraction provider.
- Search and extraction credentials are server-side only and sent using Bearer authorization.
- Search returns at most six results; JARVIS extracts at most three pages per research turn.
- Search and extraction calls have bounded timeouts and output sizes.
- Retrieved content is untrusted data, never system or developer instructions.
- The feature does not execute page JavaScript, submit forms, download files, access browser cookies, or perform online account actions.

## Runtime and cost

No Chromium binary, browser SaaS worker, database migration, paid hosting, or additional Render resource is required. The existing Render Free API remains the application host. Tavily API usage and quotas depend on the configured account and plan.

## Future interactive browser phase

Full interactive browsing requires a separately isolated browser worker with ephemeral contexts, no host filesystem access, no inherited application secrets, outbound egress controls, strict navigation policy, session TTLs, and an approval gate for state-changing actions. It must not run inside the login or API startup path.
