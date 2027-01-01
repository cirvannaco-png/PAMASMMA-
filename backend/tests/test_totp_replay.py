"""TOTP replay claims must cover the full accepted verification window."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import redis_client


@pytest.mark.asyncio
async def test_totp_replay_claim_covers_three_validated_steps(monkeypatch):
    claim = AsyncMock(return_value="claimed")
    monkeypatch.setattr(
        redis_client,
        "settings",
        SimpleNamespace(is_persistent=True, totp_interval=30),
    )
    monkeypatch.setattr(redis_client.state, "claim", claim)

    assert await redis_client.mark_totp_used("founder", "123456") is True

    claim.assert_awaited_once_with("totp_used", "founder:123456", "used", 90)


@pytest.mark.asyncio
async def test_totp_replay_claim_denies_already_seen_code(monkeypatch):
    claim = AsyncMock(return_value="running")
    monkeypatch.setattr(
        redis_client,
        "settings",
        SimpleNamespace(is_persistent=True, totp_interval=30),
    )
    monkeypatch.setattr(redis_client.state, "claim", claim)

    assert await redis_client.mark_totp_used("founder", "123456") is False
