"""Regression coverage for durable rate-limit window semantics."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.requests import Request

from app import postgres_state
from app.middleware.rate_limit import get_client_ip


@pytest.mark.asyncio
async def test_increment_window_preserves_expiry_until_window_rolls_over(monkeypatch):
    connection = SimpleNamespace(scalar=AsyncMock(return_value="2"))

    class Engine:
        class Transaction:
            async def __aenter__(self):
                return connection

            async def __aexit__(self, *_args):
                return None

        def begin(self):
            return self.Transaction()

    monkeypatch.setattr(postgres_state, "_engine", lambda: Engine())

    assert await postgres_state.increment_window("rate_limit", "client", 60) == 2

    statement = str(connection.scalar.await_args.args[0])
    assert "expires_at = CASE" in statement
    assert "ELSE pamasmma_runtime_state.expires_at" in statement
    assert "pamasmma_runtime_state.expires_at <= now()" in statement


@pytest.mark.parametrize(
    ("forwarded", "peer", "expected"),
    [
        ("198.51.100.10, 203.0.113.7", "10.0.0.2", "203.0.113.7"),
        (None, "198.51.100.10", "198.51.100.10"),
        (" , ", "10.0.0.2", "10.0.0.2"),
    ],
)
def test_rate_limit_client_ip_resolution_is_consistent(forwarded, peer, expected):
    headers = [] if forwarded is None else [(b"x-forwarded-for", forwarded.encode())]
    request = Request({
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/status",
        "headers": headers,
        "client": (peer, 1234),
        "server": ("test", 80),
        "scheme": "http",
    })

    assert get_client_ip(request) == expected
