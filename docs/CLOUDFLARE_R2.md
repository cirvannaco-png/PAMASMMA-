# Cloudflare R2 object storage

PAMASMMA uses Cloudflare R2 for binary object storage and PostgreSQL for structured
metadata, ownership, authorization, approvals, and audit records. R2 buckets remain
private; the application issues short-lived signed downloads only after checking the
requesting user's PostgreSQL ownership record.

## Deployment configuration

Create a private R2 bucket for production and a separate private bucket for staging.
Create scoped S3 API credentials for each bucket/environment. Do not use account-wide
API tokens when bucket-scoped credentials are available.

Set these server-side environment variables on the corresponding Render API service:

- `R2_ACCOUNT_ID`
- `R2_BUCKET_NAME`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`
- Optional: `R2_ENDPOINT_URL` (defaults to the account's R2 S3 endpoint)

Use different bucket names and credentials for staging and production. Never place
R2 credentials in frontend variables, browser storage, source control, logs, or MCP
tool arguments. Do not enable public bucket access or expose the S3 API endpoint as a
public asset origin.

## Object layout

The adapter generates keys under:

```
pamasmma/{app_env}/users/{sha256-user-id-prefix}/{object-uuid}/{safe-filename}
```

This keeps environments and users separated and avoids placing raw user identifiers
in object names. The database must store the object key alongside the existing asset
record. All reads/deletes must first verify that the asset row belongs to the current
authenticated user. A signed download URL is limited to 15 minutes maximum; use the
shortest practical expiry (default five minutes).

## Operational rules

- R2 is not a replacement for Neon/PostgreSQL. Keep metadata, permissions, versions,
  approval state, and audit history in PostgreSQL.
- Uploads must retain existing MIME/signature, size, image-decoding, quota, and
  per-user authorization checks before writing object bytes.
- Write object first, then commit metadata; if the database commit fails, delete the
  just-written object as compensation. For deletion, remove/mark the database record
  transactionally and enqueue or perform object deletion with retryable cleanup.
- Do not expose permanent public URLs. Use authenticated API proxying or short-lived
  signed URLs after ownership checks.
- Keep staging and production buckets separate even though the key prefix also
  includes the environment.
- No bucket, key, or live deployment is provisioned by this code change. Configure
  the secrets in Render after creating the two private buckets.
