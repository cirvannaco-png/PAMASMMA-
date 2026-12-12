"""Signed QStash entrypoint for the free-tier recurring maintenance runner.

This is deliberately not a resident APScheduler process. QStash delivers one
signed request per approved job; PostgreSQL advisory locks prevent overlap and
Redis delivery claims suppress repeated QStash message deliveries.
Destructive retention purge and automatic social publishing are not exposed.
"""
import base64
import hashlib
import hmac
import logging
from collections.abc import Awaitable, Callable
from secrets import token_urlsafe

import jwt
from fastapi import APIRouter, HTTPException, Request
from jwt import PyJWTError
from sqlalchemy import text

from app.config import get_settings
from app.database import engine
from app.redis_client import redis_client
from app.scheduler.jobs import (
    job_behavioral_consistency_audit,
    job_health_report,
    job_market_signal_digest,
    job_narrative_coherence_check,
    job_session_cleanup,
    job_social_engagement_sync,
)

log = logging.getLogger(__name__)
settings = get_settings()
router = APIRouter(prefix="/internal/qstash/scheduler", tags=["Internal Scheduler"])

Job = Callable[[], Awaitable[None]]
# Stable advisory-lock IDs; one lock per job prevents overlapping deliveries.
_ALLOWED_JOBS: dict[str, tuple[int, Job]] = {
    "J2": (714202, job_session_cleanup),
    "J3": (714203, job_behavioral_consistency_audit),
    "J4": (714204, job_market_signal_digest),
    "J5": (714205, job_narrative_coherence_check),
    "J6": (714206, job_health_report),
    "J8": (714208, job_social_engagement_sync),
}
_DELIVERY_LEASE_SECONDS = 900
_DELIVERY_RETENTION_SECONDS = 604800
_RELEASE_CLAIM_SCRIPT = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""
_COMPLETE_CLAIM_SCRIPT = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    redis.call('SET', KEYS[1], 'completed', 'EX', ARGV[2])
    return 1
end
return 0
"""


def verify_qstash_signature(
    signature: str,
    body: bytes,
    destination_url: str,
    current_key: str,
    next_key: str,
) -> dict[str, object] | None:
    """Return verified QStash claims, or None when the delivery is untrusted."""
    if not signature or not current_key or not next_key:
        return None

    claims: dict[str, object] | None = None
    for key in (current_key, next_key):
        try:
            claims = jwt.decode(
                signature,
                key,
                algorithms=["HS256"],
                issuer="Upstash",
                options={"require": ["iss", "sub", "exp", "nbf", "body", "jti"]},
            )
            break
        except PyJWTError:
            continue

    if claims is None or claims.get("sub") != destination_url:
        return None

    expected_body_hash = base64.urlsafe_b64encode(
        hashlib.sha256(body).digest()
    ).decode("ascii").rstrip("=")
    supplied_body_hash = str(claims.get("body", "")).rstrip("=")
    if not hmac.compare_digest(expected_body_hash, supplied_body_hash):
        return None
    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti or len(jti) > 256:
        return None
    return claims


def _delivery_key(jti: str) -> str:
    """Hash the signed message ID before using it in a Redis key."""
    digest = hashlib.sha256(jti.encode("utf-8")).hexdigest()
    return f"pamasmma:qstash:delivery:{digest}"


async def _claim_delivery(redis, key: str, token: str) -> str:
    """Return claimed, completed, or running for a signed message delivery."""
    acquired = await redis.set(
        key, f"running:{token}", ex=_DELIVERY_LEASE_SECONDS, nx=True
    )
    if acquired:
        return "claimed"
    existing = await redis.get(key)
    if existing == "completed":
        return "completed"
    return "running"


async def _release_delivery(redis, key: str, token: str) -> None:
    await redis.eval(_RELEASE_CLAIM_SCRIPT, 1, key, f"running:{token}")


async def _complete_delivery(redis, key: str, token: str) -> bool:
    result = await redis.eval(
        _COMPLETE_CLAIM_SCRIPT,
        1,
        key,
        f"running:{token}",
        _DELIVERY_RETENTION_SECONDS,
    )
    return bool(result)


@router.post("/{job_id}")
async def run_scheduled_job(job_id: str, request: Request) -> dict:
    """Run one allowlisted job after authenticating and deduplicating delivery."""
    if not settings.qstash_scheduler_enabled:
        raise HTTPException(status_code=503, detail="Scheduled runner is disabled.")
    if job_id not in _ALLOWED_JOBS:
        raise HTTPException(status_code=404, detail="Unknown scheduled job.")
    if engine is None:
        raise HTTPException(status_code=503, detail="Persistent database is unavailable.")
    if redis_client is None:
        raise HTTPException(status_code=503, detail="Persistent Redis is unavailable.")
    if not settings.qstash_scheduler_base_url:
        raise HTTPException(status_code=503, detail="Scheduler destination URL is not configured.")

    current_key = (
        settings.qstash_current_signing_key.get_secret_value()
        if settings.qstash_current_signing_key else ""
    )
    next_key = (
        settings.qstash_next_signing_key.get_secret_value()
        if settings.qstash_next_signing_key else ""
    )
    body = await request.body()
    destination_url = (
        f"{settings.qstash_scheduler_base_url.rstrip('/')}"
        f"/internal/qstash/scheduler/{job_id}"
    )
    signature = request.headers.get("Upstash-Signature", "")
    claims = verify_qstash_signature(
        signature, body, destination_url, current_key, next_key
    )
    if claims is None:
        raise HTTPException(status_code=401, detail="Invalid QStash signature.")

    jti = str(claims["jti"])
    delivery_key = _delivery_key(jti)
    claim_token = token_urlsafe(24)
    try:
        claim_status = await _claim_delivery(redis_client, delivery_key, claim_token)
    except Exception:
        log.exception("QStash delivery deduplication unavailable")
        raise HTTPException(status_code=503, detail="Delivery protection unavailable.") from None

    if claim_status == "completed":
        return {"status": "already_completed", "job_id": job_id}
    if claim_status != "claimed":
        raise HTTPException(status_code=409, detail="Delivery is already being processed.")

    lock_id, job = _ALLOWED_JOBS[job_id]
    try:
        async with engine.connect() as connection:
            acquired = await connection.scalar(
                text("SELECT pg_try_advisory_lock(:lock_id)"),
                {"lock_id": lock_id},
            )
            await connection.commit()
            if not acquired:
                await _release_delivery(redis_client, delivery_key, claim_token)
                raise HTTPException(status_code=409, detail="Scheduled job is already running.")

            try:
                await job()
                if not await _complete_delivery(redis_client, delivery_key, claim_token):
                    log.error("QStash job ran but delivery completion could not be recorded")
                    raise HTTPException(
                        status_code=503, detail="Delivery completion could not be recorded."
                    )
                log.info("QStash scheduled job completed", extra={"job_id": job_id})
                return {"status": "completed", "job_id": job_id}
            except HTTPException:
                raise
            except Exception:
                log.exception("QStash scheduled job failed", extra={"job_id": job_id})
                await _release_delivery(redis_client, delivery_key, claim_token)
                raise HTTPException(status_code=500, detail="Scheduled job failed.") from None
            finally:
                await connection.execute(
                    text("SELECT pg_advisory_unlock(:lock_id)"),
                    {"lock_id": lock_id},
                )
                await connection.commit()
    except HTTPException:
        raise
    except Exception:
        log.exception("QStash scheduler execution failed", extra={"job_id": job_id})
        await _release_delivery(redis_client, delivery_key, claim_token)
        raise HTTPException(status_code=500, detail="Scheduled job failed.") from None
