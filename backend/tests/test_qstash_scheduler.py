# ruff: noqa: I001
import base64
import hashlib
import time

import jwt

from app.scheduler.qstash_router import verify_qstash_signature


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
    signature = make_signature()
    assert verify_qstash_signature(
        signature, BODY, DESTINATION, CURRENT_KEY, NEXT_KEY
    )


def test_accepts_valid_next_signing_key() -> None:
    signature = make_signature(key=NEXT_KEY)
    assert verify_qstash_signature(
        signature, BODY, DESTINATION, CURRENT_KEY, NEXT_KEY
    )


def test_rejects_modified_body() -> None:
    signature = make_signature()
    assert not verify_qstash_signature(
        signature, b'{"source":"attacker"}', DESTINATION, CURRENT_KEY, NEXT_KEY
    )


def test_rejects_wrong_destination() -> None:
    signature = make_signature()
    assert not verify_qstash_signature(
        signature, BODY, "https://attacker.example/internal", CURRENT_KEY, NEXT_KEY
    )


def test_rejects_untrusted_signature() -> None:
    signature = make_signature(key="attacker-key")
    assert not verify_qstash_signature(
        signature, BODY, DESTINATION, CURRENT_KEY, NEXT_KEY
    )
