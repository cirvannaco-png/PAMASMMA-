---
name: pamasmma-infrastructure-operations
description: Use when auditing, deploying, validating, or troubleshooting PAMASMMA infrastructure across Cloudflare Workers/R2 and Render Free, while preserving staging isolation and production safety.
---

# PAMASMMA Infrastructure Manager

Operate PAMASMMA infrastructure through the user's already-connected Cloudflare and Render integrations. This skill is an orchestration and governance layer; it does not provide a separate PAMASMMA backend MCP endpoint.

## Non-negotiable operating rules

- Keep PAMASMMA at **$0**. Never upgrade plans, create paid resources, enable paid add-ons, or accept billing exposure.
- Never switch production traffic, deploy production, change production secrets, mutate production DNS, or replace production services without explicit approval for that exact action.
- Prefer read-only inspection first. Before any mutation, state the exact resource, environment, expected effect, and rollback.
- Use the Render workspace named `PAMASMMA_FREE` when the user specifies it. Never silently fall back to a different Render workspace.
- In that workspace, the existing API service is `pamasmma-api-free`; do not create a duplicate or replace it.
- Treat staging and production as separate environments, with separate API URLs, credentials, database branches, and R2 buckets.
- Keep R2 buckets private. Never expose R2 S3 credentials or founder secrets to browser code, chat, logs, plugin files, or public environment variables.
- Treat deployment success as evidence only that deployment completed. It does not prove HTTP health, authentication, database connectivity, Gemini generation, MCP OAuth, or R2 operations.
- Do not claim a test passed unless a real request or authoritative tool result proves it.

## Required workflow

1. Identify the exact Cloudflare account and Render workspace. Confirm the Render workspace is `PAMASMMA_FREE` if requested.
2. Inventory existing Workers, R2 buckets, Render services, deployment history, environment-variable names, and service status. Do not reveal secret values.
3. Map each resource to staging or production using explicit names, tags, and configuration. If a resource's environment is ambiguous, stop before mutation.
4. Check that the existing free-tier services remain on the Free plan. Do not change plan settings.
5. For staging, verify the frontend Worker is configured for the staging API and staging R2 bucket. Keep the production Worker and production bucket untouched.
6. Validate in layers: build; deploy; public HTTP response; backend liveness/readiness; founder authentication; Gemini generation; MCP OAuth callback/token exchange/tool discovery; authenticated R2 upload/read/delete.
7. For R2, require bucket-scoped credentials on the backend only. Verify staging credential names exist without retrieving their values. If credentials are absent, report the exact missing variables and request the required credential provisioning/secret entry rather than using another environment's credentials.
8. Record the evidence, failures, and rollback path. Report blockers plainly.

## Safety gates

- Read-only calls may be used for discovery and diagnosis.
- A staging deployment is permitted only when its target and API origin are unambiguous and the deployment cannot change production traffic.
- Any change to production, billing, service plans, DNS routing, or credentials requires explicit user approval.
- Do not merge a pull request to `main` if doing so triggers auto-deploys on the user's production Render services, unless production deployment was explicitly approved.
- Do not disable security controls, CORS, authentication, OAuth validation, audit logging, or confirmation gates to make a test pass.

## PAMASMMA resource expectations

- Frontend: Next.js on Cloudflare Workers using OpenNext.
- Backend: FastAPI on the existing Render Free service.
- Relational state: Neon PostgreSQL.
- Object storage: private Cloudflare R2; staging bucket `pamasmma-staging`, production bucket `pamasmma-production`.
- Primary model provider: Gemini.
- MCP: provider-neutral remote MCP connectors, HTTPS only, strict endpoint validation, encrypted credentials, explicit approval for non-read-only tools.

## Final report format

Report:
- resources inspected and their verified environment;
- exact build/deployment result;
- live HTTP and application checks actually completed;
- CI result;
- missing secrets or permissions by variable name only;
- production resources left untouched;
- unresolved risks and the next safe action.

Never label PAMASMMA production-ready while a required acceptance test remains unverified.
