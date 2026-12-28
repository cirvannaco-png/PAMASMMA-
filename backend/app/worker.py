"""PAMASMMA durable background worker.

The HTTP API and recurring jobs are deliberately separated so web replicas do
not duplicate scheduler execution. The worker also waits for the production
Alembic head before starting recurring jobs during a fresh deployment.
"""
import asyncio
import logging
import signal
from pathlib import Path
from time import monotonic

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.background.service import claim_next_job, complete_job, execute_job, fail_job
from app.config import get_settings
from app.database import AsyncSessionLocal, close_db, engine, init_db, pg_event_bus
from app.redis_client import close_redis
from app.scheduler.jobs import configure_scheduler, scheduler

log = logging.getLogger(__name__)
settings = get_settings()
SCHEMA_WAIT_TIMEOUT_SECONDS = 180
SCHEMA_WAIT_INITIAL_DELAY_SECONDS = 2
SCHEMA_WAIT_MAX_DELAY_SECONDS = 10


def get_schema_head() -> str:
    """Resolve the repository's current Alembic head instead of pinning a stale revision."""
    backend_dir = Path(__file__).resolve().parents[1]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "migrations"))
    head = ScriptDirectory.from_config(config).get_current_head()
    if head is None:
        raise RuntimeError("PAMASMMA Alembic migration graph has no current head.")
    return head


async def wait_for_schema_head() -> None:
    """Wait for the database to reach the repository's current Alembic head."""
    if not settings.is_persistent:
        return
    if engine is None:
        raise RuntimeError("Database engine is unavailable in durable worker mode.")

    schema_head = get_schema_head()
    deadline = monotonic() + SCHEMA_WAIT_TIMEOUT_SECONDS
    delay = SCHEMA_WAIT_INITIAL_DELAY_SECONDS

    while monotonic() < deadline:
        try:
            async with engine.connect() as connection:
                result = await connection.execute(
                    text("SELECT version_num FROM alembic_version LIMIT 1")
                )
                row = result.first()
            current = str(row[0]) if row else None
            if current == schema_head:
                log.info("Worker schema check passed at Alembic head %s", schema_head)
                return
            log.warning(
                "Worker waiting for Alembic head %s; current=%s",
                schema_head,
                current or "uninitialized",
            )
        except Exception as exc:
            log.warning(
                "Worker waiting for database schema to become ready: %s",
                type(exc).__name__,
            )

        await asyncio.sleep(delay)
        delay = min(delay * 2, SCHEMA_WAIT_MAX_DELAY_SECONDS)

    raise RuntimeError(
        f"Database did not reach Alembic head {schema_head} within "
        f"{SCHEMA_WAIT_TIMEOUT_SECONDS} seconds."
    )



async def _run_background_jobs(stop_event: asyncio.Event) -> None:
    """Poll the durable PostgreSQL ledger; leases make retries restart-safe."""
    if not settings.is_persistent or AsyncSessionLocal is None:
        log.warning("Background job polling disabled: persistent PostgreSQL is required")
        return
    worker_id = f"prime-worker-{id(stop_event)}"
    while not stop_event.is_set():
        try:
            async with AsyncSessionLocal() as claim_session:
                job = await claim_next_job(claim_session, worker_id=worker_id)
                await claim_session.commit()
            if job is None:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=5)
                except TimeoutError:
                    pass
                continue
            job_id = job["id"]
            try:
                async with AsyncSessionLocal() as work_session:
                    result = await execute_job(work_session, job)
                    completed = await complete_job(
                        work_session, job_id=job_id, worker_id=worker_id, result=result
                    )
                    if not completed:
                        raise RuntimeError("job_lease_lost")
                    await work_session.commit()
            except Exception as exc:
                log.exception("Background job execution failed", extra={"job_id": str(job_id)})
                async with AsyncSessionLocal() as failure_session:
                    await fail_job(
                        failure_session, job_id=job_id, worker_id=worker_id,
                        attempts=int(job["attempts"]), max_attempts=int(job["max_attempts"]),
                        error_code=(str(exc)[:80] if isinstance(exc, ValueError) else exc.__class__.__name__),
                    )
                    await failure_session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Background job polling failed")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=10)
            except TimeoutError:
                pass


async def run_worker() -> None:
    if not settings.scheduler_enabled:
        raise RuntimeError("SCHEDULER_ENABLED must be true for the PAMASMMA worker.")

    stop_event = asyncio.Event()

    def request_shutdown() -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda _signum, _frame: request_shutdown())
        except (ValueError, RuntimeError):
            # Signal registration is best-effort for embedded/test execution.
            pass

    await init_db()
    await wait_for_schema_head()
    await pg_event_bus.connect()
    configure_scheduler()
    scheduler.start()
    background_task = asyncio.create_task(_run_background_jobs(stop_event))
    log.info("PAMASMMA worker started", extra={"version": settings.app_version})

    try:
        await stop_event.wait()
    finally:
        background_task.cancel()
        await asyncio.gather(background_task, return_exceptions=True)
        if scheduler.running:
            scheduler.shutdown(wait=False)
        await pg_event_bus.disconnect()
        await close_redis()
        await close_db()
        log.info("PAMASMMA worker stopped")


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
