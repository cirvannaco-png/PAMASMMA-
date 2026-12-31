# PAMASMMA Cloudflare media gateway

This Worker is a small, environment-isolated ingress and queue relay. It does
not execute arbitrary MCP tools, run FFmpeg, or claim that OpenMontage is a
hosted Cloudflare service.

## Runtime contract

- `GET /health`: non-sensitive liveness information.
- `POST /v1/jobs`: accepts a small job envelope after bearer authentication.
- Queue consumer: forwards jobs to a separately deployed HTTPS media executor.
- R2 remains private and PostgreSQL remains the source of truth for ownership,
  lifecycle state, authorization and audit metadata.

The gateway accepts only references to assets and job payloads, not raw media
bytes or provider credentials. Job payloads must be authorized by the PAMASMMA
API before they are published.

## Required secrets before enabling ingress

- `INGRESS_TOKEN`: high-entropy token shared only with the PAMASMMA API.
- `MEDIA_EXECUTOR_URL`: public HTTPS URL for the isolated media companion.
- `MEDIA_EXECUTOR_TOKEN`: separate high-entropy token for executor calls.

The executor URL must not redirect and must not resolve to private/internal
network destinations. The worker rejects obvious localhost, RFC1918, link-local
and metadata host literals; the executor itself must additionally enforce
network egress restrictions and authenticate every request.

## Queue consumer activation

Do not attach consumers until the executor is deployed, authenticated and
tested. Configure a consumer with a bounded retry policy and the environment's
dead-letter queue. A missing executor causes delayed retries rather than
acknowledging and losing work.

## Environments

Use separate Worker deployments, secrets and queue names for staging and
production. Never point staging at production R2 or production credentials.
The staging queue is provisioned as `pamasmma-staging-media-jobs`; production
uses `pamasmma-production-media-jobs`. Both have separate DLQs.
