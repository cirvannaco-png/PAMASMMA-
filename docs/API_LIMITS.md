# PAMASMMA API input and capacity limits

These are intentional server-side safety bounds, not a general word quota.

| Surface | Current bound | Behavior |
| --- | ---: | --- |
| Founder bootstrap credential | 1–256 characters | Longer values are rejected; comparison is constant-time. |
| Founder bootstrap login | 5 attempts/minute per IP | Authentication endpoint limit; HTTP 429 includes retry guidance. |
| Authentication route | 5 requests/minute per IP | Middleware-level route limit. |
| General API route | 60 requests/minute per IP | Middleware-level route limit. |
| Cognitive route | 20 requests/minute per IP | Middleware-level route limit. |
| Global API | 120 requests/minute per IP | Middleware-level limit. |
| One cognitive message | 1–32,000 characters | Pydantic rejects larger messages. |
| Messages in one invocation | 1–50 | Pydantic rejects larger arrays. |
| Gemini output | Up to 8,192 tokens | Configured independently from the generic provider budget. |
| Generic provider output budget | 2,048 tokens by default | Used by the cognitive engine when invoking its provider router. |

## Founder sign-in environment

The Android package and production web client point to the production API service. The reusable founder credential must therefore match `PAMASMMA_BOOTSTRAP_TOKEN` configured on that production API service. A staging secret will not authenticate against production. The sign-in page now says production explicitly.

Never put the bootstrap token in source control, APK assets, browser storage, screenshots, or support messages. Do not expose an endpoint that returns the configured secret.

## Rate-limit interpretation

Authentication has both middleware-level and endpoint-specific protection. These are separate counters and should not be interpreted as one shared counter. Repeated attempts can therefore encounter HTTP 429 before the minute window resets.

Do not raise limits globally to mask authentication or provider failures. Tune per-route limits only after observing real usage and abuse patterns.

## Cognitive context and output

The 32,000-character per-message and 50-message request bounds are transport validation limits, not a guarantee that the entire request fits the selected model's context window. The cognitive context assembler and provider/model context limits still govern what can be sent to inference. The generic 2,048-token output budget is currently passed by the cognitive engine; Gemini's separate 8,192-token setting should not be assumed to override it without verifying the provider adapter's handling.

Long-running conversations should be summarized/compressed before inference rather than bypassing input validation or blindly increasing payload sizes.
