"""Signed QStash entrypoint using PostgreSQL for durable delivery claims."""
import asyncio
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

from app import postgres_state as state
from app.background.service import claim_next_job, complete_job, execute_job, fail_job
from app.config import get_settings
from app.database import AsyncSessionLocal, engine
from app.scheduler.jobs import (
    job_behavioral_consistency_audit,
    job_health_report,
    job_market_signal_digest,
    job_memory_purge,
    job_narrative_coherence_check,
    job_session_cleanup,
    job_social_due_posts,
    job_social_engagement_sync,
    job_whatsapp_inbox,
    job_media_composition_reconcile,
    job_media_status_reconcile,
)

log = logging.getLogger(__name__)
settings = get_settings()
redis_client = None  # Compatibility sentinel; delivery claims now use PostgreSQL.
async def job_qstash_maintenance() -> None:
    """Use the existing J8 heartbeat for bounded background recovery work."""
    jobs = (
        job_social_engagement_sync,
        job_whatsapp_inbox,
        job_media_status_reconcile,
        job_media_composition_reconcile,
    )
    results = await asyncio.gather(*(job() for job in jobs), return_exceptions=True)
    failures = [result for result in results if isinstance(result, BaseException)]
    if failures:
        log.error("QStash maintenance heartbeat had %s failed sub-jobs", len(failures))
        raise RuntimeError("One or more scheduled maintenance jobs failed.") from failures[0]


router = APIRouter(prefix="/internal/qstash/scheduler", tags=["Internal Scheduler"])
Job = Callable[[], Awaitable[None]]
_ALLOWED_JOBS: dict[str, tuple[int, Job]] = {
    "J1": (714201, job_memory_purge),
    "J2": (714202, job_session_cleanup), "J3": (714203, job_behavioral_consistency_audit),
    "J4": (714204, job_market_signal_digest), "J5": (714205, job_narrative_coherence_check),
    "J6": (714206, job_health_report),
    "J7": (714207, job_social_due_posts),
    "J8": (714208, job_qstash_maintenance),
    "J9": (714209, job_whatsapp_inbox),
    "J10": (714210, job_media_status_reconcile),
    "J11": (714211, job_media_composition_reconcile),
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


async def _claim_delivery(redis, key: str, token: str) -> str:
    acquired = await redis.set(key, f"running:{token}", ex=_DELIVERY_LEASE_SECONDS, nx=True)
    if acquired:
        return "claimed"
    return "completed" if await redis.get(key) == "completed" else "running"


async def _release_delivery(redis, key: str, token: str) -> None:
    await redis.eval(_RELEASE_CLAIM_SCRIPT, 1, key, f"running:{token}")


async def _complete_delivery(redis, key: str, token: str) -> bool:
    return bool(await redis.eval(_COMPLETE_CLAIM_SCRIPT, 1, key,
                                 f"running:{token}", _DELIVERY_RETENTION_SECONDS))


def verify_qstash_signature(signature: str, body: bytes, destination_url: str,
                            current_key: str, next_key: str) -> dict[str, object] | None:
    if not signature or not current_key or not next_key:
        return None
    claims: dict[str, object] | None = None
    for key in (current_key, next_key):
        try:
            claims = jwt.decode(signature, key, algorithms=["HS256"], issuer="Upstash",
                options={"require": ["iss", "sub", "exp", "nbf", "body", "jti"]})
            break
        except PyJWTError:
            continue
    if claims is None or claims.get("sub") != destination_url:
        return None
    expected = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode("ascii").rstrip("=")
    supplied = str(claims.get("body", "")).rstrip("=")
    if not hmac.compare_digest(expected, supplied):
        return None
    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti or len(jti) > 256:
        return None
    return claims


def _delivery_key(jti: str) -> str:
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()




async def _dispatch_one_background_job(trigger_id: str) -> dict:
    """Claim and execute one durable job using an existing QStash heartbeat."""
    if AsyncSessionLocal is None:
        raise RuntimeError("persistent_job_storage_unavailable")
    worker_id = f"qstash-{trigger_id}-{token_urlsafe(12)}"
    async with AsyncSessionLocal() as claim_session:
        job = await claim_next_job(claim_session, worker_id=worker_id)
        await claim_session.commit()
    if job is None:
        return {"status": "no_work"}

    try:
        async with AsyncSessionLocal() as work_session:
            result = await execute_job(work_session, job)
            completed = await complete_job(
                work_session, job_id=job["id"], worker_id=worker_id, result=result
            )
            if not completed:
                raise RuntimeError("job_lease_lost")
            await work_session.commit()
        return {"status": "processed", "job_id": str(job["id"])}
    except Exception as exc:
        log.exception("Background job failed during QStash heartbeat",
                      extra={"job_id": str(job["id"]), "trigger_id": trigger_id})
        async with AsyncSessionLocal() as failure_session:
            await fail_job(
                failure_session,
                job_id=job["id"],
                worker_id=worker_id,
                attempts=int(job["attempts"]),
                max_attempts=int(job["max_attempts"]),
                error_code=(str(exc)[:80] if isinstance(exc, ValueError) else exc.__class__.__name__),
            )
            await failure_session.commit()
        return {"status": "retry_scheduled", "job_id": str(job["id"])}

@router.post("/{job_id}")
async def run_scheduled_job(job_id: str, request: Request) -> dict:
    if not settings.qstash_scheduler_enabled:
        raise HTTPException(status_code=503, detail="Scheduled runner is disabled.")
    if job_id not in _ALLOWED_JOBS:
        raise HTTPException(status_code=404, detail="Unknown scheduled job.")
    if engine is None:
        raise HTTPException(status_code=503, detail="Persistent database is unavailable.")
    if not settings.qstash_scheduler_base_url:
        raise HTTPException(status_code=503, detail="Scheduler destination URL is not configured.")
    current_key = settings.qstash_current_signing_key.get_secret_value() if settings.qstash_current_signing_key else ""
    next_key = settings.qstash_next_signing_key.get_secret_value() if settings.qstash_next_signing_key else ""
    body = await request.body()
    destination = f"{settings.qstash_scheduler_base_url.rstrip('/')}/internal/qstash/scheduler/{job_id}"
    claims = verify_qstash_signature(request.headers.get("Upstash-Signature", ""),
                                     body, destination, current_key, next_key)
    if claims is None:
        raise HTTPException(status_code=401, detail="Invalid QStash signature.")
    key = _delivery_key(str(claims["jti"]))
    token = token_urlsafe(24)
    try:
        status = await state.claim("qstash_delivery", key, token, _DELIVERY_LEASE_SECONDS)
    except Exception:
        log.exception("QStash delivery deduplication unavailable")
        raise HTTPException(status_code=503, detail="Delivery protection unavailable.") from None
    if status == "completed":
        return {"status": "already_completed", "job_id": job_id}
    if status != "claimed":
        raise HTTPException(status_code=409, detail="Delivery is already being processed.")
    lock_id, job = _ALLOWED_JOBS[job_id]
    try:
        async with engine.connect() as connection:
            acquired = await connection.scalar(text("SELECT pg_try_advisory_lock(:lock_id)"), {"lock_id": lock_id})
            await connection.commit()
            if not acquired:
                await state.release_claim("qstash_delivery", key, token)
                raise HTTPException(status_code=409, detail="Scheduled job is already running.")
            try:
                await job()
                if job_id == "J7":
                    try:
                        dispatch_result = await _dispatch_one_background_job("J7")
                        log.info("Background job heartbeat processed",
                                 extra={"trigger_id": "J7", **dispatch_result})
                    except Exception:
                        # Keep the existing social-post schedule successful even if
                        # the background dispatcher is temporarily unavailable.
                        log.exception("Background job heartbeat failed")
                completed = await state.complete_claim("qstash_delivery", key, token, _DELIVERY_RETENTION_SECONDS)
                if not completed:
                    raise HTTPException(status_code=503, detail="Delivery completion could not be recorded.")
                return {"status": "completed", "job_id": job_id}
            except HTTPException:
                raise
            except Exception:
                log.exception("QStash scheduled job failed", extra={"job_id": job_id})
                await state.release_claim("qstash_delivery", key, token)
                raise HTTPException(status_code=500, detail="Scheduled job failed.") from None
            finally:
                await connection.execute(text("SELECT pg_advisory_unlock(:lock_id)"), {"lock_id": lock_id})
                await connection.commit()
    except HTTPException:
        raise
    except Exception:
        log.exception("QStash scheduler execution failed", extra={"job_id": job_id})
        await state.release_claim("qstash_delivery", key, token)
        raise HTTPException(status_code=500, detail="Scheduled job failed.") from None

@router.post("/jobs/dispatch")
async def dispatch_background_job(request: Request) -> dict:
    """QStash-compatible durable job dispatcher for Render Free deployments."""
    if not settings.qstash_scheduler_enabled:
        raise HTTPException(status_code=503, detail="Scheduled job dispatch is disabled.")
    if engine is None or AsyncSessionLocal is None:
        raise HTTPException(status_code=503, detail="Persistent job storage is unavailable.")
    if not settings.qstash_scheduler_base_url:
        raise HTTPException(status_code=503, detail="Scheduler destination URL is not configured.")

    current_key = settings.qstash_current_signing_key.get_secret_value() if settings.qstash_current_signing_key else ""
    next_key = settings.qstash_next_signing_key.get_secret_value() if settings.qstash_next_signing_key else ""
    body = await request.body()
    destination = (
        f"{settings.qstash_scheduler_base_url.rstrip('/')}/internal/qstash/scheduler/jobs/dispatch"
    )
    claims = verify_qstash_signature(
        request.headers.get("Upstash-Signature", ""), body, destination, current_key, next_key
    )
    if claims is None:
        raise HTTPException(status_code=401, detail="Invalid QStash signature.")

    delivery_key = _delivery_key(str(claims["jti"]))
    delivery_token = token_urlsafe(24)
    try:
        delivery_status = await state.claim(
            "qstash_job_dispatch", delivery_key, delivery_token, _DELIVERY_LEASE_SECONDS
        )
    except Exception:
        log.exception("QStash job dispatch deduplication unavailable")
        raise HTTPException(status_code=503, detail="Dispatch protection unavailable.") from None
    if delivery_status == "completed":
        return {"status": "already_completed"}
    if delivery_status != "claimed":
        raise HTTPException(status_code=409, detail="Dispatch delivery is already running.")

    worker_id = f"qstash-{delivery_token}"
    try:
        async with AsyncSessionLocal() as claim_session:
            job = await claim_next_job(claim_session, worker_id=worker_id)
            await claim_session.commit()
        if job is None:
            await state.complete_claim(
                "qstash_job_dispatch", delivery_key, delivery_token, _DELIVERY_RETENTION_SECONDS
            )
            return {"status": "no_work"}

        try:
            async with AsyncSessionLocal() as work_session:
                result = await execute_job(work_session, job)
                completed = await complete_job(
                    work_session, job_id=job["id"], worker_id=worker_id, result=result
                )
                if not completed:
                    raise RuntimeError("job_lease_lost")
                await work_session.commit()
        except Exception as exc:
            log.exception("QStash background job failed", extra={"job_id": str(job["id"])})
            async with AsyncSessionLocal() as failure_session:
                await fail_job(
                    failure_session, job_id=job["id"], worker_id=worker_id,
                    attempts=int(job["attempts"]), max_attempts=int(job["max_attempts"]),
                    error_code=(str(exc)[:80] if isinstance(exc, ValueError) else exc.__class__.__name__),
                )
                await failure_session.commit()

        completed_delivery = await state.complete_claim(
            "qstash_job_dispatch", delivery_key, delivery_token, _DELIVERY_RETENTION_SECONDS
        )
        if not completed_delivery:
            raise RuntimeError("qstash_delivery_completion_lost")
        return {"status": "processed", "job_id": str(job["id"])}
    except Exception:
        await state.release_claim("qstash_job_dispatch", delivery_key, delivery_token)
        log.exception("QStash background dispatch failed")
        raise HTTPException(status_code=500, detail="Background dispatch failed.") from None
