# Image Studio

The authenticated Image Studio API is mounted under `/api/v1/images`.

- `GET /capabilities`: reports whether a dedicated Gemini image model is configured.
- `POST /requests`: creates a pending approval; it does not call the provider.
- `POST /requests/{id}/approve`: authorizes and performs exactly one generation attempt.
- `POST /assets/upload`: stores validated PNG/JPEG/WebP uploads (8 MiB maximum).
- `GET /assets` and `GET /assets/{id}`: list and retrieve only the authenticated owner's assets.
- `POST /brand-kits`, `POST /brand-kits/{id}/approve`, `GET /brand-kits`: create and approve reusable palettes/guidelines.

Set `GEMINI_IMAGE_MODEL` only after confirming that the connected Gemini API project can call that image model. The text model setting is deliberately not reused. No automatic retries are performed because image-generation charges may apply.

For the free-tier pilot, image bytes are stored in PostgreSQL. This is intentionally size-limited and should be migrated to private object storage before scaling. Uploads are signature-checked, but production deployment still requires malware scanning, image decoder/pixel limits, retention/deletion controls and operational storage-capacity monitoring.

Image editing, Canva design creation/export, Buffer/Postiz campaign delivery, brand-logo attachments, approval audit history, and cost-budget enforcement remain follow-on acceptance items; the current API does not claim those capabilities are complete.
