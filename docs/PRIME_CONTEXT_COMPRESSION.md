# PAMASMMA Prime — context compression

The provider boundary applies deterministic, no-extra-call context compression
before every model generation. It protects the full system prompt and the latest
user request, removes exact duplicate older turns, and uses relevance-weighted
extractive selection for older history when the input budget is exceeded.

Token counts are estimates based on character length (approximately four
characters per token). They are operational indicators, not billing-grade
provider usage. Provider-reported usage should be added when available.

This first release intentionally does not call a second LLM to summarise history:
doing so could cost more than it saves. It also does not cache completions because
cross-user or stale-context cache reuse could leak data or produce incorrect
answers. Cache design requires user-scoped keys, model/prompt versioning, TTLs,
and explicit invalidation.

The compressor does not change authentication, provider selection, safety
boundaries, or MCP execution permissions. It is applied centrally so all
provider calls (including specialists and revisions) receive the same policy.
