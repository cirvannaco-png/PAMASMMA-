# PAMASMMA Cloudflare media execution architecture

## Scope and deployment boundary

Cloudflare Workers is the low-cost control plane: authenticated job ingress,
queue publication and delivery to a separately isolated executor. Cloudflare
Queues provide buffering and retries. Private R2 buckets hold media objects.
PostgreSQL remains authoritative for user ownership, job state, consent and
audit records.

The Cloudflare Worker does not run arbitrary Python MCP servers, FFmpeg,
Remotion or OpenMontage itself. OpenMontage is an agent-driven production
toolkit and must run in a compatible Python/Node/FFmpeg environment. Its
AGPL-3.0 obligations require a clean integration boundary and license review;
do not vendor its source into PAMASMMA.

## Job contract

The API must first create a durable job row with owner, provider, model,
consent, cost/quota estimate, input/output references and idempotency key.
Only after authorization and explicit per-job approval for remote/billable
inference should it publish this envelope:

- `job_id`: opaque durable job identifier.
- `kind`: image, video, montage, audio or asset_transform.
- `owner_ref`: opaque owner reference; never an email or other PII.
- `payload_ref`: opaque reference to a server-side job payload; never a
  credential or raw provider token.

The Worker validates the envelope and publishes it to an environment-specific
Cloudflare Queue. The implemented API executor is `POST /api/v1/media/internal/execute`.
It requires a distinct bearer secret, validates the HMAC-derived owner reference,
loads the already-approved durable video job from PostgreSQL, submits the Fal
request, and records the provider request ID. Queue delivery is idempotent by job
ID; provider submission ambiguity is failed closed to avoid duplicate billable
submissions. Never trust queue messages as authorization.

## OpenGenerative AI

The upstream Open Generative AI project is MIT-licensed and is a studio
application, not a model runtime. Its hosted generation path is MuAPI-specific;
the upstream desktop app also supports local inference engines on the user's
own machine. PAMASMMA's existing provider profile uses the separate remote MCP
endpoint `https://api.muapi.ai/mcp`, authenticated with the owner's
MuAPI-issued bearer key stored in PAMASMMA's encrypted connector credentials.
Cloudflare can route and queue approved jobs, but it does not provide the model
inference behind that endpoint.

Do not embed the upstream client unchanged: it stores keys in browser
localStorage and assumes MuAPI upload/prediction APIs. Any future studio UI
adaptation must call PAMASMMA server-side adapters and keep keys out of the
browser. Verify every model's API contract and pricing; do not claim that the
open-source UI makes hosted inference free. Require explicit per-job approval
for any provider operation that can consume paid credits.

## OpenMontage

OpenMontage is a local production runtime, not a hosted API. Run it in an
isolated companion with Python, Node.js and FFmpeg. The companion should accept
only signed, schema-validated job envelopes, run in a non-privileged account,
use a restricted workspace, enforce time/CPU/disk limits, disable arbitrary
network access by default, and return output object references rather than
public URLs. The Render Free API must not be repurposed as a video-rendering
worker.

## Free-tier constraints

- Keep Render services on Free; do not create paid Render workers.
- Use Cloudflare Workers Free and the existing staging/production R2 buckets.
- Cloudflare Containers are not assumed available on Free.
- Staging: `pamasmma-media-gateway` has its queue consumer attached, separate ingress/executor secrets configured, and the Render staging API executor URL wired. A synthetic missing-job envelope reached the executor, returned HTTP 200, and drained the queue to zero backlog without invoking Fal or incurring generation cost.
- Production: `pamasmma-media-gateway-production` remains producer-only with no consumer or executor secrets until production R2 credentials are configured and verified.
- Do not activate any paid model, hosted GPU, RunPod resource or MuAPI credits
  without explicit per-job approval.
- Keep staging and production queues, buckets, secrets and callback URLs
  isolated.

## Acceptance tests

1. Unauthenticated job submission returns 401.
2. Oversized or malformed payloads are rejected.
3. Invalid job kinds and malformed identifiers are rejected.
4. A valid authorized envelope is queued and returns 202.
5. Missing executor configuration causes retry, never silent acknowledgement.
11. The executor rejects a mismatched owner reference, job ID, or payload reference.
12. A queued job without a Fal request ID can be submitted once; retries after provider submission ambiguity are not resubmitted.
6. Executor redirects are rejected; only HTTPS non-private destinations are
   accepted.
7. Transient 429/5xx/network errors retry; permanent 4xx failures are handled
   without infinite retries.
8. Duplicate delivery is safe because the executor is idempotent by job ID.
9. PostgreSQL ownership checks and explicit approval happen before enqueue and
   again before execution.
10. Staging and production cannot cross-read one another's assets or secrets.
