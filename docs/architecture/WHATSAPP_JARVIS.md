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

This first increment adds the webhook verification boundary, signature validation, message normalization, and a durable inbox table. It does not yet send AI replies or resolve WhatsApp numbers to PAMASMMA users. Those behaviors must be implemented in the next increment, after explicit identity enrollment and tenant authorization are designed and tested.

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

- Alembic revision: `018`, following repository head `017`.
- Apply migration in staging before enabling the webhook subscription.
- Do not deploy this branch to production until identity enrollment, inbox processing, outbound response handling, replay/idempotency tests, and staging verification are complete.
