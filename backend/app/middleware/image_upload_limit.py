"""Bound image and device-render bodies before Starlette parses multipart uploads."""
from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class ImageUploadLimitMiddleware:
    """Reject oversized image and browser-render bodies before multipart parsing."""

    def __init__(self, app: ASGIApp, max_bytes: int, asset_render_max_bytes: int = 64 * 1024 * 1024) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.asset_render_max_bytes = asset_render_max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path", ""))
        if path.endswith("/image-studio/assets"):
            max_bytes = self.max_bytes
        elif path.endswith("/asset-memory/upload-render"):
            max_bytes = self.asset_render_max_bytes
        else:
            await self.app(scope, receive, send)
            return

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        content_length = headers.get(b"content-length")
        if content_length:
            try:
                if int(content_length) > max_bytes:
                    await self._reject(send)
                    return
            except ValueError:
                await self._reject(send)
                return

        # Buffer only the bounded request body before calling the downstream
        # ASGI app. This ensures multipart parsing never starts for an
        # oversized chunked request without a Content-Length header.
        messages: list[Message] = []
        received = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                messages.append(message)
                break
            if message["type"] != "http.request":
                continue
            received += len(message.get("body", b""))
            if received > max_bytes:
                await self._reject(send)
                return
            messages.append(message)
            if not message.get("more_body", False):
                break

        index = 0

        async def replay_receive() -> Message:
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return {"type": "http.request", "body": b"", "more_body": False}

        await self.app(scope, replay_receive, send)

    @staticmethod
    async def _reject(send: Send) -> None:
        body = b"Upload request exceeds the allowed request-body size."
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"text/plain; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
            ],
        })
        await send({"type": "http.response.body", "body": body, "more_body": False})
