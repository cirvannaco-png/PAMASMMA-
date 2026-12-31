"""Shared keep-alive HTTP transport for model providers."""
import httpx

_client: httpx.AsyncClient | None = None


def get_provider_http_client() -> httpx.AsyncClient:
    """Reuse pooled TLS connections across inference requests."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=60.0,
            limits=httpx.Limits(
                max_connections=20,
                max_keepalive_connections=10,
                keepalive_expiry=30.0,
            ),
            http2=True,
        )
    return _client


async def close_provider_http_client() -> None:
    """Release pooled connections during application shutdown."""
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None
