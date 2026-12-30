# PAMASMMA Image Studio — implementation notes

## Scope

The authenticated Image Studio workspace is available at `/image-studio`. Its API is mounted below `/api/v1/image-studio`.

- `POST /assets`, `GET /assets`, `GET /assets/{id}/content`, `DELETE /assets/{id}`: private user-owned asset upload, retrieval and deletion.
- `POST /brand-kits`, `GET /brand-kits`, `PUT /brand-kits/{id}`: create, list and version brand kits.
- `GET /brand-kits/{id}/revisions`: retrieve immutable brand-kit snapshots.
- `POST /approvals`, `GET /approvals`, `POST /approvals/{id}/decision`: create and decide explicit approval requests.
- `POST /generate`: generate a new image using Gemini, requiring an approved one-use paid-generation approval.
- `POST /edit`: edit a user-owned source image and save a new child asset, requiring a separate approved one-use paid-generation approval.

The workspace includes an authenticated in-page canvas preview. Uploads, generated outputs, edited child assets and previously saved assets can be previewed without opening a separate tab or exposing public object URLs. The preview is loaded through the owner-scoped asset-content endpoint and uses a temporary browser object URL that is revoked when replaced or when the workspace unmounts.

## Storage

Private image bytes are stored in Cloudflare R2 when the R2 account, bucket, access-key ID and secret are configured. PostgreSQL stores ownership, object keys, hashes, dimensions metadata, prompts and lifecycle records; browser clients never receive bucket credentials or public object URLs. The R2 adapter scopes keys by environment and a one-way user hash. Local and CI environments without R2 credentials retain a PostgreSQL-byte fallback so tests and development remain self-contained.

Each asset is capped at 8 MiB and 40 megapixels, and each user account has a 100 MiB quota. Accepted formats are PNG, JPEG, GIF and WebP; uploads are signature-checked and decoded before storage. SVG and unknown formats are rejected. R2 upload happens only after the per-user quota check. Asset reads and deletes resolve ownership in PostgreSQL before touching R2.

Configure `R2_ACCOUNT_ID`, `R2_BUCKET_NAME`, `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY` in the deployment secret store. Keep the bucket private. The Alembic migration is revision `017`, chained after main revision `016`; production use requires applying it first.

## Security and approvals

All routes use PAMASMMA's existing bearer-session dependency. Asset, brand-kit, revision and approval queries are scoped by authenticated `user_id`. Logo references and image-edit source assets must belong to the same user. Asset responses are private and set `Cache-Control: private, no-store`.

Approval requests expire after 30 minutes by default unless a shorter explicit expiry is supplied. Gemini generation and editing consume a single approved, unexpired, positive-estimate approval before calling the provider. Reuse is blocked by changing the approval state to `consumed`. The cost estimate is not a hard provider billing cap. Buffer/Postiz upload, scheduling and publishing are not wired to this approval ledger and remain disabled from this UI.

## Gemini provider and cost

The adapter uses Google's Gemini Interactions API with `gemini-3.1-flash-lite-image` by default. It supports text-to-image and image editing. Configure `GEMINI_IMAGE_MODEL` to select another supported model. The adapter prefers the optional `GEMINI_IMAGE_API_KEY` and falls back to the existing `GEMINI_API_KEY`. A separate key is useful for usage attribution and isolation only when it belongs to a separately managed Google AI Studio project; creating another key in the same project does not create a new free tier or independent project quota.

Google's current pricing documentation lists no free tier for the image model and an approximate $0.0336 output cost for a 1K image, plus input-token charges. Model access and quota are project-specific. No live generation request, paid billing activation, or production deployment was performed during implementation.

## Deferred

- Buffer OAuth connection and image upload/draft/schedule/publish integration.
- Canva (deferred by product direction).
- Automatic thumbnails and richer asset organization.
- Video assets, automatic thumbnails and richer asset organization; public asset URLs remain intentionally disabled.
