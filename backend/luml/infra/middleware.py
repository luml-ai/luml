from collections.abc import Awaitable, Callable

from sqlalchemy.exc import (
    DBAPIError,
    TimeoutError as PoolTimeoutError,
)
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none';"
        return response


class CrossOriginBlockMiddleware:
    """Refuse CORS for a path prefix, whatever the app-wide CORS policy says.

    Must wrap CORSMiddleware so it can answer preflights first and strip the
    allow headers CORSMiddleware adds to regular responses.
    """

    def __init__(self, app: ASGIApp, path_prefix: str) -> None:
        self.app = app
        self.path_prefix = path_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(self.path_prefix):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        if (
            scope["method"] == "OPTIONS"
            and "origin" in headers
            and "access-control-request-method" in headers
        ):
            response = PlainTextResponse(
                "Cross-origin requests are not allowed", status_code=403
            )
            await response(scope, receive, send)
            return

        async def send_without_cors_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    (name, value)
                    for name, value in message["headers"]
                    if not name.lower().startswith(b"access-control-")
                ]
            await send(message)

        await self.app(scope, receive, send_without_cors_headers)


class RequestBodyLimitMiddleware:
    detail = "The request body is too large"

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdecimal() and int(declared) > self.max_bytes:
            response = JSONResponse({"detail": self.detail}, status_code=413)
            await response(scope, receive, send)
            return
        received = 0

        async def receive_within_limit() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_bytes:
                raise HTTPException(413, self.detail)
            return message

        await self.app(scope, receive_within_limit, send)


class DatabaseErrorMiddleware:
    query_canceled = "57014"

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        response_started = False

        async def send_tracking_start(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_tracking_start)
        except (PoolTimeoutError, DBAPIError) as error:
            response = self._response(error)
            if response is None or response_started:
                raise
            await response(scope, receive, send)

    def _response(self, error: PoolTimeoutError | DBAPIError) -> JSONResponse | None:
        if isinstance(error, PoolTimeoutError):
            return JSONResponse({"detail": "The server is busy"}, status_code=503)
        if getattr(error.orig, "sqlstate", None) == self.query_canceled:
            return JSONResponse(
                {"detail": "The request took too long"}, status_code=504
            )
        return None


class CookieCSRFMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, allowed_origins: list[str]) -> None:
        super().__init__(app)
        self.allowed_origins = set(allowed_origins) - {"*", "null"}

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        uses_session_cookie = bool(
            request.cookies.get("access_token") or request.cookies.get("refresh_token")
        )
        # refresh and logout use cookies even when an authorization header is present
        uses_cookie_auth = uses_session_cookie and (
            not request.headers.get("Authorization")
            or request.scope["path"] in {"/v1/auth/refresh", "/v1/auth/logout"}
        )
        if request.method not in {"GET", "HEAD", "OPTIONS"} and uses_cookie_auth:
            origin = request.headers.get("Origin")
            same_origin = f"{request.url.scheme}://{request.url.netloc}"
            if origin != same_origin and origin not in self.allowed_origins:
                return JSONResponse(
                    {"detail": "CSRF origin check failed"}, status_code=403
                )
        return await call_next(request)
