# WhatsApp staging acceptance checklist

Do not activate the production Meta webhook until every staging check below passes.

## Backend secrets

Configure these only in the Render staging API secret store:

- `SOCIAL_WHATSAPP_ACCESS_TOKEN`
- `SOCIAL_WHATSAPP_PHONE_NUMBER_ID`
- `SOCIAL_WHATSAPP_APP_SECRET`
- `SOCIAL_WHATSAPP_WEBHOOK_VERIFY_TOKEN`

Optional internal identity mapping is server-side only:

- `SOCIAL_WHATSAPP_AUTHORIZED_USERS`
- `SOCIAL_WHATSAPP_FOUNDER_WA_ID`

Do not put any of these values in frontend environment variables, Git, logs, issue comments, or chat.

## Meta webhook

- Callback URL: `https://pamasmma-api-staging-free.onrender.com/api/v1/social/whatsapp/webhook`
- Subscribe to the `messages` field.
- Complete the GET verification challenge.
- Send an inbound test message from a non-allowlisted phone number.
- Confirm the raw-body HMAC signature is accepted and the inbox event is persisted once.
- Replay the same Meta message ID and confirm no duplicate inbox record or duplicate reply is created.

## Customer isolation

- Confirm an unknown sender is classified as a guest customer.
- Confirm the guest receives a customer-only persona and an isolated memory scope.
- Confirm no founder memory, MCP tools, account actions, project access, or other customer's conversation is exposed.
- Confirm an explicitly allowlisted internal sender is resolved only to the configured identity.
- Confirm free-form replies are blocked outside Meta's 24-hour customer-service window unless an approved template is used.

## Scheduler and delivery

- Confirm J9 is registered and QStash is the scheduler owner.
- Create the staging J9 schedule only after webhook verification succeeds; use a five-minute cadence.
- Confirm retry and lease recovery do not send duplicate outbound messages.
- Keep production J9 paused until production Meta credentials and webhook verification are complete.

## Production promotion

Promote only after staging webhook challenge, inbound persistence, customer isolation, outbound delivery, retry handling, and audit evidence all pass. Keep provider tokens and app secrets in Render's secret store.
