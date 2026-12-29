"""Standalone durable worker for PAMASMMA background jobs.

Run with: python -m app.background.worker
The worker uses PostgreSQL leases; it does not depend on an always-on Redis
connection or in-memory scheduler state. Multiple replicas may safely poll.
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.background.service import claim_next_job, complete_job, execute_job, fail_job
from app.config import get_settings
from app.database import AsyncSessionLocal

log = logging.getLogger("pamasmma.worker")
settings = get_settings()
POLL_SECONDS = max(1, int(os.getenv("WORKER_POLL_SECONDS", "5")))
LEASE_SECONDS = max(60, int(os.getenv("WORKER_LEASE_SECONDS", "180")))
HEARTBEAT_SECONDS = max(15, min(LEASE_SECONDS // 3, 60))
WORKER_ID = os.getenv("WORKER_ID") or f"{socket.gethostname()}:{uuid.uuid4().hex[:12]}"


async def _heartbeat(job_id: uuid.UUID, stop: asyncio.Event, lease_lost: asyncio.Event) -> None:
    """Extend only the lease still owned by this worker."""
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=HEARTBEAT_SECONDS)
            return
        except TimeoutError:
            pass
        if AsyncSessionLocal is None:
            return
        async with AsyncSessionLocal() as db:
            result = await db.execute(text("""
                UPDATE pamasmma_background_jobs
                SET lease_until=:lease_until, updated_at=now()
                WHERE id=:job_id AND status='running' AND lease_owner=:worker_id
            """), {"lease_until": datetime.now(UTC) + timedelta(seconds=LEASE_SECONDS),
                   "job_id": job_id, "worker_id": WORKER_ID})
            await db.commit()
            if getattr(result, "rowcount", 0) != 1:
                log.warning("job lease lost", extra={"job_id": str(job_id)})
                lease_lost.set()
                return


async def process_one() -> bool:
    if AsyncSessionLocal is None:
        raise RuntimeError("Background worker requires persistent PostgreSQL.")
    async with AsyncSessionLocal() as db:
        job = await claim_next_job(db, worker_id=WORKER_ID, lease_seconds=LEASE_SECONDS)
        await db.commit()
    if not job:
        return False

    job_id = uuid.UUID(str(job["id"]))
    stop_heartbeat = asyncio.Event()
    lease_lost = asyncio.Event()
    heartbeat = asyncio.create_task(_heartbeat(job_id, stop_heartbeat, lease_lost))
    try:
        async def _execute() -> dict:
            async with AsyncSessionLocal() as db:
                return await execute_job(db, job)

        execution = asyncio.create_task(_execute())
        done, _ = await asyncio.wait({execution, heartbeat}, return_when=asyncio.FIRST_COMPLETED)
        if heartbeat in done and not stop_heartbeat.is_set():
            execution.cancel()
            with suppress(asyncio.CancelledError):
                await execution
            if lease_lost.is_set():
                raise RuntimeError("job_lease_lost")
            await heartbeat
        result = await execution
        async with AsyncSessionLocal() as db:
            completed = await complete_job(db, job_id=job_id, worker_id=WORKER_ID, result=result)
            await db.commit()
        if not completed:
            log.warning("job result discarded because lease ownership changed", extra={"job_id": str(job_id)})
        else:
            log.info("job completed", extra={"job_id": str(job_id), "kind": job["kind"]})
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.exception("job execution failed", extra={"job_id": str(job_id), "kind": job.get("kind")})
        # Store a stable error code, not raw exception text that may contain secrets.
        error_code = str(exc).split(":", 1)[0][:80] or "execution_error"
        async with AsyncSessionLocal() as db:
            next_status = await fail_job(
                db, job_id=job_id, worker_id=WORKER_ID,
                attempts=int(job["attempts"]), max_attempts=int(job["max_attempts"]),
                error_code=error_code,
            )
            await db.commit()
        log.warning("job transitioned after failure", extra={"job_id": str(job_id), "status": next_status})
    finally:
        stop_heartbeat.set()
        heartbeat.cancel()
        with suppress(asyncio.CancelledError):
            await heartbeat
    return True


async def run(stop_event: asyncio.Event | None = None) -> None:
    if not settings.is_persistent or AsyncSessionLocal is None:
        raise RuntimeError("PAMASMMA worker refuses to start without persistent PostgreSQL.")
    stopping = stop_event or asyncio.Event()
    if stop_event is None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with suppress(NotImplementedError):
                loop.add_signal_handler(sig, stopping.set)
    log.info("worker started", extra={"worker_id": WORKER_ID, "poll_seconds": POLL_SECONDS})
    while not stopping.is_set():
        try:
            worked = await process_one()
            if not worked:
                try:
                    await asyncio.wait_for(stopping.wait(), timeout=POLL_SECONDS)
                except TimeoutError:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("worker polling cycle failed")
            try:
                await asyncio.wait_for(stopping.wait(), timeout=min(POLL_SECONDS * 2, 30))
            except TimeoutError:
                pass
    log.info("worker stopped", extra={"worker_id": WORKER_ID})


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    asyncio.run(run())
