"""Allowlisted tenant-scoped native tools for durable PAMASMMA workflows.

This registry intentionally exposes a small set of application operations. It
never evaluates Python, imports arbitrary modules, or executes user-supplied SQL.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class ToolSpec:
    def __init__(self, name: str, action_class: str, description: str) -> None:
        self.name = name
        self.action_class = action_class
        self.description = description


_INTERNAL_TOOLS = {
    "pamasmma.projects.get_summary": ToolSpec(
        "pamasmma.projects.get_summary", "read",
        "Read a project and its task counts, scoped to the signed-in owner.",
    ),
    "pamasmma.projects.list_intelligence": ToolSpec(
        "pamasmma.projects.list_intelligence", "read",
        "List goals, milestones, budgets, decisions, risks and dependencies for an owned project.",
    ),
    "pamasmma.contacts.search": ToolSpec(
        "pamasmma.contacts.search", "read",
        "Search the signed-in owner's contacts by name, email, phone or organisation.",
    ),
    "pamasmma.projects.create_intelligence_record": ToolSpec(
        "pamasmma.projects.create_intelligence_record", "internal_write",
        "Create one project intelligence record. Requires explicit founder/user approval.",
    ),
}


def get_internal_tool(name: str) -> ToolSpec | None:
    """Return a registered tool specification; unknown names are never imported."""
    return _INTERNAL_TOOLS.get(name)


def list_internal_tools() -> list[dict[str, str]]:
    return [
        {"name": spec.name, "action_class": spec.action_class, "description": spec.description}
        for spec in _INTERNAL_TOOLS.values()
    ]


class _ProjectRecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: uuid.UUID
    kind: Literal["goal", "milestone", "budget", "decision", "risk", "dependency"]
    title: str = Field(min_length=1, max_length=180)
    description: str = Field(default="", max_length=8000)
    status: str = Field(default="open", max_length=24)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    target_date: datetime | None = None
    depends_on_id: uuid.UUID | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


async def call_internal_tool(
    db: AsyncSession,
    *,
    user_id: str,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Execute one allowlisted native tool with owner-scoped database access."""
    spec = get_internal_tool(tool_name)
    if spec is None:
        raise ValueError("native_tool_not_registered")
    if not isinstance(arguments, dict):
        raise ValueError("native_tool_arguments_must_be_object")

    if tool_name == "pamasmma.projects.get_summary":
        try:
            project_id = uuid.UUID(str(arguments["project_id"]))
        except (KeyError, ValueError, TypeError):
            raise ValueError("project_id_required") from None
        project = (await db.execute(text("""
            SELECT id,name,status,description,updated_at
            FROM pamasmma_projects WHERE id=:id AND user_id=:user_id
        """), {"id": project_id, "user_id": user_id})).mappings().first()
        if not project:
            raise ValueError("project_not_found")
        counts = (await db.execute(text("""
            SELECT count(*)::int AS total,
              count(*) FILTER (WHERE status='done')::int AS completed,
              count(*) FILTER (WHERE status='in_progress')::int AS in_progress,
              count(*) FILTER (WHERE status='todo')::int AS todo,
              count(*) FILTER (WHERE due_at < now() AND status <> 'done')::int AS overdue
            FROM pamasmma_project_tasks WHERE project_id=:id AND user_id=:user_id
        """), {"id": project_id, "user_id": user_id})).mappings().one()
        result = dict(project)
        result["id"] = str(result["id"])
        result["updated_at"] = result["updated_at"].isoformat() if result.get("updated_at") else None
        return {"project": result, "tasks": dict(counts)}

    if tool_name == "pamasmma.projects.list_intelligence":
        try:
            project_id = uuid.UUID(str(arguments["project_id"]))
        except (KeyError, ValueError, TypeError):
            raise ValueError("project_id_required") from None
        kind = arguments.get("kind")
        if kind is not None and kind not in {"goal", "milestone", "budget", "decision", "risk", "dependency"}:
            raise ValueError("invalid_project_record_kind")
        rows = (await db.execute(text("""
            SELECT r.id,r.kind,r.title,r.description,r.status,r.amount,r.currency,
                   r.target_date,r.depends_on_id,r.metadata,r.version,r.created_at,r.updated_at
            FROM pamasmma_project_intelligence r
            JOIN pamasmma_projects p ON p.id=r.project_id AND p.user_id=r.user_id
            WHERE r.project_id=:project_id AND r.user_id=:user_id
              AND (:kind IS NULL OR r.kind=:kind)
            ORDER BY r.updated_at DESC LIMIT 100
        """), {"project_id": project_id, "user_id": user_id, "kind": kind})).mappings().all()
        output = []
        for row in rows:
            item = dict(row)
            for key in ("id", "depends_on_id"):
                if item.get(key) is not None:
                    item[key] = str(item[key])
            for key in ("target_date", "created_at", "updated_at"):
                if item.get(key) is not None:
                    item[key] = item[key].isoformat()
            if item.get("amount") is not None:
                item["amount"] = str(item["amount"])
            output.append(item)
        return {"records": output, "count": len(output)}

    if tool_name == "pamasmma.contacts.search":
        query = str(arguments.get("query", "")).strip()
        if len(query) > 120:
            raise ValueError("contact_query_too_long")
        rows = (await db.execute(text("""
            SELECT id,display_name,email,phone,organization,tags
            FROM pamasmma_contacts
            WHERE user_id=:user_id AND archived_at IS NULL
              AND (:query='' OR display_name ILIKE :pattern OR email ILIKE :pattern
                   OR phone ILIKE :pattern OR organization ILIKE :pattern)
            ORDER BY display_name LIMIT 50
        """), {"user_id": user_id, "query": query, "pattern": f"%{query}%"})).mappings().all()
        return {"contacts": [{**dict(row), "id": str(row["id"])} for row in rows], "count": len(rows)}

    if tool_name == "pamasmma.projects.create_intelligence_record":
        try:
            fields = _ProjectRecordInput.model_validate(arguments)
        except ValidationError as exc:
            raise ValueError("invalid_project_record_arguments") from exc
        owned = await db.scalar(text("""
            SELECT id FROM pamasmma_projects WHERE id=:id AND user_id=:user_id
        """), {"id": fields.project_id, "user_id": user_id})
        if owned is None:
            raise ValueError("project_not_found")
        if fields.kind == "budget" and (fields.amount is None or fields.currency is None):
            raise ValueError("budget_requires_amount_and_currency")
        if fields.depends_on_id:
            dependency = await db.scalar(text("""
                SELECT id FROM pamasmma_project_intelligence
                WHERE id=:id AND project_id=:project_id AND user_id=:user_id
            """), {"id": fields.depends_on_id, "project_id": fields.project_id, "user_id": user_id})
            if dependency is None:
                raise ValueError("dependency_not_in_project")
        row = (await db.execute(text("""
            INSERT INTO pamasmma_project_intelligence
              (id,project_id,user_id,kind,title,description,status,amount,currency,
               target_date,depends_on_id,metadata)
            VALUES (:id,:project_id,:user_id,:kind,:title,:description,:status,:amount,:currency,
                    :target_date,:depends_on_id,CAST(:metadata AS jsonb))
            RETURNING id,project_id,kind,title,description,status,amount,currency,
                      target_date,depends_on_id,metadata,version,created_at,updated_at
        """), {
            "id": uuid.uuid4(), "project_id": fields.project_id, "user_id": user_id,
            "kind": fields.kind, "title": fields.title.strip(), "description": fields.description,
            "status": fields.status, "amount": fields.amount, "currency": fields.currency,
            "target_date": fields.target_date, "depends_on_id": fields.depends_on_id,
            "metadata": json.dumps(fields.metadata, default=str),
        })).mappings().one()
        item = dict(row)
        for key in ("id", "project_id", "depends_on_id"):
            if item.get(key) is not None:
                item[key] = str(item[key])
        for key in ("target_date", "created_at", "updated_at"):
            if item.get(key) is not None:
                item[key] = item[key].isoformat()
        if item.get("amount") is not None:
            item["amount"] = str(item["amount"])
        return {"record": item}

    raise ValueError("native_tool_not_registered")
