"""Application services for the PAMASMMA social growth subsystem."""
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.runtime import memory_store
from app.security.crypto import decrypt_secret, encrypt_secret
from app.social.contracts import (
    Capability,
    Platform,
    PublishCommand,
    ReplyCommand,
    SocialProviderError,
)
from app.social.providers.adapters import get_provider

settings = get_settings()


def _now() -> datetime:
    return datetime.now(UTC)


def _token_value(data: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = data.get(key)
        if value:
            return str(value)
    return None


def _capabilities(platform: Platform) -> list[str]:
    return [cap.value for cap in get_provider(platform).capabilities]


def _is_retryable_delivery_error(exc: Exception) -> bool:
    if isinstance(exc, SocialProviderError):
        return (
            exc.code in {"network_error", "provider_timeout", "rate_limited"}
            or exc.status_code in {408, 425, 429}
            or exc.status_code >= 500
        )
    return isinstance(exc, (TimeoutError, ConnectionError))


def _retry_delay_seconds(attempt: int) -> int:
    exponent = max(0, attempt - 1)
    delay = settings.social_delivery_retry_base_seconds * (2**exponent)
    return int(min(delay, 3600))


async def _access_token_for(account: dict[str, Any]) -> str:
    """Return a usable token and refresh it shortly before expiry when possible."""
    token = decrypt_secret(account["access_token_enc"])
    expires_at = account.get("token_expires_at")
    refresh_enc = account.get("refresh_token_enc")
    if not expires_at or not refresh_enc:
        return token
    if expires_at > _now() + timedelta(seconds=120):
        return token

    provider = get_provider(Platform(account["platform"]))
    try:
        refreshed = await provider.refresh_token(decrypt_secret(refresh_enc))
    except SocialProviderError:
        if settings.is_persistent and AsyncSessionLocal is not None:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    text(
                        """
                        UPDATE pamasmma_social_accounts
                        SET status = 'reauth_required', updated_at = now()
                        WHERE id = :id
                        """
                    ),
                    {"id": account["id"]},
                )
                await session.commit()
        else:
            account["status"] = "reauth_required"
        raise

    new_token = _token_value(refreshed, "access_token", "token")
    if not new_token:
        raise ValueError("Provider refresh response did not contain an access token.")

    new_refresh = _token_value(refreshed, "refresh_token")
    expires_in = refreshed.get("expires_in")
    new_expiry = None
    if expires_in:
        new_expiry = datetime.fromtimestamp(
            _now().timestamp() + int(expires_in), UTC
        )

    account["access_token_enc"] = encrypt_secret(new_token)
    if new_refresh:
        account["refresh_token_enc"] = encrypt_secret(new_refresh)
    if new_expiry:
        account["token_expires_at"] = new_expiry
    account["status"] = "active"

    if settings.is_persistent and AsyncSessionLocal is not None:
        async with AsyncSessionLocal() as session:
            await session.execute(
                text(
                    """
                    UPDATE pamasmma_social_accounts
                    SET access_token_enc = :access_token_enc,
                        refresh_token_enc = :refresh_token_enc,
                        token_expires_at = :token_expires_at,
                        status = 'active',
                        updated_at = now()
                    WHERE id = :id
                    """
                ),
                {
                    "id": account["id"],
                    "access_token_enc": account["access_token_enc"],
                    "refresh_token_enc": account.get("refresh_token_enc"),
                    "token_expires_at": account.get("token_expires_at"),
                },
            )
            await session.commit()

    return new_token


def _public_account(record: dict[str, Any]) -> dict[str, Any]:
    platform = Platform(record["platform"])
    return {
        "id": str(record["id"]),
        "platform": record["platform"],
        "external_account_id": record["external_account_id"],
        "display_name": record.get("display_name"),
        "status": record.get("status", "active"),
        "scopes": record.get("scopes", []),
        "capabilities": _capabilities(platform),
    }


async def create_account(
    user_id: str,
    platform: Platform,
    token_data: dict[str, Any],
    external_account_id: str | None = None,
    display_name: str | None = None,
) -> dict[str, Any]:
    access = _token_value(token_data, "access_token", "token")
    if not access:
        raise ValueError("OAuth response did not contain an access token.")

    refresh = _token_value(token_data, "refresh_token")
    expires_in = token_data.get("expires_in")
    expiry = None
    if expires_in:
        expiry = datetime.fromtimestamp(_now().timestamp() + int(expires_in), UTC)

    external_id = external_account_id or _token_value(
        token_data, "user_id", "id", "sub"
    )
    if not external_id:
        raise ValueError("An external account id is required for this provider.")

    raw_scope = token_data.get("scope", "")
    if isinstance(raw_scope, list):
        scopes = [str(item).strip() for item in raw_scope if str(item).strip()]
    else:
        scopes = [
            item.strip()
            for item in str(raw_scope).replace(",", " ").split()
            if item.strip()
        ]
    record = {
        "id": uuid.uuid4(),
        "user_id": user_id,
        "platform": platform.value,
        "external_account_id": external_id,
        "display_name": display_name
        or token_data.get("name")
        or token_data.get("username"),
        "access_token_enc": encrypt_secret(access),
        "refresh_token_enc": encrypt_secret(refresh) if refresh else None,
        "token_expires_at": expiry,
        "scopes": scopes,
        "metadata": token_data.get("metadata", {}),
        "status": "active",
        "created_at": _now(),
        "updated_at": _now(),
    }

    if not settings.is_persistent:
        memory_store.social_accounts[:] = [
            account
            for account in memory_store.social_accounts
            if not (
                account["user_id"] == user_id
                and account["platform"] == platform.value
                and account["external_account_id"] == external_id
            )
        ]
        memory_store.social_accounts.append(record)
        return _public_account(record)

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        await session.execute(
            text(
                """
                INSERT INTO pamasmma_social_accounts
                (
                    id, user_id, platform, external_account_id, display_name,
                    access_token_enc, refresh_token_enc, token_expires_at,
                    scopes, metadata, status
                )
                VALUES
                (
                    :id, :user_id, :platform, :external_account_id, :display_name,
                    :access_token_enc, :refresh_token_enc, :token_expires_at,
                    CAST(:scopes AS jsonb), CAST(:metadata AS jsonb), :status
                )
                ON CONFLICT (user_id, platform, external_account_id)
                DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    access_token_enc = EXCLUDED.access_token_enc,
                    refresh_token_enc = EXCLUDED.refresh_token_enc,
                    token_expires_at = EXCLUDED.token_expires_at,
                    scopes = EXCLUDED.scopes,
                    metadata = EXCLUDED.metadata,
                    status = 'active',
                    updated_at = now()
                """
            ),
            {
                **record,
                "scopes": json.dumps(scopes),
                "metadata": json.dumps(record["metadata"]),
            },
        )
        await session.commit()

    return _public_account(record)


async def list_accounts(user_id: str) -> list[dict[str, Any]]:
    if not settings.is_persistent:
        return [
            _public_account(account)
            for account in memory_store.social_accounts
            if account["user_id"] == user_id
        ]

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(
                """
                SELECT id, platform, external_account_id, display_name,
                       status, scopes
                FROM pamasmma_social_accounts
                WHERE user_id = :user_id
                ORDER BY created_at DESC
                """
            ),
            {"user_id": user_id},
        )
        rows = result.mappings().all()

    return [
        {
            "id": str(row["id"]),
            "platform": row["platform"],
            "external_account_id": row["external_account_id"],
            "display_name": row["display_name"],
            "status": row["status"],
            "scopes": row["scopes"] or [],
            "capabilities": _capabilities(Platform(row["platform"])),
        }
        for row in rows
    ]


async def get_account(user_id: str, account_id: str) -> dict[str, Any] | None:
    if not settings.is_persistent:
        return next(
            (
                account
                for account in memory_store.social_accounts
                if str(account["id"]) == account_id
                and account["user_id"] == user_id
            ),
            None,
        )

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(
                """
                SELECT *
                FROM pamasmma_social_accounts
                WHERE id = :id AND user_id = :user_id
                """
            ),
            {"id": account_id, "user_id": user_id},
        )
        row = result.mappings().first()

    return dict(row) if row else None


async def delete_account(user_id: str, account_id: str) -> bool:
    account = await get_account(user_id, account_id)
    if not account:
        return False

    if not settings.is_persistent:
        memory_store.social_accounts[:] = [
            item
            for item in memory_store.social_accounts
            if str(item["id"]) != account_id
        ]
        return True

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        await session.execute(
            text(
                """
                DELETE FROM pamasmma_social_accounts
                WHERE id = :id AND user_id = :user_id
                """
            ),
            {"id": account_id, "user_id": user_id},
        )
        await session.commit()

    return True


async def _persist_post(post: dict[str, Any]) -> None:
    if not settings.is_persistent:
        memory_store.social_posts.append(post)
        return

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        await session.execute(
            text(
                """
                INSERT INTO pamasmma_social_posts
                (
                    id, account_id, platform_post_id, status, content,
                    scheduled_at, published_at, metrics, error
                )
                VALUES
                (
                    :id, :account_id, :platform_post_id, :status,
                    CAST(:content AS jsonb), :scheduled_at, :published_at,
                    CAST(:metrics AS jsonb), :error
                )
                """
            ),
            {
                **post,
                "content": json.dumps(post["content"]),
                "metrics": json.dumps(post["metrics"]),
            },
        )
        await session.commit()


async def publish_now(
    user_id: str,
    command: PublishCommand,
) -> dict[str, Any]:
    account = await get_account(user_id, command.account_id)
    if not account:
        raise ValueError("Social account not found.")

    platform = Platform(account["platform"])
    provider = get_provider(platform)
    result = await provider.publish(
        await _access_token_for(account),
        command,
        account["external_account_id"],
    )
    post = {
        "id": uuid.uuid4(),
        "account_id": account["id"],
        "platform_post_id": _token_value(result, "id", "post_id", "uri"),
        "status": "published",
        "content": command.model_dump(mode="json"),
        "scheduled_at": None,
        "published_at": _now(),
        "metrics": {},
        "error": None,
        "created_at": _now(),
    }
    await _persist_post(post)
    return {
        "status": "published",
        "post_id": str(post["id"]),
        "platform_post_id": post["platform_post_id"],
        "provider_response": result,
    }


async def queue_post(
    user_id: str,
    command: PublishCommand,
    scheduled_at: datetime,
) -> dict[str, Any]:
    account = await get_account(user_id, command.account_id)
    if not account:
        raise ValueError("Social account not found.")

    post = {
        "id": uuid.uuid4(),
        "account_id": account["id"],
        "platform_post_id": None,
        "status": "queued",
        "content": command.model_dump(mode="json"),
        "scheduled_at": scheduled_at,
        "published_at": None,
        "metrics": {},
        "error": None,
        "created_at": _now(),
    }
    await _persist_post(post)
    return {
        "status": "queued",
        "post_id": str(post["id"]),
        "scheduled_at": scheduled_at.isoformat(),
    }


async def process_due_posts() -> int:
    if not settings.is_persistent:
        now = _now()
        due = [
            post
            for post in memory_store.social_posts
            if post["status"] in {"queued", "processing"}
            and (
                (
                    post.get("next_attempt_at") is None
                    and post.get("scheduled_at")
                    and post["scheduled_at"] <= now
                )
                or (post.get("next_attempt_at") and post["next_attempt_at"] <= now)
                or (
                    post["status"] == "processing"
                    and post.get("lease_expires_at")
                    and post["lease_expires_at"] <= now
                )
            )
        ]
    else:
        assert AsyncSessionLocal is not None
        async with AsyncSessionLocal() as session:
            # Recover deliveries whose worker lease expired, then atomically
            # claim due work with SKIP LOCKED so multiple workers do not race.
            await session.execute(
                text(
                    """
                    UPDATE pamasmma_social_posts
                    SET status = 'queued',
                        lease_expires_at = NULL
                    WHERE status = 'processing'
                      AND lease_expires_at <= now()
                    """
                )
            )
            result = await session.execute(
                text(
                    """
                    WITH claim AS (
                        SELECT id
                        FROM pamasmma_social_posts
                        WHERE status = 'queued'
                          AND (
                              (next_attempt_at IS NULL AND scheduled_at <= now())
                              OR next_attempt_at <= now()
                          )
                        ORDER BY COALESCE(next_attempt_at, scheduled_at), created_at
                        FOR UPDATE SKIP LOCKED
                        LIMIT 50
                    )
                    UPDATE pamasmma_social_posts AS p
                    SET status = 'processing',
                        delivery_attempts = p.delivery_attempts + 1,
                        last_attempt_at = now(),
                        lease_expires_at = now() + make_interval(
                            secs => :lease_seconds
                        )
                    FROM claim
                    WHERE p.id = claim.id
                    RETURNING p.*
                    """
                ),
                {"lease_seconds": settings.social_delivery_lease_seconds},
            )
            due = [dict(row) for row in result.mappings().all()]
            await session.commit()

    processed = 0
    for post in due:
        if not settings.is_persistent:
            attempt = int(post.get("delivery_attempts") or 0) + 1
            post["status"] = "processing"
            post["delivery_attempts"] = attempt
            post["last_attempt_at"] = _now()
            post["lease_expires_at"] = (
                _now() + timedelta(seconds=settings.social_delivery_lease_seconds)
            )
        try:
            if settings.is_persistent:
                assert AsyncSessionLocal is not None
                async with AsyncSessionLocal() as session:
                    result = await session.execute(
                        text(
                            """
                            SELECT a.*, p.content
                            FROM pamasmma_social_accounts AS a
                            JOIN pamasmma_social_posts AS p
                              ON p.account_id = a.id
                            WHERE p.id = :post_id
                            """
                        ),
                        {"post_id": post["id"]},
                    )
                    row = result.mappings().first()
                account = dict(row) if row else None
            else:
                account = next(
                    (
                        item
                        for item in memory_store.social_accounts
                        if item["id"] == post["account_id"]
                    ),
                    None,
                )

            if not account:
                raise ValueError("Social account for scheduled post no longer exists.")

            command = PublishCommand.model_validate(post["content"])
            result = await get_provider(Platform(account["platform"])).publish(
                await _access_token_for(account),
                command,
                account["external_account_id"],
            )
            platform_post_id = _token_value(result, "id", "post_id", "uri")

            if settings.is_persistent:
                assert AsyncSessionLocal is not None
                async with AsyncSessionLocal() as session:
                    await session.execute(
                        text(
                            """
                            UPDATE pamasmma_social_posts
                            SET status = 'published',
                                platform_post_id = :platform_post_id,
                                published_at = now(),
                                next_attempt_at = NULL,
                                lease_expires_at = NULL,
                                error = NULL
                            WHERE id = :id AND status = 'processing'
                            """
                        ),
                        {"platform_post_id": platform_post_id, "id": post["id"]},
                    )
                    await session.commit()
            else:
                post.update(
                    {
                        "status": "published",
                        "platform_post_id": platform_post_id,
                        "published_at": _now(),
                        "next_attempt_at": None,
                        "lease_expires_at": None,
                        "error": None,
                    }
                )

            processed += 1
        except Exception as exc:
            attempts = int(post.get("delivery_attempts") or 0)
            retryable = _is_retryable_delivery_error(exc)
            can_retry = retryable and attempts < settings.social_delivery_max_attempts
            if can_retry:
                retry_at = _now() + timedelta(seconds=_retry_delay_seconds(attempts))
                if settings.is_persistent:
                    assert AsyncSessionLocal is not None
                    async with AsyncSessionLocal() as session:
                        await session.execute(
                            text(
                                """
                                UPDATE pamasmma_social_posts
                                SET status = 'queued',
                                    next_attempt_at = :next_attempt_at,
                                    lease_expires_at = NULL,
                                    error = :error
                                WHERE id = :id
                                  AND status = 'processing'
                                """
                            ),
                            {
                                "next_attempt_at": retry_at,
                                "error": str(exc)[:2000],
                                "id": post["id"],
                            },
                        )
                        await session.commit()
                else:
                    post.update(
                        {
                            "status": "queued",
                            "next_attempt_at": retry_at,
                            "lease_expires_at": None,
                            "error": str(exc)[:2000],
                        }
                    )
            else:
                if settings.is_persistent:
                    assert AsyncSessionLocal is not None
                    async with AsyncSessionLocal() as session:
                        await session.execute(
                            text(
                                """
                                UPDATE pamasmma_social_posts
                                SET status = 'failed',
                                    next_attempt_at = NULL,
                                    lease_expires_at = NULL,
                                    error = :error
                                WHERE id = :id
                                  AND status = 'processing'
                                """
                            ),
                            {"error": str(exc)[:2000], "id": post["id"]},
                        )
                        await session.commit()
                else:
                    post.update(
                        {
                            "status": "failed",
                            "next_attempt_at": None,
                            "lease_expires_at": None,
                            "error": str(exc)[:2000],
                        }
                    )

    return processed


def classify_engagement(
    text_value: str | None,
) -> tuple[str, str, str]:
    value = (text_value or "").lower()

    if any(
        phrase in value
        for phrase in (
            "price",
            "cost",
            "buy",
            "order",
            "how much",
        )
    ):
        return "lead", "neutral", "high"

    if any(
        phrase in value
        for phrase in (
            "refund",
            "charged",
            "broken",
            "complaint",
            "angry",
            "scam",
            "problem",
        )
    ):
        return "complaint", "negative", "urgent"

    if any(
        phrase in value
        for phrase in (
            "love",
            "great",
            "amazing",
            "thanks",
            "beautiful",
        )
    ):
        return "praise", "positive", "normal"

    if any(
        phrase in value
        for phrase in (
            "how",
            "what",
            "when",
            "where",
            "can i",
        )
    ):
        return "question", "neutral", "normal"

    return "conversation", "neutral", "normal"


async def sync_engagement(
    user_id: str,
    account_id: str,
) -> dict[str, Any]:
    account = await get_account(user_id, account_id)
    if not account:
        raise ValueError("Social account not found.")

    provider = get_provider(Platform(account["platform"]))
    data = await provider.list_engagement(
        await _access_token_for(account),
        account["external_account_id"],
    )
    raw_items = data.get("items") or data.get("data") or []

    created: list[dict[str, Any]] = []
    for item in raw_items:
        item_id = str(
            item.get("id")
            or item.get("comment_id")
            or item.get("tweet_id")
            or ""
        )
        if not item_id:
            continue

        snippet = (item.get("snippet") or {}).get("topLevelComment") or {}
        snippet_data = snippet.get("snippet") or {}
        text_value = (
            item.get("text")
            or item.get("message")
            or snippet_data.get("textOriginal")
        )
        intent, sentiment, priority = classify_engagement(text_value)
        record = {
            "id": uuid.uuid4(),
            "account_id": account["id"],
            "item_id": item_id,
            "kind": "comment_or_mention",
            "author_name": (
                item.get("author_name")
                or (item.get("from") or {}).get("name")
            ),
            "text": text_value,
            "intent": intent,
            "sentiment": sentiment,
            "priority": priority,
            "responded_at": None,
            "metadata": item,
            "created_at": _now(),
        }

        if settings.is_persistent:
            assert AsyncSessionLocal is not None
            async with AsyncSessionLocal() as session:
                await session.execute(
                    text(
                        """
                        INSERT INTO pamasmma_social_engagement
                        (
                            id, account_id, item_id, kind, author_name,
                            text, intent, sentiment, priority, metadata
                        )
                        VALUES
                        (
                            :id, :account_id, :item_id, :kind, :author_name,
                            :text, :intent, :sentiment, :priority,
                            CAST(:metadata AS jsonb)
                        )
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {**record, "metadata": json.dumps(record["metadata"])},
                )
                await session.commit()
        else:
            memory_store.social_engagement.append(record)

        created.append(
            {
                "id": str(record["id"]),
                "item_id": item_id,
                "intent": intent,
                "sentiment": sentiment,
                "priority": priority,
                "text": text_value,
            }
        )

    if created:
        from app.embeddings.service import store_memory

        summary_parts = []
        for item in created[:25]:
            summary_parts.append(
                f"- {item['intent']}/{item['sentiment']}/{item['priority']}: "
                f"{item['text'] or ''}"
            )

        await store_memory(
            user_id=user_id,
            system_id="S2",
            content=(
                f"Social engagement sync for {account['platform']} "
                f"({account['external_account_id']})\n"
                + "\n".join(summary_parts)[:8000]
            ),
            metadata={
                "memory_type": "social_outcome",
                "importance": 0.7,
                "reliability": 0.8,
                "platform": account["platform"],
                "engagement_count": len(created),
            },
        )

    return {"count": len(created), "items": created}


async def reply_to_engagement(
    user_id: str,
    command: ReplyCommand,
) -> dict[str, Any]:
    account = await get_account(user_id, command.account_id)
    if not account:
        raise ValueError("Social account not found.")

    command = command.model_copy(
        update={
            "external_account_id": account["external_account_id"],
        }
    )
    result = await get_provider(Platform(account["platform"])).reply(
        await _access_token_for(account),
        command,
    )
    return {"status": "replied", "provider_response": result}


async def list_engagement(
    user_id: str,
    limit: int = 100,
) -> list[dict[str, Any]]:
    if not settings.is_persistent:
        account_ids = {
            account["id"]
            for account in memory_store.social_accounts
            if account["user_id"] == user_id
        }
        memory_rows = [
            entry
            for entry in reversed(memory_store.social_engagement)
            if entry["account_id"] in account_ids
        ][:limit]
        return [
            {
                key: (
                    str(value)
                    if key in {"id", "account_id"}
                    else (
                        value.isoformat()
                        if hasattr(value, "isoformat")
                        else value
                    )
                )
                for key, value in entry.items()
            }
            for entry in memory_rows
        ]

    assert AsyncSessionLocal is not None
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(
                """
                SELECT e.*, a.platform
                FROM pamasmma_social_engagement AS e
                JOIN pamasmma_social_accounts AS a
                  ON a.id = e.account_id
                WHERE a.user_id = :user_id
                ORDER BY e.created_at DESC
                LIMIT :limit
                """
            ),
            {"user_id": user_id, "limit": limit},
        )
        db_rows = result.mappings().all()

    return [
        {
            key: (
                str(value)
                if key in {"id", "account_id"}
                else (
                    value.isoformat()
                    if hasattr(value, "isoformat")
                    else value
                )
            )
            for key, value in dict(row).items()
        }
        for row in db_rows
    ]


async def plan_campaign(
    user_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    account = await get_account(user_id, payload["account_id"])
    if not account:
        raise ValueError("Social account not found.")

    campaign = {
        "id": uuid.uuid4(),
        "account_id": uuid.UUID(payload["account_id"]),
        "ad_account_id": payload.get("ad_account_id"),
        "external_campaign_id": None,
        "name": payload["name"],
        "objective": payload["objective"],
        "budget": payload.get("daily_budget")
        or payload.get("lifetime_budget"),
        "currency": payload.get("currency", "USD"),
        "status": "planned",
        "config": payload,
        "metrics": {},
        "approved_at": None,
        "created_at": _now(),
    }

    if not settings.is_persistent:
        memory_store.social_campaigns.append(campaign)
    else:
        assert AsyncSessionLocal is not None
        async with AsyncSessionLocal() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO pamasmma_social_campaigns
                    (
                        id, account_id, ad_account_id, name, objective,
                        budget, currency, status, config, metrics
                    )
                    VALUES
                    (
                        :id, :account_id, :ad_account_id, :name, :objective,
                        :budget, :currency, :status,
                        CAST(:config AS jsonb), CAST(:metrics AS jsonb)
                    )
                    """
                ),
                {
                    **campaign,
                    "config": json.dumps(campaign["config"]),
                    "metrics": json.dumps(campaign["metrics"]),
                },
            )
            await session.commit()

    return {
        "campaign_id": str(campaign["id"]),
        "status": "planned",
        "approval_required": True,
    }


async def approve_campaign(
    user_id: str,
    campaign_id: str,
) -> dict[str, Any]:
    if settings.is_persistent:
        assert AsyncSessionLocal is not None
        async with AsyncSessionLocal() as session:
            db_result = await session.execute(
                text(
                    """
                    SELECT c.*, a.user_id, a.platform, a.access_token_enc
                    FROM pamasmma_social_campaigns AS c
                    JOIN pamasmma_social_accounts AS a
                      ON a.id = c.account_id
                    WHERE c.id = :campaign_id
                      AND a.user_id = :user_id
                    """
                ),
                {"campaign_id": campaign_id, "user_id": user_id},
            )
            row = db_result.mappings().first()
        campaign = dict(row) if row else None
    else:
        campaign = next(
            (
                item
                for item in memory_store.social_campaigns
                if str(item["id"]) == campaign_id
            ),
            None,
        )
        if campaign:
            account = next(
                (
                    item
                    for item in memory_store.social_accounts
                    if item["id"] == campaign["account_id"]
                    and item["user_id"] == user_id
                ),
                None,
            )
            if account:
                campaign = {
                    **campaign,
                    "platform": account["platform"],
                    "access_token_enc": account["access_token_enc"],
                }

    if not campaign:
        raise ValueError("Campaign not found.")

    provider = get_provider(Platform(campaign["platform"]))
    provider.require(Capability.ADS_WRITE)

    config = dict(campaign["config"])
    config.setdefault("name", campaign["name"])
    config.setdefault("objective", campaign["objective"])
    config.setdefault("status", "PAUSED")

    account = await get_account(user_id, str(campaign["account_id"]))
    if not account:
        raise ValueError("Social account not found.")

    provider_result = await provider.create_campaign(
        await _access_token_for(account),
        campaign.get("ad_account_id") or "",
        config,
    )
    external_id = _token_value(provider_result, "id", "campaign_id")

    if settings.is_persistent:
        assert AsyncSessionLocal is not None
        async with AsyncSessionLocal() as session:
            await session.execute(
                text(
                    """
                    UPDATE pamasmma_social_campaigns
                    SET status = 'created',
                        external_campaign_id = :external_id,
                        approved_at = now()
                    WHERE id = :id
                    """
                ),
                {
                    "external_id": external_id,
                    "id": campaign_id,
                },
            )
            await session.commit()
    else:
        campaign.update(
            {
                "status": "created",
                "external_campaign_id": external_id,
                "approved_at": _now(),
            }
        )

    return {
        "status": "created",
        "campaign_id": campaign_id,
        "external_campaign_id": external_id,
        "provider_response": provider_result,
    }


async def get_analytics(
    user_id: str,
    account_id: str,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    account = await get_account(user_id, account_id)
    if not account:
        raise ValueError("Social account not found.")

    provider = get_provider(Platform(account["platform"]))
    result = await provider.analytics(
        await _access_token_for(account),
        account["external_account_id"],
        start,
        end,
    )
    return {
        "platform": account["platform"],
        "account_id": account_id,
        "result": result,
    }


async def publish_batch(
    user_id: str,
    commands: list[PublishCommand],
) -> dict[str, Any]:
    """Publish independently; one provider failure never erases successes."""
    results: list[dict[str, Any]] = []

    for command in commands:
        try:
            result = await publish_now(user_id, command)
            results.append(
                {
                    "account_id": command.account_id,
                    **result,
                    "ok": True,
                }
            )
        except Exception as exc:
            results.append(
                {
                    "account_id": command.account_id,
                    "ok": False,
                    "error": str(exc)[:2000],
                }
            )

    return {
        "results": results,
        "succeeded": sum(1 for item in results if item["ok"]),
        "failed": sum(1 for item in results if not item["ok"]),
    }


async def sync_all_accounts() -> dict[str, Any]:
    """Synchronize active social accounts without crossing user boundaries."""
    if settings.is_persistent:
        assert AsyncSessionLocal is not None
        async with AsyncSessionLocal() as session:
            db_result = await session.execute(
                text(
                    """
                    SELECT id::text AS id, user_id
                    FROM pamasmma_social_accounts
                    WHERE status = 'active'
                    ORDER BY created_at
                    LIMIT :limit
                    """
                ),
                {"limit": settings.social_sync_batch_size},
            )
            account_rows = db_result.mappings().all()
            accounts = [dict(row) for row in account_rows]
    else:
        accounts = [
            {
                "id": str(account["id"]),
                "user_id": account["user_id"],
            }
            for account in memory_store.social_accounts
            if account.get("status", "active") == "active"
        ][: settings.social_sync_batch_size]

    results: list[dict[str, Any]] = []
    for account in accounts:
        try:
            sync_result = await sync_engagement(
                account["user_id"],
                account["id"],
            )
            results.append(
                {
                    "account_id": account["id"],
                    "count": sync_result["count"],
                    "ok": True,
                }
            )
        except Exception as exc:
            results.append(
                {
                    "account_id": account["id"],
                    "ok": False,
                    "error": str(exc)[:1000],
                }
            )

    return {
        "accounts": len(accounts),
        "succeeded": sum(1 for item in results if item["ok"]),
        "failed": sum(1 for item in results if not item["ok"]),
        "results": results,
    }
