from unittest.mock import AsyncMock, patch

import pytest
from starlette.requests import Request
from starlette.responses import Response

from app.middleware.rate_limit import RateLimitMiddleware


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/health", "/health/ready"])
async def test_health_endpoints_bypass_rate_limiting(path: str) -> None:
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [],
        "client": ("10.0.0.1", 1234),
        "server": ("test", 80),
        "scheme": "http",
    }
    request = Request(scope)
    call_next = AsyncMock(return_value=Response(status_code=200))
    middleware = RateLimitMiddleware(app=lambda *_args, **_kwargs: None)

    with patch("app.middleware.rate_limit.check_rate_limit", new_callable=AsyncMock) as limiter:
        response = await middleware.dispatch(request, call_next)

    assert response.status_code == 200
    limiter.assert_not_awaited()
    call_next.assert_awaited_once_with(request)
