from types import SimpleNamespace

import pytest

from app.scheduler import jobs


def test_durable_jobstore_url_normalizes_async_postgres_driver(monkeypatch) -> None:
    monkeypatch.setattr(
        jobs,
        "settings",
        SimpleNamespace(
            is_persistent=True,
            database_url="postgresql+asyncpg://user:pass@db.example:5432/pamasmma?sslmode=require",
        ),
    )

    assert jobs._durable_jobstore_url() == (
        "postgresql+psycopg://user:pass@db.example:5432/pamasmma?sslmode=require"
    )


def test_durable_jobstore_url_rejects_ephemeral_mode(monkeypatch) -> None:
    monkeypatch.setattr(
        jobs, "settings", SimpleNamespace(is_persistent=False, database_url=None)
    )

    with pytest.raises(RuntimeError, match="persistent PostgreSQL"):
        jobs._durable_jobstore_url()


def test_persistent_scheduler_uses_postgres_jobstore(monkeypatch) -> None:
    configured: dict[str, object] = {}
    added: list[str] = []
    triggers: dict[str, object] = {}

    class FakeScheduler:
        def configure(self, **kwargs: object) -> None:
            configured.update(kwargs)

        def add_job(self, _func: object, _trigger: object, **kwargs: object) -> None:
            job_id = str(kwargs["id"])
            added.append(job_id)
            triggers[job_id] = _trigger

    class FakeJobStore:
        def __init__(self, *, url: str) -> None:
            configured["jobstore_url"] = url

    monkeypatch.setattr(
        jobs,
        "settings",
        SimpleNamespace(
            is_persistent=True,
            database_url="postgresql+asyncpg://user:pass@db.example/pamasmma",
            scheduler_timezone="Africa/Nairobi",
        ),
    )
    monkeypatch.setattr(jobs, "scheduler", FakeScheduler())
    monkeypatch.setattr(jobs, "SQLAlchemyJobStore", FakeJobStore)
    monkeypatch.setattr(jobs, "_scheduler_configured", False)

    jobs.configure_scheduler()

    assert configured["jobstore_url"] == (
        "postgresql+psycopg://user:pass@db.example/pamasmma"
    )
    assert "default" in configured["jobstores"]  # type: ignore[operator]
    assert len(added) == 9
    assert triggers["J2_session_cleanup"].interval.total_seconds() == 3600
    assert triggers["J6_health_report"].interval.total_seconds() == 21600
    assert triggers["J9_whatsapp_inbox"].interval.total_seconds() == 60


@pytest.mark.asyncio
@pytest.mark.skipif(
    __import__("os").getenv("RUN_DURABLE_TESTS") != "1",
    reason="real PostgreSQL scheduler persistence is opt-in",
)
async def test_scheduler_jobs_survive_scheduler_restart() -> None:
    """Exercise APScheduler's real SQLAlchemyJobStore against CI PostgreSQL."""
    from uuid import uuid4

    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.interval import IntervalTrigger

    job_id = "durable_scheduler_" + uuid4().hex
    first = AsyncIOScheduler(timezone="UTC")
    first.configure(jobstores={"default": jobs.SQLAlchemyJobStore(url=jobs._durable_jobstore_url())})
    first.start(paused=True)
    try:
        first.add_job(
            jobs.job_health_report,
            IntervalTrigger(hours=24),
            id=job_id,
            replace_existing=True,
        )
    finally:
        first.shutdown(wait=False)

    second = AsyncIOScheduler(timezone="UTC")
    second.configure(jobstores={"default": jobs.SQLAlchemyJobStore(url=jobs._durable_jobstore_url())})
    second.start(paused=True)
    try:
        restored = second.get_job(job_id)
        assert restored is not None
        assert restored.id == job_id
        assert restored.func is jobs.job_health_report
        second.remove_job(job_id)
    finally:
        second.shutdown(wait=False)

