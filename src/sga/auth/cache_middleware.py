from starlette.types import ASGIApp, Message, Receive, Scope, Send


class AuthNoStoreMiddleware:
    """Prevent caching of authentication and account-administration responses."""

    _PATH_PREFIXES = (
        "/api/v1/auth/",
        "/api/v1/admin/",
        "/api/v1/audit-runs",
        "/api/v1/properties",
        "/api/v1/modules",
    "/api/v1/data-sources",
    )

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        path = scope.get("path", "")
        if scope.get("type") != "http" or not any(
            path.startswith(prefix) for prefix in self._PATH_PREFIXES
        ):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"cache-control"
                ]
                headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_no_store)
