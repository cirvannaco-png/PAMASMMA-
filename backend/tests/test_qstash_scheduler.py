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


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def set(self, key: str, value: str, ex: int, nx: bool):
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True

    async def get(self, key: str):
        return self.values.get(key)

    async def eval(self, script: str, numkeys: int, key: str, *args):
        expected = args[0]
        if self.values.get(key) != expected:
            return 0
        if "DEL" in script:
            del self.values[key]
            return 1
        self.values[key] = "completed"
        return 1


@pytest.mark.asyncio
async def test_delivery_claim_suppresses_retries_and_records_completion() -> None:
    redis = FakeRedis()
    key = _delivery_key("message-123")
    assert await _claim_delivery(redis, key, "token-a") == "claimed"
    assert await _claim_delivery(redis, key, "token-b") == "running"
    assert await _complete_delivery(redis, key, "token-a")
    assert await _claim_delivery(redis, key, "token-c") == "completed"


@pytest.mark.asyncio
async def test_failed_delivery_claim_can_be_released_for_retry() -> None:
    redis = FakeRedis()
    key = _delivery_key("message-456")
    assert await _claim_delivery(redis, key, "token-a") == "claimed"
    await _release_delivery(redis, key, "token-a")
    assert await _claim_delivery(redis, key, "token-b") == "claimed"


def test_qstash_registry_covers_all_builtin_scheduler_jobs() -> None:
    from app.scheduler.qstash_router import _ALLOWED_JOBS

    assert set(_ALLOWED_JOBS) == {"J1", "J2", "J3", "J4", "J5", "J6", "J7", "J8", "J9", "J10", "J11"}
    assert _ALLOWED_JOBS["J1"][1].__name__ == "job_memory_purge"
    assert _ALLOWED_JOBS["J7"][1].__name__ == "job_social_due_posts"
    assert _ALLOWED_JOBS["J9"][1].__name__ == "job_whatsapp_inbox"
    assert _ALLOWED_JOBS["J10"][1].__name__ == "job_media_status_reconcile"
    assert _ALLOWED_JOBS["J11"][1].__name__ == "job_media_composition_reconcile"
    assert _ALLOWED_JOBS["J8"][1].__name__ == "job_qstash_maintenance"
