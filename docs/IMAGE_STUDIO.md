# PAMASMMA Image Studio — implementation notes

## Scope in this milestone

The authenticated Image Studio workspace is available at `/image-studio`. Its API is mounted below `/api/v1/image-studio`.

- `POST /assets`: save a user-owned image and optional prompt/lineage metadata.
- `GET /assets`: list only the authenticated user's assets.
- `GET /assets/{id}/content`: stream private image bytes with `Cache-Control: private, no-store`.
- `DELETE /assets/{id}`: delete only an asset owned by the caller.
- `POST /brand-kits`, `GET /brand-kits`, `PUT /brand-kits/{id}`: create/list/version a user's brand kits.
- `GET /brand-kits/{id}/revisions`: retrieve immutable snapshots of that user's brand-kit revisions.
- `POST /approvals`, `GET /approvals`, `POST /approvals/{id}/decision`: record and decide explicit approval requests.
- `POST /generate`: create a new image using the configured Gemini image model and an approved one-use generation approval.
- `POST /edit`: edit a user-owned source image and save the result as a new child asset; requires a separate approved one-use generation approval.

## Storage decision

This first release stores bounded binary image assets in the existing PostgreSQL database. Each asset is capped at 8 MiB and accepted formats are PNG, JPEG, GIF and WebP. This avoids Render's ephemeral filesystem and does not provision a new paid storage service. It is a constrained MVP: high-volume image/video storage should move behind an object-storage adapter before limits are raised.

The migration is `016`, chained after `015`. Production use requires the migration to be applied before the API endpoints are available.

## Security and governance

All routes require the existing PAMASMMA bearer-session dependency. Every asset, brand kit, revision and approval query is scoped by the authenticated `user_id`. Logo references are checked against the same user's asset records. Image responses are private and not cacheable by shared caches. SVG and unknown formats are rejected.

Approval records capture the requested action, purpose, estimated cost, currency, expiry and decision. The approval ledger is a record layer in this milestone; it is not yet wired as an enforcement gate into Gemini generation or Buffer/Postiz publishing. Those side-effecting workflows must consult approved, unexpired records before they are enabled.

## Not yet enabled

- Gemini image generation or image editing.
- Automatic asset thumbnails or image transformations.
- Buffer media upload, draft creation, scheduling or publishing from this UI.
- Canva workflows (deferred).
- External object storage, video assets and public asset URLs.

The API key alone does not prove model access or quota. Model entitlement must be verified against the actual Google AI Studio project. No live generation request or billing activation was performed as part of this milestone.
