"""
Durable Postgres + Valkey smoke tests.
Enabled only by the dedicated CI durable-infrastructure job.
"""
import os
import uuid
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
from sqlalchemy import text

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

    assert engine is not None
    assert AsyncSessionLocal is not None
    assert await redis_ping()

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
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from pathlib import Path

        backend_dir = Path(__file__).resolve().parents[1]
        alembic_config = Config(str(backend_dir / "alembic.ini"))
        alembic_config.set_main_option(
            "script_location", str(backend_dir / "migrations")
        )
        expected_head = ScriptDirectory.from_config(alembic_config).get_current_head()
        assert expected_head is not None
        assert await connection.scalar(
            text("SELECT version_num FROM alembic_version")
        ) == expected_head
        assert await connection.scalar(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ) is not None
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
    }.issubset(tables)
    if expected_head == "014":
        assert {
            "pamasmma_jarvis_conversations",
            "pamasmma_jarvis_messages",
            "pamasmma_jarvis_voice_sessions",
            "pamasmma_jarvis_voice_delegations",
            "pamasmma_jarvis_voice_usage",
        }.issubset(tables)

    # Scheduled social delivery records must survive process restarts. This
    # creates a future-dated queue item and verifies its persisted state only;
    # it never invokes a social provider or publishes externally.
    from app.social.contracts import Platform, PublishCommand
    from app.social.store import create_account, process_due_posts, queue_post

    social_user_id = "durable-social-" + uuid.uuid4().hex
    social_account = await create_account(
        social_user_id,
        Platform.X,
        {
            "access_token": "durable-ci-token",
            "user_id": "durable-ci-account",
            "scope": "tweet.write",
        },
        external_account_id="durable-ci-account",
        display_name="Durable CI Account",
    )
    queued_post_id = None
    try:
        scheduled_at = datetime.now(UTC) + timedelta(minutes=5)
        queued = await queue_post(
            social_user_id,
            PublishCommand(
                account_id=social_account["id"],
                text="Durable scheduled-post persistence smoke test.",
            ),
            scheduled_at,
        )
        queued_post_id = queued["post_id"]
        async with AsyncSessionLocal() as session:
            stored = (
                await session.execute(
                    text(
                        "SELECT status, scheduled_at FROM pamasmma_social_posts "
                        "WHERE id = CAST(:post_id AS uuid)"
                    ),
                    {"post_id": queued_post_id},
                )
            ).mappings().one()
        assert stored["status"] == "queued"
        assert stored["scheduled_at"] is not None
        assert await process_due_posts() == 0
    finally:
        async with AsyncSessionLocal() as session:
            if queued_post_id:
                await session.execute(
                    text("DELETE FROM pamasmma_social_posts WHERE id = CAST(:post_id AS uuid)"),
                    {"post_id": queued_post_id},
                )
            await session.execute(
                text("DELETE FROM pamasmma_social_accounts WHERE id = CAST(:account_id AS uuid)"),
                {"account_id": social_account["id"]},
            )
            await session.commit()
