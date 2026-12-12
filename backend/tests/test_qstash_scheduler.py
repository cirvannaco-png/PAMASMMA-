# ruff: noqa: I001
import base64
import hashlib
import time

import jwt
import pytest

from app.scheduler.qstash_router import (
    _claim_delivery,
    _complete_delivery,
    _delivery_key,
    _release_delivery,
    verify_qstash_signature,
)


CURRENT_KEY = "current-test-signing-key"
NEXT_KEY = "next-test-signing-key"
DESTINATION = "https://pamasmma-api-staging.onrender.com/internal/qstash/scheduler/J6"
BODY = b'{"source":"qstash"}'


def make_signature(body: bytes = BODY, url: str = DESTINATION, key: str = CURRENT_KEY) -> str:
    body_hash = base64.urlsafe_b64encode(
        hashlib.sha256(body).digest()
    ).decode("ascii").rstrip("=")
    now = int(time.time())
    claims = {
        "iss": "Upstash",
        "sub": url,
        "exp": now + 60,
        "nbf": now - 1,
        "iat": now,
        "jti": "jwt_test_delivery_001",
        "body": body_hash,
    }
    return jwt.encode(claims, key, algorithm="HS256")


def test_accepts_valid_current_signing_key() -> None:
    claims = verify_qstash_signature(
        make_signature(), BODY, DESTINATION, CURRENT_KEY, NEXT_KEY
    )
    assert claims is not None
    assert claims["jti"] == "jwt_test_delivery_001"


def test_accepts_valid_next_signing_key() -> None:
    assert verify_qstash_signature(
        make_signature(key=NEXT_KEY), BODY, DESTINATION, CURRENT_KEY, NEXT_KEY
    )


def test_rejects_modified_body() -> None:
    assert not verify_qstash_signature(
        make_signature(), b'{"source":"attacker"}', DESTINATION, CURRENT_KEY, NEXT_KEY
    )


def test_rejects_wrong_destination() -> None:
    assert not verify_qstash_signature(
        make_signature(), BODY, "https://attacker.example/internal", CURRENT_KEY, NEXT_KEY
    )


def test_rejects_untrusted_signature() -> None:
    assert not verify_qstash_signature(
        make_signature(key="attacker-key"), BODY, DESTINATION, CURRENT_KEY, NEXT_KEY
    )


def test_rejects_missing_or_invalid_jti() -> None:
    now = int(time.time())
    body_hash = base64.urlsafe_b64encode(hashlib.sha256(BODY).digest()).decode().rstrip("=")
    claims = {
        "iss": "Upstash", "sub": DESTINATION, "exp": now + 60,
        "nbf": now - 1, "body": body_hash, "jti": "",
    }
    signature = jwt.encode(claims, CURRENT_KEY, algorithm="HS256")
    assert not verify_qstash_signature(signature, BODY, DESTINATION, CURRENT_KEY, NEXT_KEY)


class FakePostgresRuntimeStore:
    def __init__(self) -> None:
        self.values: dict[str, dict] = {}

    async def set_value(self, key: str, value: dict, ttl: int, nx: bool) -> bool:
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    async def get(self, key: str):
        return self.values.get(key)

    async def compare_and_delete(self, key: str, expected: dict) -> bool:
        if self.values.get(key) != expected:
            return False
        del self.values[key]
        return True

    async def compare_and_set(self, key: str, expected: dict, replacement: dict, ttl: int) -> bool:
        if self.values.get(key) != expected:
            return False
        self.values[key] = replacement
        return True


@pytest.mark.asyncio
async def test_delivery_claim_suppresses_retries_and_records_completion(monkeypatch) -> None:
    import app.scheduler.qstash_router as qstash

    store = FakePostgresRuntimeStore()
    monkeypatch.setattr(qstash, "set_value", store.set_value)
    monkeypatch.setattr(qstash, "store_get", store.get)
    monkeypatch.setattr(qstash, "compare_and_delete", store.compare_and_delete)
    monkeypatch.setattr(qstash, "compare_and_set", store.compare_and_set)
    key = _delivery_key("message-123")
    assert await _claim_delivery(key, "token-a") == "claimed"
    assert await _claim_delivery(key, "token-b") == "running"
    assert await _complete_delivery(key, "token-a")
    assert await _claim_delivery(key, "token-c") == "completed"


@pytest.mark.asyncio
async def test_failed_delivery_claim_can_be_released_for_retry(monkeypatch) -> None:
    import app.scheduler.qstash_router as qstash

    store = FakePostgresRuntimeStore()
    monkeypatch.setattr(qstash, "set_value", store.set_value)
    monkeypatch.setattr(qstash, "store_get", store.get)
    monkeypatch.setattr(qstash, "compare_and_delete", store.compare_and_delete)
    key = _delivery_key("message-456")
    assert await _claim_delivery(key, "token-a") == "claimed"
    await _release_delivery(key, "token-a")
    assert await _claim_delivery(key, "token-b") == "claimed"
