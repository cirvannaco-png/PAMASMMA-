"""Authenticated API for durable background work and execution approvals."""
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.background.service import enqueue_job
from app.background.internal_tools import list_internal_tools
from app.database import get_db
from app.security.crypto import encrypt_secret

router = APIRouter(prefix="/jobs", tags=["Background Work"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
Database = Annotated[AsyncSession | None, Depends(get_db)]


class JobCreate(BaseModel):
    kind: Literal["project_snapshot"]
    objective: str = Field(min_length=1, max_length=2000)
    payload: dict = Field(default_factory=dict)
    priority: int = Field(default=50, ge=1, le=100)
    idempotency_key: str | None = Field(default=None, max_length=160)
    scheduled_at: datetime | None = None


class WorkflowStep(BaseModel):
    key: str = Field(min_length=1, max_length=120, pattern=r"^[a-zA-Z0-9_.-]+$")
    agent: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=500)
    depends_on: list[str] = Field(default_factory=list)
    action_class: Literal["read", "internal_write", "external_write", "destructive", "financial"] = "read"
    connector_id: str | None = Field(default=None, max_length=80)
    tool_name: str | None = Field(default=None, max_length=255)
    arguments: dict = Field(default_factory=dict)


class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]


class WorkflowPlanCreate(BaseModel):
    objective: str = Field(min_length=1, max_length=2000)
    steps: list[WorkflowStep] = Field(min_length=1, max_length=30)
    scheduled_at: datetime | None = None


def validate_workflow(steps: list[WorkflowStep]) -> tuple[list[dict], bool]:
    by_key = {step.key: step for step in steps}
    if len(by_key) != len(steps):
        raise ValueError("Workflow step keys must be unique.")
    from app.background.internal_tools import get_internal_tool

    for step in steps:
        if step.action_class in {"read", "internal_write"} and step.tool_name and step.tool_name.startswith("pamasmma."):
            spec = get_internal_tool(step.tool_name)
            if spec is None or spec.action_class != step.action_class:
                raise ValueError("Native tool is not registered for the requested permission class.")
            if step.connector_id:
                raise ValueError("Native tools must not specify a remote connector.")
        elif not step.connector_id or not step.tool_name:
            raise ValueError("Every remote workflow step must bind to an enabled MCP connector and tool.")
        elif step.action_class == "internal_write":
            raise ValueError("Internal writes must use a registered PAMASMMA native tool.")
        if len(set(step.depends_on)) != len(step.depends_on):
            raise ValueError("Workflow dependencies must not contain duplicates.")
        if any(dep not in by_key or dep == step.key for dep in step.depends_on):
            raise ValueError("Workflow dependencies must reference another step.")
    ordered: list[WorkflowStep] = []
    pending = list(steps)
    completed: set[str] = set()
    while pending:
        ready = [step for step in pending if all(dep in completed for dep in step.depends_on)]
        if not ready:
            raise ValueError("Workflow dependencies contain a cycle.")
        ordered.extend(ready)
        completed.update(step.key for step in ready)
        pending = [step for step in pending if step not in ready]
    elevated = any(step.action_class in {"internal_write", "external_write", "destructive", "financial"} for step in steps)
    return ([step.model_dump() for step in ordered], elevated)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_job(body: JobCreate, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable background storage is unavailable.")
    raw_project_id = body.payload.get("project_id")
    try:
        project_id = uuid.UUID(str(raw_project_id))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=422, detail="A valid project_id is required.") from None
    owned_project = await db.scalar(
        text("SELECT id FROM pamasmma_projects WHERE id=:id AND user_id=:user_id"),
        {"id": project_id, "user_id": user["user_id"]},
    )
    if owned_project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    if body.scheduled_at and body.scheduled_at.tzinfo is None:
        raise HTTPException(422, "scheduled_at must include a timezone.")
    try:
        job = await enqueue_job(db, user_id=user["user_id"], kind=body.kind,
            objective=body.objective, payload=body.payload, priority=body.priority,
            idempotency_key=body.idempotency_key,
            run_after=body.scheduled_at.astimezone(UTC) if body.scheduled_at else None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"job": job}


@router.post("/workflows", status_code=status.HTTP_202_ACCEPTED)
async def create_workflow(body: WorkflowPlanCreate, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable background storage is unavailable.")
    try:
        plan, elevated = validate_workflow(body.steps)
        for step in plan:
            step["arguments_enc"] = encrypt_secret(json.dumps(step.pop("arguments", {})))
        payload = {"plan": plan, "governance": "approval_required" if elevated else "policy_autonomous"}
        if body.scheduled_at and body.scheduled_at.tzinfo is None:
            raise ValueError("scheduled_at must include a timezone.")
        job = await enqueue_job(db, user_id=user["user_id"], kind="workflow_plan",
            objective=body.objective, payload=payload,
            run_after=body.scheduled_at.astimezone(UTC) if body.scheduled_at else None)
        for step in plan:
            await db.execute(text("""
                INSERT INTO pamasmma_agent_runs
                  (id,job_id,user_id,agent_name,step_key,status,input_data)
                VALUES (:id,:job_id,:user_id,:agent_name,:step_key,'planned',CAST(:input_data AS jsonb))
                ON CONFLICT (job_id,step_key) DO NOTHING
            """), {"id": uuid.uuid4(), "job_id": job["id"], "user_id": user["user_id"],
                   "agent_name": step["agent"], "step_key": step["key"],
                   "input_data": json.dumps(step)})
        approval = None
        if elevated:
            action_summary = (body.objective + " | " + "; ".join(
                f"{step['action_class']} {'PAMASMMA' if str(step['tool_name']).startswith('pamasmma.') else step['connector_id']}:{step['tool_name']}"
                for step in plan
                if step["action_class"] in {"external_write", "destructive", "financial"}
            ))[:1000]
            approval = (await db.execute(text("""
                INSERT INTO pamasmma_execution_approvals
                  (id,job_id,user_id,action_type,action_summary,expires_at)
                VALUES (:id,:job_id,:user_id,'workflow_external_execution',:summary,
                        GREATEST(now() + interval '24 hours', COALESCE(:scheduled_at,now()) + interval '24 hours'))
                RETURNING id,status,expires_at
            """), {"id": uuid.uuid4(), "job_id": job["id"], "user_id": user["user_id"],
                   "summary": action_summary,
                   "scheduled_at": body.scheduled_at.astimezone(UTC) if body.scheduled_at else None})).mappings().one()
            await db.execute(text("""
                UPDATE pamasmma_background_jobs SET status='waiting_approval',updated_at=now()
                WHERE id=:job_id AND user_id=:user_id
            """), {"job_id": job["id"], "user_id": user["user_id"]})
            job["status"] = "waiting_approval"
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"job": job, "plan": plan, "approval_required_before_external_execution": elevated,
            "approval": dict(approval) if approval else None}


@router.get("/metrics")
async def job_metrics(user: CurrentUser, db: Database) -> dict:
    """Tenant-scoped operational view; never exposes another user's queue."""
    if db is None:
        raise HTTPException(status_code=503, detail="Durable background storage is unavailable.")
    counts = (await db.execute(text("""
        SELECT status, count(*)::int AS count
        FROM pamasmma_background_jobs WHERE user_id=:user_id
        GROUP BY status
    """), {"user_id": user["user_id"]})).mappings().all()
    leases = (await db.execute(text("""
        SELECT count(*) FILTER (WHERE status='running' AND lease_until > now())::int AS active,
               count(*) FILTER (WHERE status='running' AND lease_until <= now())::int AS expired
        FROM pamasmma_background_jobs WHERE user_id=:user_id
    """), {"user_id": user["user_id"]})).mappings().one()
    return {"counts": {row["status"]: row["count"] for row in counts},
            "leases": dict(leases), "observed_at": datetime.now(UTC).isoformat()}


@router.get("")
async def list_jobs(user: CurrentUser, db: Database,
                    limit: int = Query(50, ge=1, le=200)) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable background storage is unavailable.")
    rows = (await db.execute(text("""
        SELECT id,kind,objective,status,priority,payload,result,error_code,attempts,
               max_attempts,run_after,created_at,updated_at,started_at,completed_at
        FROM pamasmma_background_jobs WHERE user_id=:user_id
        ORDER BY created_at DESC LIMIT :limit
    """), {"user_id": user["user_id"], "limit": limit})).mappings().all()
    return {"jobs": [dict(row) for row in rows]}


@router.get("/native-tools")
async def native_tools(_: CurrentUser) -> dict:
    """Expose the static native tool allowlist and permission classes."""
    return {"tools": list_internal_tools()}


@router.get("/{job_id}")
async def get_job(job_id: uuid.UUID, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable background storage is unavailable.")
    row = (await db.execute(text("""
        SELECT id,kind,objective,status,priority,payload,result,error_code,attempts,
               max_attempts,run_after,created_at,updated_at,started_at,completed_at
        FROM pamasmma_background_jobs WHERE id=:id AND user_id=:user_id
    """), {"id": job_id, "user_id": user["user_id"]})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"job": dict(row)}


@router.get("/{job_id}/agents")
async def list_agent_runs(job_id: uuid.UUID, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Agent run storage is unavailable.")
    owned = (await db.execute(text("""
        SELECT id FROM pamasmma_background_jobs WHERE id=:job_id AND user_id=:user_id
    """), {"job_id": job_id, "user_id": user["user_id"]})).first()
    if not owned:
        raise HTTPException(status_code=404, detail="Job not found.")
    rows = (await db.execute(text("""
        SELECT id,agent_name,step_key,status,input_data,output_data,started_at,completed_at,created_at
        FROM pamasmma_agent_runs WHERE job_id=:job_id AND user_id=:user_id
        ORDER BY created_at,step_key
    """), {"job_id": job_id, "user_id": user["user_id"]})).mappings().all()
    return {"agent_runs": [dict(row) for row in rows]}


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: uuid.UUID, user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable background storage is unavailable.")
    result = await db.execute(text("""
        UPDATE pamasmma_background_jobs SET status='cancelled',updated_at=now(),
            lease_owner=NULL,lease_until=NULL
        WHERE id=:id AND user_id=:user_id AND status IN ('queued','retrying','waiting_approval')
    """), {"id": job_id, "user_id": user["user_id"]})
    if int(getattr(result, 'rowcount', 0) or 0) != 1:
        raise HTTPException(status_code=409, detail="Job is not cancellable in its current state.")
    await db.execute(text("""
        UPDATE pamasmma_execution_approvals SET status='rejected',resolved_at=now()
        WHERE job_id=:job_id AND user_id=:user_id AND status='pending'
    """), {"job_id": job_id, "user_id": user["user_id"]})
    return {"status": "cancelled", "job_id": str(job_id)}


@router.post("/approvals/{approval_id}/resolve")
async def resolve_approval(approval_id: uuid.UUID, body: ApprovalDecision,
                           user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable approval storage is unavailable.")
    approval = (await db.execute(text("""
        SELECT a.id,a.job_id,a.status,a.expires_at,j.status AS job_status
        FROM pamasmma_execution_approvals a
        JOIN pamasmma_background_jobs j ON j.id=a.job_id AND j.user_id=a.user_id
        WHERE a.id=:id AND a.user_id=:user_id
        FOR UPDATE OF a,j
    """), {"id": approval_id, "user_id": user["user_id"]})).mappings().first()
    if not approval or approval["status"] != "pending":
        raise HTTPException(status_code=404, detail="Pending approval not found.")
    if approval["job_status"] != "waiting_approval":
        await db.execute(text("""
            UPDATE pamasmma_execution_approvals SET status='rejected',resolved_at=now()
            WHERE id=:id AND user_id=:user_id AND status='pending'
        """), {"id": approval_id, "user_id": user["user_id"]})
        return {"approval_id": str(approval_id), "status": "stale",
                "job_id": str(approval["job_id"]), "execution_enabled": False}
    if approval["expires_at"] <= datetime.now(UTC):
        await db.execute(text("""
            UPDATE pamasmma_execution_approvals SET status='expired',resolved_at=now()
            WHERE id=:id AND user_id=:user_id
        """), {"id": approval_id, "user_id": user["user_id"]})
        await db.execute(text("""
            UPDATE pamasmma_background_jobs SET status='cancelled',updated_at=now()
            WHERE id=:job_id AND user_id=:user_id AND status='waiting_approval'
        """), {"job_id": approval["job_id"], "user_id": user["user_id"]})
        return {"approval_id": str(approval_id), "status": "expired",
                "job_id": str(approval["job_id"]), "execution_enabled": False}
    next_status = "approved" if body.decision == "approve" else "rejected"
    await db.execute(text("""
        UPDATE pamasmma_execution_approvals SET status=:status,resolved_at=now()
        WHERE id=:id AND user_id=:user_id AND status='pending'
    """), {"id": approval_id, "user_id": user["user_id"], "status": next_status})
    await db.execute(text("""
        UPDATE pamasmma_background_jobs SET status=:job_status,updated_at=now()
        WHERE id=:job_id AND user_id=:user_id AND status='waiting_approval'
    """), {"job_id": approval["job_id"], "user_id": user["user_id"],
           "job_status": "queued" if body.decision == "approve" else "cancelled"})
    return {"approval_id": str(approval_id), "status": next_status,
            "job_id": str(approval["job_id"]),
            "execution_enabled": body.decision == "approve",
            "notice": "Approved workflow is queued for governed execution." if body.decision == "approve" else "Workflow rejected; no external action will run."}


@router.get("/approvals/pending")
async def pending_approvals(user: CurrentUser, db: Database) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Durable approval storage is unavailable.")
    rows = (await db.execute(text("""
        SELECT id,job_id,action_type,action_summary,expires_at,created_at
        FROM pamasmma_execution_approvals
        WHERE user_id=:user_id AND status='pending' AND expires_at > now()
        ORDER BY created_at
    """), {"user_id": user["user_id"]})).mappings().all()
    return {"approvals": [dict(row) for row in rows]}
