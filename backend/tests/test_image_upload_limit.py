import pytest

from app.middleware.image_upload_limit import ImageUploadLimitMiddleware


@pytest.mark.asyncio
async def test_image_upload_limiter_rejects_oversized_stream_before_app_parsing():
    app_called = False
    messages = []

    async def app(scope, receive, send):
        nonlocal app_called
        app_called = True
        while True:
            message = await receive()
            if message["type"] == "http.request" and not message.get("more_body"):
                break

    chunks = iter([
        {"type": "http.request", "body": b"123456", "more_body": True},
        {"type": "http.request", "body": b"78901", "more_body": False},
    ])

    async def receive():
        return next(chunks)

    async def send(message):
        messages.append(message)

    middleware = ImageUploadLimitMiddleware(app, max_bytes=10)
    await middleware(
        {"type": "http", "method": "POST", "path": "/api/v1/image-studio/assets", "headers": []},
        receive,
        send,
    )

    assert not app_called
    assert messages[0]["status"] == 413


@pytest.mark.asyncio
async def test_image_upload_limiter_rejects_content_length_before_app():
    app_called = False
    messages = []

    async def app(scope, receive, send):
        nonlocal app_called
        app_called = True

    async def receive():
        raise AssertionError("body must not be read after content-length rejection")

    async def send(message):
        messages.append(message)

    middleware = ImageUploadLimitMiddleware(app, max_bytes=10)
    await middleware(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/image-studio/assets",
            "headers": [(b"content-length", b"11")],
        },
        receive,
        send,
    )

    assert not app_called
    assert messages[0]["status"] == 413


@pytest.mark.asyncio
async def test_device_render_upload_uses_its_own_bounded_body_limit():
    app_called = False
    messages = []

    async def app(scope, receive, send):
        nonlocal app_called
        app_called = True

    chunks = iter([
        {"type": "http.request", "body": b"123456", "more_body": True},
        {"type": "http.request", "body": b"78901", "more_body": False},
    ])

    async def receive():
        return next(chunks)

    async def send(message):
        messages.append(message)

    middleware = ImageUploadLimitMiddleware(app, max_bytes=5, asset_render_max_bytes=10)
    await middleware(
        {"type": "http", "method": "POST", "path": "/api/v1/asset-memory/upload-render", "headers": []},
        receive,
        send,
    )

    assert not app_called
    assert messages[0]["status"] == 413
