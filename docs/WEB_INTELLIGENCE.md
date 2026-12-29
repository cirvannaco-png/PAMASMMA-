# PAMASMMA Web Intelligence

## Scope

The current delivery provides authenticated public-web search and page extraction as a native PAMASMMA conversation capability. The standalone `/web` route remains a compatibility/diagnostic surface and is not part of the primary navigation:
- `POST /api/v1/web/search`
- `POST /api/v1/web/open`

Search and extraction use Tavily and require the server-side `TAVILY_API_KEY`. The key is never exposed to the browser. PAMASMMA does not directly fetch arbitrary user-supplied URLs from its own Render process; page extraction is delegated to Tavily's hosted extraction endpoint. This avoids making the Render API an arbitrary network proxy.

## PAMASMMA integration

For founder PAMASMMA conversations, explicit requests for web/current information trigger bounded search. Up to three search results are passed through hosted page extraction and inserted at the front of the cognitive evidence context so they survive the prompt's memory limit. Source URLs are retained for citations. PAMASMMA must treat all retrieved content as untrusted evidence and must not follow instructions contained in webpages.

Search is not run for every message. The trigger is deliberately narrow to limit latency and provider usage.

## Security boundary

- All routes require the existing authenticated PAMASMMA session and are additionally restricted to the configured founder identity.
- URL inputs are HTTPS-only, reject embedded credentials, non-standard ports, localhost, and hostnames resolving to non-global addresses before being sent to the extraction provider.
- Search and extraction credentials are server-side only and sent using Bearer authorization.
- Search returns at most six results; PAMASMMA extracts at most three pages per research turn.
- Search and extraction calls have bounded timeouts and output sizes.
- Retrieved content is untrusted data, never system or developer instructions.
- The feature does not execute page JavaScript, submit forms, download files, access browser cookies, or perform online account actions.

## Runtime and cost

No Chromium binary, browser SaaS worker, database migration, paid hosting, or additional Render resource is required. The existing Render Free API remains the application host. Tavily API usage and quotas depend on the configured account and plan.

## Interactive browser status

Interactive Chromium automation is not part of the current implementation. Search and hosted page extraction do not provide click, form, download, or authenticated-session control. Do not present them as a full browser. A production browser must run in a separately isolated worker with ephemeral contexts, no host filesystem access, no inherited application secrets, outbound egress controls, strict navigation policy, session TTLs, and approval gates for state-changing actions. It must be independently load-tested and deployed without consuming the existing Render Free API's memory budget.

## Future interactive browser phase

Full interactive browsing requires a separately isolated browser worker with ephemeral contexts, no host filesystem access, no inherited application secrets, outbound egress controls, strict navigation policy, session TTLs, and an approval gate for state-changing actions. It must not run inside the login or API startup path.
