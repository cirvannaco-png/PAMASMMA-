from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.storage.r2 import R2ObjectStorage, R2StorageUnavailable


class FakeBody(BytesIO):
    pass


class FakeR2Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.last_put: dict | None = None

    def put_object(self, **kwargs) -> None:
        self.last_put = kwargs
        self.objects[kwargs["Key"]] = kwargs["Body"]

    def get_object(self, **kwargs) -> dict:
        return {"Body": FakeBody(self.objects[kwargs["Key"]])}

    def delete_object(self, **kwargs) -> None:
        self.objects.pop(kwargs["Key"], None)

    def generate_presigned_url(self, operation: str, *, Params: dict, ExpiresIn: int) -> str:
        return f"https://private.example/{Params['Key']}?expires={ExpiresIn}"


def make_settings(**overrides):
    values = {
        "app_env": "staging",
        "r2_account_id": None,
        "r2_bucket_name": None,
        "r2_access_key_id": None,
        "r2_secret_access_key": None,
        "r2_endpoint_url": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.asyncio
async def test_upload_download_delete_round_trip() -> None:
    client = FakeR2Client()
    storage = R2ObjectStorage(settings=make_settings(r2_bucket_name="pamasmma"), client=client)
    object_id = uuid4()
    stored = await storage.upload(
        user_id="founder-123",
        object_id=object_id,
        filename="../../private logo.png",
        data=b"image-bytes",
        content_type="image/png",
    )
    assert stored.size_bytes == 11
    assert stored.key.startswith("pamasmma/staging/users/")
    assert ".." not in stored.key
    assert await storage.download(key=stored.key) == b"image-bytes"
    await storage.delete(key=stored.key)
    assert stored.key not in client.objects


@pytest.mark.asyncio
async def test_dot_only_filenames_are_normalized_to_usable_keys() -> None:
    storage = R2ObjectStorage(settings=make_settings())
    object_id = uuid4()
    for filename in (".", ".."):
        key = storage.object_key("founder-123", object_id, filename)
        assert key.endswith("/asset")
        storage._validate_key(key)


@pytest.mark.asyncio
async def test_empty_filename_is_normalized_to_usable_key() -> None:
    storage = R2ObjectStorage(settings=make_settings())
    key = storage.object_key("founder-123", uuid4(), "")
    assert key.endswith("/asset")
    storage._validate_key(key)


@pytest.mark.asyncio
async def test_environment_and_user_are_isolated() -> None:
    object_id = uuid4()
    staging = R2ObjectStorage(settings=make_settings(app_env="staging"))
    production = R2ObjectStorage(settings=make_settings(app_env="production"))
    assert staging.object_key("same-user", object_id, "a.png") != production.object_key("same-user", object_id, "a.png")
    assert staging.object_key("user-a", object_id, "a.png") != staging.object_key("user-b", object_id, "a.png")


@pytest.mark.asyncio
async def test_unconfigured_storage_fails_closed() -> None:
    storage = R2ObjectStorage(settings=make_settings())
    with pytest.raises(R2StorageUnavailable):
        await storage.download(key="pamasmma/staging/users/a/asset/file.png")


@pytest.mark.asyncio
async def test_presigned_download_is_short_lived_and_key_is_validated() -> None:
    client = FakeR2Client()
    storage = R2ObjectStorage(settings=make_settings(r2_bucket_name="pamasmma"), client=client)
    key = "pamasmma/staging/users/tenant/asset/image.png"
    assert "expires=300" in await storage.presign_download(key=key)
    with pytest.raises(ValueError):
        await storage.presign_download(key=key, expires_seconds=3600)
    with pytest.raises(ValueError):
        await storage.download(key="pamasmma/../secrets.txt")
