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

    class FakeScheduler:
        def configure(self, **kwargs: object) -> None:
            configured.update(kwargs)

        def add_job(self, _func: object, _trigger: object, **kwargs: object) -> None:
            added.append(str(kwargs["id"]))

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
    assert len(added) == 8
