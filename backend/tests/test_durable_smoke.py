"""
Durable Postgres + Valkey smoke tests.
Enabled only by the dedicated CI durable-infrastructure job.
"""
import asyncio
import os
import uuid

import pyotp
import pytest
from sqlalchemy import select, text

pytestmark = pytest.mark.asyncio


@pytest.mark.skipif(
    os.getenv("RUN_DURABLE_TESTS") != "1",
    reason="durable infrastructure tests are opt-in",
)
async def test_durable_postgres_valkey_auth_and_kernel() -> None:
    from app.auth.service import setup_totp, verify_totp_for_user
    from app.database import AsyncSessionLocal, engine
    from app.intelligence.registry import get_model_provider
    from app.redis_client import delete_session, get_session, redis_ping, set_session
    from app.worker import get_schema_head

    assert engine is not None
    assert AsyncSessionLocal is not None
    assert await redis_ping()

    # PostgreSQL-backed Redis compatibility: TTL, atomic consume, counters,
    # and lease/idempotency claims must survive independent app instances.
    from app import postgres_state
    state_key = uuid.uuid4().hex
    await postgres_state.put("durable-test", state_key, "payload", 30)
    assert await postgres_state.get("durable-test", state_key) == "payload"
    assert await postgres_state.take("durable-test", state_key) == "payload"
    assert await postgres_state.take("durable-test", state_key) is None
    assert await postgres_state.increment_window("durable-test-rate", state_key, 60) == 1
    assert await postgres_state.increment_window("durable-test-rate", state_key, 60) == 2
    claim_key = uuid.uuid4().hex
    claim_results = await asyncio.gather(
        postgres_state.claim("durable-test-claim", claim_key, "worker-a", 30),
        postgres_state.claim("durable-test-claim", claim_key, "worker-b", 30),
    )
    assert sorted(claim_results) == ["claimed", "running"]
    winning_token = "worker-a" if claim_results[0] == "claimed" else "worker-b"
    assert await postgres_state.complete_claim(
        "durable-test-claim", claim_key, winning_token, 60
    )
    assert await postgres_state.claim("durable-test-claim", claim_key, "retry", 30) == "completed"

    session_id = "durable-smoke-" + uuid.uuid4().hex
    await set_session(session_id, {"user_id": "durable-smoke"})
    try:
        assert await get_session(session_id) == {"user_id": "durable-smoke"}
    finally:
        await delete_session(session_id)

    user_id = "durable-auth-" + uuid.uuid4().hex
    username = f"{user_id}@example.invalid"
    try:
        secret = await setup_totp(user_id, username)
        code = pyotp.TOTP(secret).now()
        assert await verify_totp_for_user(user_id, code)
    finally:
        async with AsyncSessionLocal() as session:
            await session.execute(
                text("DELETE FROM pamasmma_users WHERE user_key = :user_id"),
                {"user_id": user_id},
            )
            await session.commit()

    provider = get_model_provider()
    response = await provider.generate(
        "You are a durable CI smoke-test assistant.",
        [{"role": "user", "content": "State the next action."}],
        256,
    )
    assert "DECISION FRAME" in response

    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT 1")) == 1
        assert await connection.scalar(
            text("SELECT version_num FROM alembic_version")
         ) == get_schema_head()
        assert await connection.scalar(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ) is not None
        assert await connection.scalar(
            text(
                """
                SELECT count(*)
                  FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = 'public'
                   AND c.relkind = 'r'
                   AND (left(c.relname, 9) = 'pamasmma_' OR c.relname = 'alembic_version')
                   AND NOT c.relrowsecurity
                """
            )
        ) == 0
        assert await connection.scalar(
            text(
                """
                SELECT count(*)
                  FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = 'public'
                   AND c.relkind = 'r'
                   AND (left(c.relname, 9) = 'pamasmma_' OR c.relname = 'alembic_version')
                   AND (
                     has_table_privilege('anon', format('%I.%I', n.nspname, c.relname), 'SELECT')
                     OR has_table_privilege('anon', format('%I.%I', n.nspname, c.relname), 'INSERT')
                     OR has_table_privilege('anon', format('%I.%I', n.nspname, c.relname), 'UPDATE')
                     OR has_table_privilege('anon', format('%I.%I', n.nspname, c.relname), 'DELETE')
                     OR has_table_privilege('authenticated', format('%I.%I', n.nspname, c.relname), 'SELECT')
                     OR has_table_privilege('authenticated', format('%I.%I', n.nspname, c.relname), 'INSERT')
                     OR has_table_privilege('authenticated', format('%I.%I', n.nspname, c.relname), 'UPDATE')
                     OR has_table_privilege('authenticated', format('%I.%I', n.nspname, c.relname), 'DELETE')
                   )
                """
            )
        ) == 0
        tables = {
            row[0]
            for row in (
                await connection.execute(
                    text(
                        "SELECT tablename FROM pg_tables "
                        "WHERE schemaname = 'public'"
                    )
                )
            ).all()
        }

    assert {
        "pamasmma_users",
        "pamasmma_memories",
        "pamasmma_action_log",
        "pamasmma_override_queue",
        "pamasmma_decisions",
        "pamasmma_beliefs",
        "pamasmma_outcomes",
        "pamasmma_world_entities",
        "pamasmma_world_relationships",
        "pamasmma_knowledge_sources",
        "pamasmma_knowledge_chunks",
        "pamasmma_social_accounts",
        "pamasmma_social_posts",
        "pamasmma_social_engagement",
        "pamasmma_social_campaigns",
        "pamasmma_mcp_connectors",
        "pamasmma_mcp_tool_audit",
        "pamasmma_jarvis_conversations",
        "pamasmma_jarvis_messages",
        "pamasmma_jarvis_voice_sessions",
        "pamasmma_jarvis_voice_delegations",
        "pamasmma_jarvis_voice_usage",
        "pamasmma_runtime_state",
        "pamasmma_projects",
        "pamasmma_project_tasks",
        "pamasmma_background_jobs",
        "pamasmma_agent_runs",
        "pamasmma_execution_approvals",
        "pamasmma_contacts",
        "pamasmma_contact_identities",
        "pamasmma_conversations",
        "pamasmma_messages",
        "pamasmma_sync_operations",
    }.issubset(tables)


    # Exercise the new project/task routes against real Postgres, including
    # founder ownership isolation and database-level task cascade deletion.
    from fastapi import HTTPException

    from app.models.projects import ProjectTask
    from app.routers.projects import (
        ProjectCreate,
        ProjectUpdate,
        TaskCreate,
        TaskUpdate,
        create_project,
        create_task,
        delete_project,
        delete_task,
        get_project,
        list_projects,
        update_project,
        update_task,
    )

    project_owner = "durable-project-" + uuid.uuid4().hex
    other_owner = "durable-other-" + uuid.uuid4().hex
    async with AsyncSessionLocal() as session:
        created = await create_project(
            ProjectCreate(name="Durable CRUD acceptance"),
            {"user_id": project_owner},
            session,
        )
        project_id = uuid.UUID(created["project"]["id"])
        updated_project = await update_project(
            project_id,
            ProjectUpdate(description="Updated by durable acceptance test"),
            {"user_id": project_owner},
            session,
        )
        assert updated_project["project"]["description"] == "Updated by durable acceptance test"
        first_task = await create_task(
            project_id,
            TaskCreate(title="Create integration tests"),
            {"user_id": project_owner},
            session,
        )
        await create_task(
            project_id,
            TaskCreate(title="Verify cascade deletion"),
            {"user_id": project_owner},
            session,
        )
        listed = await list_projects({"user_id": project_owner}, session, 100)
        assert listed["count"] == 1
        assert listed["projects"][0]["task_count"] == 2
        opened = await get_project(project_id, {"user_id": project_owner}, session)
        assert len(opened["tasks"]) == 2
        with pytest.raises(HTTPException) as ownership_error:
            await get_project(project_id, {"user_id": other_owner}, session)
        assert ownership_error.value.status_code == 404

        updated = await update_task(
            project_id,
            uuid.UUID(first_task["task"]["id"]),
            TaskUpdate(status="done"),
            {"user_id": project_owner},
            session,
        )
        assert updated["task"]["status"] == "done"
        await delete_task(
            project_id,
            uuid.UUID(first_task["task"]["id"]),
            {"user_id": project_owner},
            session,
        )
        await delete_project(project_id, {"user_id": project_owner}, session)
        remaining = await session.scalar(
            select(ProjectTask.id).where(ProjectTask.project_id == project_id)
        )
        assert remaining is None
        await session.commit()


    # Durable Prime job ledger: idempotent enqueue, leased claim, project
    # snapshot execution and owner-scoped completion survive DB boundaries.
    from app.background.service import (
        claim_next_job,
        complete_job,
        enqueue_job,
        execute_job,
    )

    job_owner = "durable-prime-job-" + uuid.uuid4().hex
    async with AsyncSessionLocal() as session:
        job_project = await create_project(
            ProjectCreate(name="Durable Prime snapshot"),
            {"user_id": job_owner},
            session,
        )
        job_project_id = uuid.UUID(job_project["project"]["id"])
        await create_task(
            job_project_id,
            TaskCreate(title="Validate background execution"),
            {"user_id": job_owner},
            session,
        )
        await session.commit()

        idempotency_key = "snapshot-" + uuid.uuid4().hex
        first_job = await enqueue_job(
            session,
            user_id=job_owner,
            kind="project_snapshot",
            objective="Build a durable project progress snapshot.",
            payload={"project_id": str(job_project_id)},
            idempotency_key=idempotency_key,
        )
        duplicate_job = await enqueue_job(
            session,
            user_id=job_owner,
            kind="project_snapshot",
            objective="Duplicate request must reuse the existing job.",
            payload={"project_id": str(job_project_id)},
            idempotency_key=idempotency_key,
        )
        assert first_job["id"] == duplicate_job["id"]
        await session.commit()

        claimed_job = await claim_next_job(session, worker_id="durable-prime-smoke")
        assert claimed_job is not None
        assert claimed_job["id"] == first_job["id"]
        await session.commit()

        snapshot = await execute_job(session, claimed_job)
        assert snapshot["project"]["name"] == "Durable Prime snapshot"
        assert snapshot["tasks"]["total"] == 1
        assert await complete_job(
            session,
            job_id=claimed_job["id"],
            worker_id="durable-prime-smoke",
            result=snapshot,
        )
        await session.commit()
        stored_status = await session.scalar(
            text("SELECT status FROM pamasmma_background_jobs WHERE id=:id"),
            {"id": first_job["id"]},
        )
        assert stored_status == "completed"
        await session.execute(
            text("DELETE FROM pamasmma_projects WHERE id=:id AND user_id=:user_id"),
            {"id": job_project_id, "user_id": job_owner},
        )
        await session.execute(
            text("DELETE FROM pamasmma_background_jobs WHERE id=:id AND user_id=:user_id"),
            {"id": first_job["id"], "user_id": job_owner},
        )
        await session.commit()


    # Unified communications ingestion is provider-neutral and idempotent.
    from app.communications.store import ingest_message

    comms_user = "durable-comms-" + uuid.uuid4().hex
    contact_id = uuid.uuid4()
    provider_message_id = "msg-" + uuid.uuid4().hex
    external_conversation_id = "thread-" + uuid.uuid4().hex
    async with AsyncSessionLocal() as session:
        await session.execute(
            text("""
                INSERT INTO pamasmma_contacts (id,user_id,display_name)
                VALUES (:id,:user_id,'Durable inbox contact')
            """),
            {"id": contact_id, "user_id": comms_user},
        )
        conversation_id, inserted_first = await ingest_message(
            session,
            user_id=comms_user,
            provider="telegram",
            external_conversation_id=external_conversation_id,
            provider_message_id=provider_message_id,
            direction="inbound",
            body="First durable inbound message.",
            contact_id=contact_id,
        )
        _same_conversation_id, inserted_duplicate = await ingest_message(
            session,
            user_id=comms_user,
            provider="telegram",
            external_conversation_id="thread-" + uuid.uuid4().hex,
            provider_message_id=provider_message_id,
            direction="inbound",
            body="First durable inbound message.",
            contact_id=contact_id,
        )
        assert inserted_first is True
        assert inserted_duplicate is False
        unread = await session.scalar(
            text("SELECT unread_count FROM pamasmma_conversations WHERE id=:id"),
            {"id": conversation_id},
        )
        assert unread == 1
        await session.execute(
            text("DELETE FROM pamasmma_conversations WHERE id=:id"),
            {"id": conversation_id},
        )
        await session.execute(
            text("DELETE FROM pamasmma_contacts WHERE id=:id AND user_id=:user_id"),
            {"id": contact_id, "user_id": comms_user},
        )
        await session.commit()


    # Offline sync replays idempotently and records stale task edits as conflicts.
    from app.routers.sync import SyncOperationCreate, apply_sync_operation

    sync_user = "durable-sync-" + uuid.uuid4().hex
    contact_operation_id = uuid.uuid4()
    async with AsyncSessionLocal() as session:
        contact_operation = SyncOperationCreate(
            operation_id=contact_operation_id,
            kind="contact_create",
            payload={"display_name": "Offline-created contact", "notes": "Created on device"},
        )
        applied_contact = await apply_sync_operation(
            contact_operation, {"user_id": sync_user}, session
        )
        assert applied_contact["status"] == "applied"
        await session.commit()
        duplicate_contact = await apply_sync_operation(
            contact_operation, {"user_id": sync_user}, session
        )
        assert duplicate_contact["duplicate"] is True
        assert duplicate_contact["status"] == "applied"
        await session.execute(
            text("DELETE FROM pamasmma_contacts WHERE user_id=:user_id"),
            {"user_id": sync_user},
        )
        await session.execute(
            text("DELETE FROM pamasmma_sync_operations WHERE user_id=:user_id"),
            {"user_id": sync_user},
        )
        await session.commit()

    async with AsyncSessionLocal() as session:
        sync_project = await create_project(
            ProjectCreate(name="Offline sync conflict test"),
            {"user_id": sync_user},
            session,
        )
        sync_project_id = uuid.UUID(sync_project["project"]["id"])
        sync_task = await create_task(
            sync_project_id,
            TaskCreate(title="Resolve offline version"),
            {"user_id": sync_user},
            session,
        )
        sync_task_id = uuid.UUID(sync_task["task"]["id"])
        await session.commit()
        original_version = await session.scalar(
            text("SELECT updated_at FROM pamasmma_project_tasks WHERE id=:id"),
            {"id": sync_task_id},
        )
        await session.commit()

        accepted = await apply_sync_operation(
            SyncOperationCreate(
                operation_id=uuid.uuid4(),
                kind="project_task_status",
                payload={"task_id": str(sync_task_id), "status": "done",
                         "base_updated_at": original_version.isoformat()},
            ),
            {"user_id": sync_user},
            session,
        )
        assert accepted["status"] == "applied"
        await session.commit()

        stale = await apply_sync_operation(
            SyncOperationCreate(
                operation_id=uuid.uuid4(),
                kind="project_task_status",
                payload={"task_id": str(sync_task_id), "status": "todo",
                         "base_updated_at": original_version.isoformat()},
            ),
            {"user_id": sync_user},
            session,
        )
        assert stale["status"] == "conflict"
        await session.commit()
        await session.execute(
            text("DELETE FROM pamasmma_projects WHERE id=:id AND user_id=:user_id"),
            {"id": sync_project_id, "user_id": sync_user},
        )
        await session.execute(
            text("DELETE FROM pamasmma_sync_operations WHERE user_id=:user_id"),
            {"user_id": sync_user},
        )
        await session.commit()

    # Founder correction lifecycle must be durable and immediately visible.
    from app.intelligence.founder_corrections import (
        approve_override,
        create_override,
        list_approved_corrections,
        list_overrides,
    )

    correction_user_id = "durable-correction-" + uuid.uuid4().hex
    correction_id = await create_override(
        "S2",
        "Use measurable campaign targets.",
        "Validate the durable founder correction workflow.",
        correction_user_id,
    )
    try:
        pending_corrections = await list_overrides(
            correction_user_id,
            "pending",
        )
        assert len(pending_corrections) == 1
        assert pending_corrections[0]["id"] == correction_id
        assert await approve_override(correction_id, correction_user_id)
        approved_corrections = await list_approved_corrections(
            correction_user_id,
            "S2",
        )
        assert len(approved_corrections) == 1
        assert approved_corrections[0]["directive"] == "Use measurable campaign targets."
    finally:
        async with AsyncSessionLocal() as session:
            await session.execute(
                text(
                    "DELETE FROM pamasmma_override_queue "
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {"id": correction_id},
            )
            await session.commit()

    from app.jarvis.service import (
        TurnAlreadyInProgress,
        begin_turn,
        create_conversation,
        finish_turn,
        get_conversation,
    )

    async with AsyncSessionLocal() as session:
        conversation = await create_conversation(
            session,
            user_id="durable-jarvis-" + uuid.uuid4().hex,
            title="Durable JARVIS smoke test",
        )
        owner_id = conversation.user_id
        conversation_id = conversation.id
        turn_id, history, user_message = await begin_turn(
            session,
            owner_id,
            conversation_id,
            "Test durable JARVIS conversation persistence.",
        )
        assert user_message["role"] == "user"
        assert history[-1]["content"] == "Test durable JARVIS conversation persistence."

        with pytest.raises(TurnAlreadyInProgress):
            await begin_turn(
                session,
                owner_id,
                conversation_id,
                "This concurrent turn must be rejected.",
            )
        await session.rollback()

        assistant_message = await finish_turn(
            session,
            owner_id,
            conversation_id,
            turn_id,
            "Durable assistant response.",
        )
        assert assistant_message is not None
        assert assistant_message["role"] == "assistant"

        stored_conversation, stored_messages = await get_conversation(
            session,
            owner_id,
            conversation_id,
        )
        assert stored_conversation.id == conversation_id
        assert [message.role for message in stored_messages] == ["user", "assistant"]

        voice_turn_id, _voice_history, voice_user_message = await begin_turn(
            session,
            owner_id,
            conversation_id,
            "Check this voice transcript.",
            modality="voice",
            delegation_id="item_voice_durable_test",
        )
        assert voice_user_message["role"] == "user"
        voice_assistant_message = await finish_turn(
            session,
            owner_id,
            conversation_id,
            voice_turn_id,
            "Voice response persisted.",
            modality="voice",
        )
        assert voice_assistant_message is not None
        assert voice_assistant_message["modality"] == "voice"

        from app.jarvis.service import (
            DelegationConflict,
            claim_voice_delegation,
            close_voice_session,
            finish_voice_delegation,
            register_voice_session,
        )
        from app.models.jarvis import JarvisVoiceUsage

        voice_session = await register_voice_session(
            session, owner_id, conversation_id, "provider-session-" + uuid.uuid4().hex, "gpt-live-1.1"
        )
        claimed, cached = await claim_voice_delegation(
            session, owner_id, conversation_id, "durable-delegation-key", "unique transcript"
        )
        assert claimed == "claimed" and cached is None
        response_cache = {"assistant_message": {"content": "idempotent"}}
        await finish_voice_delegation(
            session, owner_id, conversation_id, "durable-delegation-key", response_cache
        )
        replay_status, replay = await claim_voice_delegation(
            session, owner_id, conversation_id, "durable-delegation-key", "unique transcript"
        )
        assert replay_status == "completed" and replay == response_cache
        with pytest.raises(DelegationConflict):
            await claim_voice_delegation(
                session, owner_id, conversation_id, "durable-delegation-key", "changed transcript"
            )
        usage = await session.scalar(
            select(JarvisVoiceUsage).where(JarvisVoiceUsage.voice_session_id == voice_session.id)
        )
        assert usage is not None and usage.status == "awaiting_provider"
        assert await close_voice_session(
            session, owner_id, conversation_id, voice_session.provider_session_id
        )

        _, all_messages = await get_conversation(session, owner_id, conversation_id)
        assert [message.modality for message in all_messages] == ["text", "text", "voice", "voice"]
        await session.execute(
            text("DELETE FROM pamasmma_jarvis_conversations WHERE id = CAST(:id AS uuid)"),
            {"id": str(conversation_id)},
        )
        await session.commit()
