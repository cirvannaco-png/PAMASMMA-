"""Operator-controlled, one-time administrator enrollment credentials.

Create a credential from a trusted shell after migrations have completed:
    python -m app.auth.bootstrap create --ttl-seconds 900

The raw value is printed once by the command. Only its SHA-256 digest is
persisted, with a short database-enforced expiry. The HTTP endpoint consumes
the digest atomically, so concurrent requests cannot reuse the credential.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import secrets

from app.auth.service import get_auth_status
from app.config import get_settings
from app.postgres_state import put, take_if_value

NAMESPACE = "admin_enrollment"
DEFAULT_TTL_SECONDS = 900
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 1800


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def consume_enrollment_token(user_id: str, token: str) -> bool:
    """Consume a matching live enrollment credential exactly once."""
    if not token or len(token) > 256:
        return False
    return await take_if_value(NAMESPACE, user_id, _digest(token))


async def issue_enrollment_token(ttl_seconds: int = DEFAULT_TTL_SECONDS) -> str:
    """Persist a one-time digest and return the raw value to the operator."""
    if not MIN_TTL_SECONDS <= ttl_seconds <= MAX_TTL_SECONDS:
        raise ValueError(
            f"Enrollment TTL must be between {MIN_TTL_SECONDS} and "
            f"{MAX_TTL_SECONDS} seconds."
        )

    settings = get_settings()
    if not settings.is_persistent:
        raise RuntimeError("One-time enrollment requires durable PostgreSQL persistence.")
    auth_status = await get_auth_status(settings.founder_user_id)
    if not auth_status["setup_required"]:
        raise RuntimeError("Founder authentication is already configured; enrollment is closed.")

    token = secrets.token_urlsafe(32)
    await put(NAMESPACE, settings.founder_user_id, _digest(token), ttl=ttl_seconds)
    return token


def main() -> None:
    parser = argparse.ArgumentParser(description="PAMASMMA one-time administrator enrollment")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create", help="issue a short-lived enrollment credential")
    create.add_argument("--ttl-seconds", type=int, default=DEFAULT_TTL_SECONDS)
    args = parser.parse_args()

    if args.command == "create":
        token = asyncio.run(issue_enrollment_token(args.ttl_seconds))
        print("One-time PAMASMMA enrollment credential (shown once; do not log or share):")
        print(token)


if __name__ == "__main__":
    main()
