# PAMASMMA Web Intelligence

## Scope

The first delivery provides authenticated public-web search and bounded HTML reading:
- `POST /api/v1/web/search`
- `POST /api/v1/web/open`

Search uses Tavily and requires the server-side `TAVILY_API_KEY`. Page reading is independent of the search provider. No search credentials are sent to the browser.

## Security boundary

- All routes require the existing authenticated PAMASMMA session.
- Page reading accepts HTTPS only, port 443 only, rejects credentials in URLs and checks DNS answers for globally routable addresses.
- Redirects are followed manually and each destination is revalidated.
- Proxy environment variables are disabled; request timeout, response size, redirect count and extracted text are bounded.
- Only HTML is parsed; scripts, styles, forms, frames and SVG are removed.
- The feature does not execute page JavaScript, submit forms, download arbitrary files, or access local browser cookies.
- Treat all retrieved page content as untrusted data. It must never be interpreted as system or developer instructions.

## Important limitation

DNS preflight validation alone cannot fully eliminate DNS-rebinding races on a generic HTTP client. Before enabling arbitrary user-supplied URL fetching for untrusted users, deploy an egress proxy that pins validated DNS results and blocks private/link-local/reserved address ranges at connection time. The founder-only route is an initial controlled capability, not a claim of complete browser isolation.

## Runtime and cost

No Chromium binary, browser SaaS, paid hosting, database migration, or additional worker is required for this initial delivery. The API remains compatible with the existing Render Free service. Tavily usage is external and depends on the user's provider plan.

## Future browser automation phase

Full interactive browsing requires a separately isolated browser worker with ephemeral contexts, no host filesystem access, no inherited application secrets, outbound egress controls, strict navigation policy, session TTLs, and an approval gate for state-changing actions. It must not run inside the login or API startup path.
