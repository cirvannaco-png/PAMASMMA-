# PAMASMMA Engineering Governance

This document defines the minimum engineering controls for changes to PAMASMMA. It applies to backend, frontend, infrastructure, integrations, data, security, and deployment work.

## Completion states are independent

Every work item must report each state separately. A later state must never be inferred from an earlier one.

1. **Implemented** — the code/configuration change exists in the intended branch.
2. **Tested** — relevant unit, integration, regression, or manual tests passed; name the tests and environment.
3. **CI verified** — required GitHub Actions checks passed for the exact commit SHA.
4. **Merged into main** — the verified change is present on `main`; report the merge commit.
5. **Deployed to staging** — the exact commit or artifact is running in staging; report deployment identity.
6. **Verified in production** — production deployment and operational checks passed; report evidence and time.
7. **Confirmed working in PAMASMMA** — the user-facing application flow was exercised end-to-end in the actual application.

Use **blocked**, **not run**, or **not applicable** where appropriate. Never use “complete” as a substitute for this evidence.

## Nine engineering control domains

### 1. Authentication and identity security

- Enforce server-side authorization; client-side visibility is never an access-control boundary.
- Require strong founder authentication and prevent bootstrap, social-login, or recovery paths from bypassing enrolled factors.
- Use short-lived, single-use enrollment credentials and atomic refresh-token rotation.
- Bind WebAuthn challenges, sessions, refresh tokens, and TOTP replay protection to durable server-side state.
- Apply rate limits and generic external error responses; do not log credentials, tokens, MFA secrets, or sensitive request bodies.
- Test first enrollment, post-enrollment lockout, TOTP replay, passkey session establishment, revocation, and ordinary-user isolation.

### 2. MCP and OAuth integration reliability

- Require HTTPS, reject embedded credentials and private/internal destinations, and enforce DNS/IP protections at the outbound transport boundary.
- Validate OAuth issuer, redirect URI, state, PKCE, client registration, and callback ownership.
- Support CIMD and compatible registration fallbacks without weakening issuer binding.
- Encrypt provider credentials at rest; never expose tokens to the browser or logs.
- Persist connector ownership, enable/disable state, OAuth lifecycle, tool schemas, and audit records.
- Require explicit confirmation for tools not proven read-only; block provider actions that can incur unapproved spend.
- Test discovery, callback, token exchange/refresh, revocation, reconnect, multi-instance state, and malformed tool arguments.

### 3. PostgreSQL efficiency and persistence

- Treat PostgreSQL as the durable system of record; in-memory persistence is restricted to tests and explicitly ephemeral modes.
- Use bounded connection pools, timeouts, health checks, and transaction-scoped sessions.
- Make consume/claim/increment operations atomic where replay protection, sessions, rate limits, or job ownership depend on them.
- Add indexes for observed query patterns and enforce tenant/owner predicates in every persistence operation.
- Keep object bytes in object storage and metadata/ownership/audit state in PostgreSQL.
- Verify migrations against a real PostgreSQL service, durable integration paths, backup/restore, and connection-budget constraints.

### 4. Cloudflare Workers and media execution security

- Keep ingress authenticated, request bodies bounded while streaming, and payload schemas strict.
- Treat executor URLs and credentials as server-side configuration; reject unsafe hosts and redirects.
- Use separate staging and production Workers, queues, dead-letter queues, tokens, and object-storage namespaces.
- Acknowledge jobs only after successful delivery; retry failures and retain dead-letter visibility.
- Keep uploaded/generated assets private by default; authorize ownership before issuing short-lived signed downloads.
- Test oversized/chunked bodies, invalid tokens, private targets, retries, queue exhaustion, and cross-environment isolation.

### 5. AI inference latency and provider routing

- Route by task complexity and sensitivity; sensitive data must follow the explicit local/approved-provider policy.
- Keep provider SDKs behind a provider-neutral interface and use bounded timeouts.
- Compress and deduplicate provider-bound context without discarding task-critical instructions or provenance.
- Define explicit fallback order and distinguish provider initialization failures from generation failures.
- Record provider, task class, token estimates, latency, timeout, fallback, and outcome without logging prompts or secrets.
- Measure real inference p50/p95 latency, error rate, fallback rate, and cost by provider before claiming a latency improvement.

### 6. Frontend architecture and testing

- Keep authentication and authorization enforcement on the server.
- Separate API transport, state, UI components, and route composition.
- Preserve accessible loading, empty, error, offline, and recovery states.
- Run type checking, linting, production builds, and targeted component/flow tests.
- Smoke-test deployed routes after deployment; a successful build or asset upload alone does not prove the application works.
- Verify the actual founder login, chat, integrations, memory, and media workflows in the deployed application.

### 7. Infrastructure and deployment consistency

- Preserve the approved zero-cost architecture unless a separately approved budget change exists.
- Pin staging and production to explicit services, branches, variables, storage, and deployment workflows.
- Deploy to staging first; production release must require an explicit action and successful staging evidence.
- Keep secrets out of Git, client bundles, build logs, and public artifacts.
- Inventory quotas, overage paths, suspension behavior, backups, and recovery procedures for every external provider.
- Verify the deployed commit SHA against the intended `main` SHA.

### 8. Repository hygiene and modularisation

- Use small, focused branches based on current `main`; rebase or recreate stale branches before review.
- Never merge a branch hundreds of commits behind `main` without an explicit, reviewed reconciliation.
- Merge one canonical implementation; close duplicate PRs with a clear supersession note.
- Delete a branch only after its changes are merged or deliberately discarded and verified.
- Keep transport, domain logic, persistence, provider adapters, and infrastructure concerns separated.
- Add regression tests when restoring or reconciling older implementations.

### 9. Documentation and migration governance

- Keep README architecture, environment variables, service names, deployment paths, and operational instructions aligned with the implementation.
- Treat Alembic revision identifiers as immutable and globally unique; maintain one intentional migration head.
- Never rewrite an applied migration. Add a new forward migration for corrections.
- Include safe upgrade behavior, data backfill/validation, and a credible rollback or recovery plan.
- Run `alembic upgrade head` against PostgreSQL in CI and verify backup/restore on a representative schema.
- Document compatibility windows, destructive-operation approvals, and operator actions.

## Release acceptance checklist

For every release, record:

- [ ] Exact base and head commit SHAs.
- [ ] Changed domains and risk classification.
- [ ] Tests executed and their results.
- [ ] CI workflow/run links and final conclusions.
- [ ] Migration head and upgrade/restore evidence, if data schema changes.
- [ ] Staging deployment identity and smoke-test evidence.
- [ ] Production deployment identity and health evidence, if released.
- [ ] Actual PAMASMMA application flows exercised.
- [ ] Rollback/recovery path and any remaining blockers.
- [ ] Cost/usage policy preserved.

A release is not production-complete while any required gate is unknown, failed, or merely assumed.
