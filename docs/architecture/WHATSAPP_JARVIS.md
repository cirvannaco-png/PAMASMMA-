# WhatsApp JARVIS integration — architecture and rollout

## Ownership

This capability belongs to the PAMASMMA repository, under the existing Social Growth / messaging subsystem. The WhatsApp webhook is an infrastructure adapter; identity resolution, conversation orchestration, and AI execution belong to application services and the existing JARVIS subsystem.

## Architecture decisions

- Reuse the existing Meta WhatsApp Cloud API adapter for outbound messaging.
- Reuse the existing JARVIS conversation engine and PostgreSQL conversation persistence.
- Do not create a second Gemini client, conversation store, user-authentication system, or MCP registry.
- Keep unauthenticated Meta webhook ingress separate from authenticated PAMASMMA management APIs.
- Verify Meta's HMAC SHA-256 signature against the exact raw request bytes before parsing.
- Make inbound delivery idempotent using the provider message ID.
- Persist inbound messages to PostgreSQL before acknowledging Meta.
- Keep personal, authorised-user, and customer/business conversations isolated by explicit identity and tenant mappings.
- Never infer a PAMASMMA user from a WhatsApp display name or an unverified phone number.

## Current branch scope

The current implementation adds the verified webhook boundary, idempotent PostgreSQL inbox, explicit sender classification, isolated customer persona, durable reply generation, and guarded outbound delivery. Unknown senders are guests by default; founder and internal identities require explicit allowlisting. Customer conversations receive no MCP or action tools.

## Data lifecycle

`Meta webhook → signature verification → bounded JSON parsing → message normalization → idempotent PostgreSQL inbox → identity/tenant resolver → JARVIS application service → governed MCP actions (when authorized) → WhatsApp Cloud API reply`

The inbox uses a unique provider message ID to prevent duplicate webhook deliveries from creating duplicate work. A later processor must use row leases, bounded retries, and terminal failure handling; do not run an unbounded in-process task from the webhook request.

## Configuration

Configure only in the backend secret store:

- `SOCIAL_WHATSAPP_APP_SECRET`
- `SOCIAL_WHATSAPP_WEBHOOK_VERIFY_TOKEN`
- Existing `SOCIAL_WHATSAPP_ACCESS_TOKEN` for outbound Cloud API calls.

No secret belongs in frontend environment variables, source control, webhook responses, or logs.

## Migration and deployment

- Alembic revisions: `032` and `033`, following repository head `031` (MCP health telemetry).
- Apply migration in staging before enabling the webhook subscription.
- Deploy the code only after the migration and CI gates pass. Keep the webhook inactive until Meta app secret, verify token, phone-number ID, and access token are configured in the backend secret store. Verify the webhook challenge and signed inbound delivery in staging before enabling the production subscription.


## Customer access model and processing

WhatsApp customers are **conversation-only guests**. Their identity is an opaque hash of the configured business phone-number ID and their WhatsApp sender ID. It is not a PAMASMMA login, founder identity, employee account, or role grant. There is no customer enrollment flow and no customer-facing admin command surface. Founder access is enabled only by explicitly setting `SOCIAL_WHATSAPP_FOUNDER_WA_ID`; additional internal users must be explicitly mapped from WhatsApp sender IDs to existing PAMASMMA user IDs in `SOCIAL_WHATSAPP_AUTHORIZED_USERS`. Unknown senders always fall back to the guest customer persona. Internal allowlisting provides the existing JARVIS conversation identity only; it does not grant MCP or external action execution.

Customer messages use the existing CognitiveEngine with a dedicated `WHATSAPP_CUSTOMER` persona and a per-customer memory namespace. The persona has no action tools, MCP access, founder memories, or business-system permissions. It must not invent prices, stock, policies, order status, refunds, or delivery commitments. Only approved customer-facing knowledge may be added to this persona in a later, separately governed increment.

After the webhook commits the inbox, a FastAPI background task attempts immediate processing so customer replies do not wait for a polling interval. The durable J9 job is the recovery sweep for missed or interrupted background work. It uses PostgreSQL row locks and leases, retries generation failures with backoff, persists the reply before sending, and does not automatically replay an outbound send with an ambiguous result. Free-form replies are restricted to Meta's 24-hour customer-service window; outside it, an approved message template is required. Configure `SOCIAL_WHATSAPP_ACCESS_TOKEN`, `SOCIAL_WHATSAPP_PHONE_NUMBER_ID`, `SOCIAL_WHATSAPP_APP_SECRET`, and `SOCIAL_WHATSAPP_WEBHOOK_VERIFY_TOKEN`. J9 should be scheduled through the existing signed QStash scheduler every five minutes as a low-cost recovery sweep; the webhook background task handles normal low-latency delivery. Do not create or resume the J9 schedule until Meta credentials are configured and staging webhook delivery is accepted. This avoids an always-on Render worker and keeps scheduled message volume within the existing free-tier footprint.
