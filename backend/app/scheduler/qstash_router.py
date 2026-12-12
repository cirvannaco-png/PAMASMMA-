"""Signed QStash entrypoint for the free-tier recurring maintenance runner.

This is deliberately not a resident APScheduler process. QStash delivers one
signed request per approved job; PostgreSQL advisory locks prevent overlap.
Destructive retention purge and automatic social publishing are not exposed.
"""
import base64
import hashlib
import hmac
import logging
from collections.abc import Awaitable, Callable

import jwt
from fastapi import APIRouter, HTTPException, Request
from jwt import PyJWTError
from sqlalchemy import text

from app.config import get_settings
from app.database import engine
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


def verify_qstash_signature(
    signature: str,
    body: bytes,
    destination_url: str,
    current_key: str,
    next_key: str,
) -> bool:
    """Verify QStash HS256 signature and the signed URL/body claims."""
    if not signature or not current_key or not next_key:
        return False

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
        return False

    expected_body_hash = base64.urlsafe_b64encode(
        hashlib.sha256(body).digest()
    ).decode("ascii").rstrip("=")
    supplied_body_hash = str(claims.get("body", "")).rstrip("=")
    return hmac.compare_digest(expected_body_hash, supplied_body_hash)


@router.post("/{job_id}")
async def run_scheduled_job(job_id: str, request: Request) -> dict:
    """Run one allowlisted job after authenticating the QStash delivery."""
    if not settings.qstash_scheduler_enabled:
        raise HTTPException(status_code=503, detail="Scheduled runner is disabled.")
    if job_id not in _ALLOWED_JOBS:
        raise HTTPException(status_code=404, detail="Unknown scheduled job.")
    if engine is None:
        raise HTTPException(status_code=503, detail="Persistent database is unavailable.")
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
    if not verify_qstash_signature(
        signature, body, destination_url, current_key, next_key
    ):
        raise HTTPException(status_code=401, detail="Invalid QStash signature.")

    lock_id, job = _ALLOWED_JOBS[job_id]
    async with engine.connect() as connection:
        acquired = await connection.scalar(
            text("SELECT pg_try_advisory_lock(:lock_id)"),
            {"lock_id": lock_id},
        )
        await connection.commit()
        if not acquired:
            return {"status": "already_running", "job_id": job_id}

        try:
            await job()
            log.info("QStash scheduled job completed", extra={"job_id": job_id})
            return {"status": "completed", "job_id": job_id}
        except Exception:
            log.exception("QStash scheduled job failed", extra={"job_id": job_id})
            raise HTTPException(status_code=500, detail="Scheduled job failed.") from None
        finally:
            await connection.execute(
                text("SELECT pg_advisory_unlock(:lock_id)"),
                {"lock_id": lock_id},
            )
            await connection.commit()
