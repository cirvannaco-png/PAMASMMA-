"""PAMASMMA scheduler jobs backed by PostgreSQL."""
import logging
from datetime import UTC, datetime

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import get_settings

log = logging.getLogger(__name__)
settings = get_settings()
scheduler = AsyncIOScheduler(timezone=settings.scheduler_timezone)
_scheduler_configured = False


def _durable_jobstore_url() -> str:
    if not settings.is_persistent or not settings.database_url:
        raise RuntimeError("Durable scheduler requires persistent PostgreSQL configuration")
    url = settings.database_url
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    url = url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


async def job_memory_purge() -> None:
    from app.embeddings.service import purge_expired_memories
    deleted = await purge_expired_memories(max_age_days=180)
    log.info("[J1] Memory purge complete — deleted %s records", deleted)


async def job_session_cleanup() -> None:
    from app.postgres_state import reconcile_session_ttls
    cleaned = await reconcile_session_ttls(1800)
    log.info("[J2] Session cleanup complete — reconciled %s rows", cleaned)


async def job_behavioral_consistency_audit() -> None:
    from app.database import pg_event_bus
    await pg_event_bus.publish("scheduler_event", {"job": "J3",
        "name": "behavioral_consistency_audit", "triggered_at": datetime.now(UTC).isoformat()})


async def job_market_signal_digest() -> None:
    await _emit_scheduler_event("J4", "market_signal_digest")


async def job_narrative_coherence_check() -> None:
    await _emit_scheduler_event("J5", "narrative_coherence_check")


async def job_social_due_posts() -> None:
    from app.social.store import process_due_posts
    count = await process_due_posts()
    log.info("[J7] Social scheduled posts processed — %s", count)


async def job_social_engagement_sync() -> None:
    from app.social.store import sync_all_accounts
    result = await sync_all_accounts()
    log.info("[J8] Social engagement sync complete — %s", result)


async def job_whatsapp_inbox() -> None:
    from app.social.whatsapp.worker import process_whatsapp_inbox
    count = await process_whatsapp_inbox()
    log.info("[J9] WhatsApp inbox messages processed — %s", count)


async def job_media_status_reconcile() -> None:
    from app.media.router import reconcile_pending_media_jobs
    result = await reconcile_pending_media_jobs(limit=10)
    log.info("[J10] FAL media status reconciliation complete — %s", result)


async def job_media_composition_reconcile() -> None:
    from app.media.composition import reconcile_pending_composition_jobs
    result = await reconcile_pending_composition_jobs(limit=10)
    log.info("[J11] Hosted composition reconciliation complete — %s", result)


async def job_health_report() -> None:
    from app.database import engine
    from app.postgres_state import ping
    if engine is None:
        raise RuntimeError("Database engine is unavailable in durable scheduler mode")
    await ping()
    await _emit_scheduler_event("J6", "health_report", {"postgres_state": True, "database": True})


async def _emit_scheduler_event(job_id: str, name: str, extra: dict | None = None) -> None:
    from app.database import pg_event_bus
    await pg_event_bus.publish("scheduler_event", {"job": job_id, "name": name,
        "triggered_at": datetime.now(UTC).isoformat(), **(extra or {})})


def configure_scheduler() -> None:
    global _scheduler_configured
    if not _scheduler_configured:
        if settings.is_persistent:
            scheduler.configure(jobstores={"default": SQLAlchemyJobStore(url=_durable_jobstore_url())})
        _scheduler_configured = True
    scheduler.add_job(job_memory_purge, CronTrigger(hour=2, minute=0, timezone=settings.scheduler_timezone),
        id="J1_memory_purge", replace_existing=True, misfire_grace_time=3600)
    scheduler.add_job(job_session_cleanup, IntervalTrigger(hours=1), id="J2_session_cleanup", replace_existing=True)
    scheduler.add_job(job_behavioral_consistency_audit, CronTrigger(hour=6, minute=0, timezone=settings.scheduler_timezone),
        id="J3_behavioral_audit", replace_existing=True, misfire_grace_time=3600)
    scheduler.add_job(job_market_signal_digest, CronTrigger(hour=7, minute=0, timezone=settings.scheduler_timezone),
        id="J4_market_digest", replace_existing=True, misfire_grace_time=3600)
    scheduler.add_job(job_narrative_coherence_check, CronTrigger(day_of_week="mon", hour=8, minute=0, timezone=settings.scheduler_timezone),
        id="J5_narrative_coherence", replace_existing=True)
    scheduler.add_job(job_health_report, IntervalTrigger(hours=6), id="J6_health_report", replace_existing=True)
    scheduler.add_job(job_social_due_posts, IntervalTrigger(minutes=1), id="J7_social_due_posts", replace_existing=True, max_instances=1)
    scheduler.add_job(job_social_engagement_sync, IntervalTrigger(minutes=10), id="J8_social_engagement_sync", replace_existing=True, max_instances=1)
    scheduler.add_job(job_whatsapp_inbox, IntervalTrigger(minutes=1), id="J9_whatsapp_inbox", replace_existing=True, max_instances=1)
    scheduler.add_job(job_media_status_reconcile, IntervalTrigger(minutes=1), id="J10_media_status_reconcile", replace_existing=True, max_instances=1)
    scheduler.add_job(job_media_composition_reconcile, IntervalTrigger(minutes=1), id="J11_media_composition_reconcile", replace_existing=True, max_instances=1)
