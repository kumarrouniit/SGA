import json
from collections import deque

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class LinkAuditBodyLimitMiddleware:
    """Bound JSON buffering for the link-audit endpoint only."""

    def __init__(
        self,
        app: ASGIApp,
        max_bytes: int,
        path: str = "/api/v1/seo/link-audit",
        label: str = "Link-audit",
        methods: tuple[str, ...] = ("POST",),
        path_prefix: str | None = None,
        limit_label: str = "10 MB",
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.path = path
        self.label = label
        self.methods = methods
        self.path_prefix = path_prefix
        self.limit_label = limit_label

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if (
            scope["type"] != "http"
            or (
                scope.get("path") != self.path
                and not (
                    self.path_prefix is not None
                    and scope.get("path", "").startswith(self.path_prefix)
                )
            )
            or scope.get("method") not in self.methods
        ):
            await self.app(scope, receive, send)
            return

        content_length = next(
            (
                value
                for key, value in scope.get("headers", [])
                if key.lower() == b"content-length"
            ),
            None,
        )
        if content_length is not None:
            try:
                if int(content_length) > self.max_bytes:
                    await self._too_large(send)
                    return
            except ValueError:
                await self._too_large(send)
                return

        messages: deque[Message] = deque()
        received_bytes = 0
        body_buffer = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body = message.get("body", b"")
            received_bytes += len(body)
            if received_bytes > self.max_bytes:
                await self._too_large(send)
                return
            body_buffer.extend(body)
            messages.append(message)
            if not message.get("more_body", False):
                break
        if _has_excessive_json_nesting(body_buffer, maximum_depth=32):
            await self._invalid_nesting(send)
            return

        async def replay() -> Message:
            if messages:
                return messages.popleft()
            return await receive()

        await self.app(scope, replay, send)

    async def _too_large(self, send: Send) -> None:
        body = json.dumps(
            {
                "detail": (
                    f"{self.label} request body exceeds the {self.limit_label} limit"
                )
            }
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def _invalid_nesting(self, send: Send) -> None:
        body = json.dumps(
            {"detail": "JSON request nesting exceeds the 32-level limit"}
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 400,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def _has_excessive_json_nesting(data: bytes | bytearray, maximum_depth: int) -> bool:
    depth = 0
    in_string = False
    escaped = False
    for byte in data:
        if in_string:
            if escaped:
                escaped = False
            elif byte == ord("\\"):
                escaped = True
            elif byte == ord('"'):
                in_string = False
        elif byte == ord('"'):
            in_string = True
        elif byte in (ord("{"), ord("[")):
            depth += 1
            if depth > maximum_depth:
                return True
        elif byte in (ord("}"), ord("]")):
            depth = max(0, depth - 1)
    return False
