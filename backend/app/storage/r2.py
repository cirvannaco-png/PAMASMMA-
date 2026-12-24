"""Private Cloudflare R2 object storage adapter.

R2 stores object bytes; PostgreSQL remains the source of truth for ownership,
metadata, lifecycle state, and authorization. Objects are private by default.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

import boto3
from botocore.config import Config
from pydantic import SecretStr

from app.config import Settings, get_settings


class R2StorageUnavailable(RuntimeError):
    """Raised when R2 is not configured for this deployment."""


@dataclass(frozen=True)
class StoredObject:
    key: str
    size_bytes: int
    content_type: str


class R2ObjectStorage:
    """Async facade over the Cloudflare R2 S3-compatible API."""

    def __init__(self, settings: Settings | None = None, client: Any | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = client

    @property
    def enabled(self) -> bool:
        return bool(
            self.settings.r2_account_id
            and self.settings.r2_bucket_name
            and self.settings.r2_access_key_id
            and self.settings.r2_secret_access_key
        )

    def _require_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.enabled:
            raise R2StorageUnavailable(
                "Cloudflare R2 is not configured. Set the R2 account, bucket, "
                "access-key ID, and secret access key."
            )
        secret = self.settings.r2_secret_access_key
        access = self.settings.r2_access_key_id
        assert isinstance(secret, SecretStr) and isinstance(access, SecretStr)
        endpoint = (
            self.settings.r2_endpoint_url
            or f"https://{self.settings.r2_account_id}.r2.cloudflarestorage.com"
        )
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name="auto",
            aws_access_key_id=access.get_secret_value(),
            aws_secret_access_key=secret.get_secret_value(),
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        return self._client

    def object_key(self, user_id: str, object_id: UUID, filename: str) -> str:
        """Return a non-guessable, environment-isolated key without user PII."""
        environment = re.sub(r"[^a-z0-9-]", "-", self.settings.app_env.lower()).strip("-")
        environment = environment or "unknown"
        tenant = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:32]
        safe_name = re.sub(
            r"[^A-Za-z0-9._-]",
            "_",
            filename.replace("\\", "/").split("/")[-1],
        )[:120]
        # Dot-only path components are rejected by _validate_key; normalize them
        # here so every key emitted by this method is usable by all operations.
        if not safe_name or safe_name in {".", ".."}:
            safe_name = "asset"
        return f"pamasmma/{environment}/users/{tenant}/{object_id.hex}/{safe_name}"

    async def upload(
        self,
        *,
        user_id: str,
        object_id: UUID,
        filename: str,
        data: bytes,
        content_type: str,
    ) -> StoredObject:
        if not data:
            raise ValueError("Cannot store an empty object.")
        if not content_type or len(content_type) > 127:
            raise ValueError("A valid content type is required.")
        key = self.object_key(user_id, object_id, filename)
        client = self._require_client()
        await asyncio.to_thread(
            client.put_object,
            Bucket=self.settings.r2_bucket_name,
            Key=key,
            Body=data,
            ContentLength=len(data),
            ContentType=content_type,
            Metadata={"owner-hash": hashlib.sha256(user_id.encode("utf-8")).hexdigest()},
        )
        return StoredObject(key=key, size_bytes=len(data), content_type=content_type)

    async def download(self, *, key: str) -> bytes:
        self._validate_key(key)
        client = self._require_client()
        response = await asyncio.to_thread(
            client.get_object, Bucket=self.settings.r2_bucket_name, Key=key
        )
        body = response["Body"]
        try:
            return cast(bytes, await asyncio.to_thread(body.read))
        finally:
            await asyncio.to_thread(body.close)

    async def delete(self, *, key: str) -> None:
        self._validate_key(key)
        client = self._require_client()
        await asyncio.to_thread(
            client.delete_object, Bucket=self.settings.r2_bucket_name, Key=key
        )

    async def presign_download(self, *, key: str, expires_seconds: int = 300) -> str:
        self._validate_key(key)
        if not 1 <= expires_seconds <= 900:
            raise ValueError("Download URL expiry must be between 1 and 900 seconds.")
        client = self._require_client()
        return cast(str, await asyncio.to_thread(
            client.generate_presigned_url,
            "get_object",
            Params={"Bucket": self.settings.r2_bucket_name, "Key": key},
            ExpiresIn=expires_seconds,
        ))

    @staticmethod
    def _validate_key(key: str) -> None:
        if (
            not key.startswith("pamasmma/")
            or key.startswith("/")
            or "\\" in key
            or any(part in {"", ".", ".."} for part in key.split("/"))
        ):
            raise ValueError("Invalid PAMASMMA object key.")
