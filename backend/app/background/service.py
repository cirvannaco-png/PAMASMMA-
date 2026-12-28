"""Durable PostgreSQL job ledger and bounded worker primitives."""
from __future__ import annotations

import json
import uuid
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

ALLOWED_JOB_KINDS = {"project_snapshot", "workflow_plan"}


async def enqueue_job(
    db: AsyncSession, *, user_id: str, kind: str, objective: str,
    payload: dict[str, Any] | None = None, priority: int = 50,
    idempotency_key: str | None = None, max_attempts: int = 3,
) -> dict[str, Any]:
    if kind not in ALLOWED_JOB_KINDS:
        raise ValueError("Unsupported background job kind.")
    if not objective.strip() or len(objective) > 2000:
        raise ValueError("Objective must contain 1–2000 characters.")
    job_id = uuid.uuid4()
    result = await db.execute(text("""
        INSERT INTO pamasmma_background_jobs
          (id,user_id,kind,objective,priority,payload,idempotency_key,max_attempts)
        VALUES (:id,:user_id,:kind,:objective,:priority,CAST(:payload AS jsonb),:idem,:max_attempts)
        ON CONFLICT (user_id,idempotency_key) DO NOTHING
        RETURNING id,kind,objective,status,priority,payload,attempts,max_attempts,run_after,created_at
    """), {"id": job_id, "user_id": user_id, "kind": kind, "objective": objective.strip(),
           "priority": priority, "payload": json.dumps(payload or {}), "idem": idempotency_key,
           "max_attempts": max_attempts})
    row = result.mappings().first()
    if row is None and idempotency_key:
        row = (await db.execute(text("""
            SELECT id,kind,objective,status,priority,payload,attempts,max_attempts,run_after,created_at
            FROM pamasmma_background_jobs WHERE user_id=:user_id AND idempotency_key=:idem
        """), {"user_id": user_id, "idem": idempotency_key})).mappings().first()
    if row is None:
        raise RuntimeError("Job could not be persisted.")
    return dict(row)


async def claim_next_job(db: AsyncSession, *, worker_id: str, lease_seconds: int = 180) -> dict[str, Any] | None:
    now = datetime.now(UTC)
    await db.execute(text("""
        UPDATE pamasmma_background_jobs
        SET status='failed', error_code='lease_expired_max_attempts',
            completed_at=:now, updated_at=:now, lease_owner=NULL, lease_until=NULL
        WHERE status='running' AND lease_until < :now AND attempts >= max_attempts
    """), {"now": now})
    result = await db.execute(text("""
        WITH candidate AS (
          SELECT id FROM pamasmma_background_jobs
          WHERE attempts < max_attempts AND (
                (status IN ('queued','retrying') AND run_after <= :now)
             OR (status='running' AND lease_until < :now))
          ORDER BY priority ASC, created_at ASC
          FOR UPDATE SKIP LOCKED LIMIT 1
        )
        UPDATE pamasmma_background_jobs AS job
        SET status='running', lease_owner=:worker_id,
            lease_until=:lease_until, attempts=job.attempts+1,
            started_at=COALESCE(job.started_at,:now), updated_at=:now
        FROM candidate WHERE job.id=candidate.id
        RETURNING job.id,job.user_id,job.kind,job.objective,job.payload,job.attempts,
                  job.max_attempts,job.lease_owner
    """), {"now": now, "worker_id": worker_id, "lease_until": now + timedelta(seconds=lease_seconds)})
    row = result.mappings().first()
    return dict(row) if row else None


async def complete_job(db: AsyncSession, *, job_id: uuid.UUID, worker_id: str, result: dict[str, Any]) -> bool:
    changed = await db.execute(text("""
        UPDATE pamasmma_background_jobs
        SET status='completed', result=CAST(:result AS jsonb), completed_at=now(),
            updated_at=now(), lease_owner=NULL, lease_until=NULL, error_code=NULL
        WHERE id=:id AND status='running' AND lease_owner=:worker_id
    """), {"id": job_id, "worker_id": worker_id, "result": json.dumps(result)})
    return bool(getattr(changed, 'rowcount', 0) == 1)


async def fail_job(db: AsyncSession, *, job_id: uuid.UUID, worker_id: str, attempts: int,
                   max_attempts: int, error_code: str) -> str:
    next_status = "retrying" if attempts < max_attempts else "failed"
    await db.execute(text("""
        UPDATE pamasmma_background_jobs
        SET status=:status, error_code=:error_code, updated_at=now(),
            run_after=CASE WHEN :status='retrying' THEN now() + make_interval(secs => LEAST(900, 15 * power(2, GREATEST(0,:attempts-1))::int)) ELSE run_after END,
            lease_owner=NULL, lease_until=NULL,
            completed_at=CASE WHEN :status='failed' THEN now() ELSE completed_at END
        WHERE id=:id AND status='running' AND lease_owner=:worker_id
    """), {"id": job_id, "worker_id": worker_id, "status": next_status,
           "attempts": attempts, "error_code": error_code[:80]})
    return next_status


async def run_project_snapshot(db: AsyncSession, job: dict[str, Any]) -> dict[str, Any]:
    raw_project_id = (job.get("payload") or {}).get("project_id")
    try:
        project_id = uuid.UUID(str(raw_project_id))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("project_id_required") from None
    project = (await db.execute(text("""
        SELECT id,name,status,description,updated_at FROM pamasmma_projects
        WHERE id=:project_id AND user_id=:user_id
    """), {"project_id": project_id, "user_id": job["user_id"]})).mappings().first()
    if not project:
        raise ValueError("project_not_found")
    counts = (await db.execute(text("""
        SELECT count(*) AS total,
          count(*) FILTER (WHERE status='done') AS completed,
          count(*) FILTER (WHERE status='in_progress') AS in_progress,
          count(*) FILTER (WHERE status='todo') AS todo,
          count(*) FILTER (WHERE due_at < now() AND status <> 'done') AS overdue
        FROM pamasmma_project_tasks WHERE project_id=:project_id AND user_id=:user_id
    """), {"project_id": project_id, "user_id": job["user_id"]})).mappings().one()
    project_data = dict(project)
    project_data["id"] = str(project_data["id"])
    project_data["updated_at"] = (
        project_data["updated_at"].isoformat() if project_data["updated_at"] else None
    )
    return {"project": project_data, "tasks": dict(counts),
            "generated_at": datetime.now(UTC).isoformat()}


async def execute_job(db: AsyncSession, job: dict[str, Any]) -> dict[str, Any]:
    if job["kind"] == "project_snapshot":
        return await run_project_snapshot(db, job)
    if job["kind"] == "workflow_plan":
        plan = (job.get("payload") or {}).get("plan")
        if not isinstance(plan, list) or not plan:
            raise ValueError("workflow_plan_missing")
        # Plans are persisted and validated here; tool execution is deliberately
        # delegated to permission-scoped adapters added in the next runtime slice.
        return {"plan": plan, "state": "planned", "execution": "awaiting_agent_runtime"}
    raise ValueError("unregistered_job_kind")
