"""Durable PostgreSQL job ledger and bounded worker primitives."""
from __future__ import annotations

import json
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
    run_after: datetime | None = None,
) -> dict[str, Any]:
    if kind not in ALLOWED_JOB_KINDS:
        raise ValueError("Unsupported background job kind.")
    if not objective.strip() or len(objective) > 2000:
        raise ValueError("Objective must contain 1–2000 characters.")
    job_id = uuid.uuid4()
    result = await db.execute(text("""
        INSERT INTO pamasmma_background_jobs
          (id,user_id,kind,objective,priority,payload,idempotency_key,max_attempts,run_after)
        VALUES (:id,:user_id,:kind,:objective,:priority,CAST(:payload AS jsonb),:idem,:max_attempts,
                COALESCE(:run_after,now()))
        ON CONFLICT (user_id,idempotency_key) DO NOTHING
        RETURNING id,kind,objective,status,priority,payload,attempts,max_attempts,run_after,created_at
    """), {"id": job_id, "user_id": user_id, "kind": kind, "objective": objective.strip(),
           "priority": priority, "payload": json.dumps(payload or {}), "idem": idempotency_key,
           "max_attempts": max_attempts, "run_after": run_after})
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


async def execute_workflow(db: AsyncSession, job: dict[str, Any]) -> dict[str, Any]:
    """Run a persisted DAG through PAMASMMA's existing permission-aware MCP broker.

    A step is marked running and committed before the remote call. If a worker
    dies during a write, the next attempt sees the running step and refuses to
    replay an action whose external outcome is uncertain.
    """
    from app.integrations.mcp import call_tool
    from app.security.crypto import decrypt_secret

    plan = (job.get("payload") or {}).get("plan")
    if not isinstance(plan, list) or not plan:
        raise ValueError("workflow_plan_missing")
    elevated = any(
        step.get("action_class") in {"internal_write", "external_write", "destructive", "financial"}
        for step in plan
    )
    if elevated:
        approval = (await db.execute(text("""
            SELECT id,status,expires_at FROM pamasmma_execution_approvals
            WHERE job_id=:job_id AND user_id=:user_id
            ORDER BY created_at DESC LIMIT 1
        """), {"job_id": job["id"], "user_id": job["user_id"]})).mappings().first()
        if not approval or approval["status"] != "approved" or approval["expires_at"] <= datetime.now(UTC):
            raise PermissionError("workflow_approval_missing_or_expired")

    completed: list[dict[str, Any]] = []
    for step in plan:
        step_key = str(step["key"])
        prior = (await db.execute(text("""
            SELECT status,output_data FROM pamasmma_agent_runs
            WHERE job_id=:job_id AND user_id=:user_id AND step_key=:step_key
            FOR UPDATE
        """), {"job_id": job["id"], "user_id": job["user_id"], "step_key": step_key})).mappings().first()
        if prior and prior["status"] == "completed":
            completed.append({"key": step_key, "status": "completed", "result": prior["output_data"]})
            continue
        if prior and prior["status"] == "running":
            await db.execute(text("""
                UPDATE pamasmma_agent_runs
                SET status='failed',
                    output_data=CAST(:output AS jsonb),
                    completed_at=now()
                WHERE job_id=:job_id AND user_id=:user_id AND step_key=:step_key
                  AND status='running'
            """), {"output": json.dumps({"error": "outcome_unknown", "replay_blocked": True}),
                   "job_id": job["id"], "user_id": job["user_id"], "step_key": step_key})
            await db.commit()
            raise RuntimeError("workflow_step_outcome_unknown")
        if prior and prior["status"] in {"failed", "skipped"}:
            raise RuntimeError("workflow_step_previously_failed")

        connector_id = step.get("connector_id")
        tool_name = step.get("tool_name")
        try:
            arguments = json.loads(decrypt_secret(str(step.get("arguments_enc") or "")))
        except Exception as exc:
            raise ValueError("workflow_arguments_unavailable") from exc
        action_class = step.get("action_class", "read")
        if not tool_name or not isinstance(arguments, dict):
            raise ValueError("workflow_step_missing_tool_binding")
        if action_class not in {"read", "internal_write", "external_write", "destructive", "financial"}:
            raise PermissionError("workflow_action_class_not_supported")
        is_native = str(tool_name).startswith("pamasmma.")
        if is_native:
            from app.background.internal_tools import call_internal_tool, get_internal_tool
            spec = get_internal_tool(str(tool_name))
            if connector_id or spec is None or spec.action_class != action_class:
                raise PermissionError("native_tool_not_registered_or_permission_mismatch")
        elif not connector_id or action_class == "internal_write":
            raise ValueError("workflow_step_missing_remote_tool_binding")
        confirmed = action_class in {"internal_write", "external_write", "destructive", "financial"}

        await db.execute(text("""
            UPDATE pamasmma_agent_runs
            SET status='running',started_at=COALESCE(started_at,now())
            WHERE job_id=:job_id AND user_id=:user_id AND step_key=:step_key
              AND status='planned'
        """), {"job_id": job["id"], "user_id": job["user_id"], "step_key": step_key})
        await db.commit()

        # The broker validates the current remote schema, connector ownership,
        # OAuth state, tool annotations, spend gates and confirmation requirement.
        if is_native:
            native_result = await call_internal_tool(
                db, user_id=str(job["user_id"]),
                tool_name=str(tool_name), arguments=arguments,
            )
            output = {
                "source": "pamasmma_internal",
                "trusted": True,
                "tool_name": tool_name,
                "result": native_result,
            }
        else:
            result = await call_tool(
                str(job["user_id"]), str(connector_id), str(tool_name),
                arguments, confirmed=confirmed,
            )
            if result.get("is_error"):
                raise RuntimeError("mcp_tool_returned_error")
            output = {
                "source": "mcp_external",
                "trusted": False,
                "audit_id": result.get("audit_id"),
                "content": result.get("content", []),
                "structured_content": result.get("structured_content"),
            }
        await db.execute(text("""
            UPDATE pamasmma_agent_runs
            SET status='completed',output_data=CAST(:output AS jsonb),completed_at=now()
            WHERE job_id=:job_id AND user_id=:user_id AND step_key=:step_key AND status='running'
        """), {"output": json.dumps(output, default=str), "job_id": job["id"],
               "user_id": job["user_id"], "step_key": step_key})
        await db.commit()
        completed.append({"key": step_key, "status": "completed", "result": output})

    return {"state": "completed", "steps": completed, "approval_required": elevated}


async def execute_job(db: AsyncSession, job: dict[str, Any]) -> dict[str, Any]:
    if job["kind"] == "project_snapshot":
        return await run_project_snapshot(db, job)
    if job["kind"] == "workflow_plan":
        return await execute_workflow(db, job)
    raise ValueError("unregistered_job_kind")
