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
| Gemini output ceiling | Up to 8,192 tokens | Provider router uses the configured Gemini ceiling for Gemini generation. |
| Generic provider output budget | 2,048 tokens by default | Passed by the cognitive engine to non-Gemini providers and used as the fallback budget. |

## Founder sign-in environment

The Android package and production web client point to the production API service. The reusable founder credential must therefore match `PAMASMMA_BOOTSTRAP_TOKEN` configured on that production API service. A staging secret will not authenticate against production. The sign-in page now says production explicitly.

Never put the bootstrap token in source control, APK assets, browser storage, screenshots, or support messages. Do not expose an endpoint that returns the configured secret.

## Rate-limit interpretation

Authentication has both middleware-level and endpoint-specific protection. These are separate counters and should not be interpreted as one shared counter. Repeated attempts can therefore encounter HTTP 429 before the minute window resets.

Do not raise limits globally to mask authentication or provider failures. Tune per-route limits only after observing real usage and abuse patterns.

## Cognitive context and output

The 32,000-character per-message and 50-message request bounds are transport validation limits, not a guarantee that the entire request fits the selected model's context window. Before provider invocation, the provider router estimates the system prompt and conversation history and applies deterministic, extractive compression with a 12,000-token target. The system prompt is preserved, duplicate older messages are removed, and recent history is retained preferentially. The latest user message is retained as the final message; if that message alone exceeds the available budget, it is itself compacted, so callers should not treat the 12,000-token target as a hard cap on the system prompt plus request.

For Gemini, the router passes the configured `GEMINI_MAX_OUTPUT_TOKENS` ceiling (default 8,192; capped by configuration validation) to the Gemini adapter. The adapter clamps the request to the API's supported 8,192-token maximum. The generic `MODEL_MAX_TOKENS` default of 2,048 is used for other providers and as the fallback budget. These values are ceilings, not guaranteed response lengths: model capability, prompt size, safety filtering and provider finish reasons can produce shorter responses.

Gemini 2.5 receives the configured thinking-token budget for the selected task complexity. Gemini 3 receives the configured thinking level. Thinking tokens and candidate output tokens are separate provider concepts; do not add the configured thinking budget to the candidate output ceiling as though they were one shared allowance.

Compression is deterministic and does not make an additional model call. Its token counts are estimates based on text length, not Gemini's authoritative tokenizer. Provider usage metadata is logged when Gemini returns it. Production load tests are still required to validate quality and latency for very long histories and large outputs.

Long-running conversations should be summarized/compressed before inference rather than bypassing input validation or blindly increasing payload sizes.
