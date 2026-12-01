import json
import logging
import secrets
from collections.abc import Iterator
from typing import Mapping

from fastapi import APIRouter, Depends, Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from studio.db import connect
from studio.errors import StudioError

log = logging.getLogger(__name__)

SESSION_COOKIE = "studio_session"

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class Unauthorized(StudioError):
    code, status = "unauthorized", 401


class BadToken(StudioError):
    code, status = "bad_token", 403


class BadHost(StudioError):
    code, status = "bad_host", 400


class BadOrigin(StudioError):
    code, status = "bad_origin", 403


def check_host(host: str | None, port: int) -> bool:
    """True only for the exact loopback names with our port (defeats DNS rebinding)."""
    if host is None:
        return False
    return host.lower() in (f"127.0.0.1:{port}", f"localhost:{port}")


def check_origin(origin: str | None, port: int) -> bool:
    """True for an absent Origin or one of our own loopback origins.

    Absent is allowed here (non-browser clients and same-origin GETs); the
    WebSocket handler separately refuses a missing Origin.
    """
    if origin is None:
        return True
    return origin.lower() in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")


def session_valid(cookies: Mapping[str, str], expected: str) -> bool:
    got = cookies.get(SESSION_COOKIE)
    if not got:
        return False
    return secrets.compare_digest(got.encode(), expected.encode())


def require_session(request: Request) -> None:
    if not session_valid(request.cookies, request.app.state.session_value):
        raise Unauthorized("Missing or invalid session")


def api_router(prefix: str) -> APIRouter:
    return APIRouter(prefix=prefix, dependencies=[Depends(require_session)])


def get_conn(request: Request) -> Iterator:
    conn = connect(request.app.state.paths.db_file)
    try:
        yield conn
    finally:
        conn.close()


class _AsciiJSONResponse(JSONResponse):
    """Error details echo client strings, and a lone surrogate there can't be encoded as UTF-8."""

    def render(self, content) -> bytes:
        return json.dumps(content).encode("ascii")


def error_response(status: int, code: str, message: str, detail=None) -> JSONResponse:
    return _AsciiJSONResponse({"code": code, "message": message, "detail": detail}, status_code=status)


class SecurityMiddleware:
    """Host and Origin checks plus pinned response headers, for HTTP scope only.

    WebSocket upgrades are not covered here; the /ws handler repeats the checks.
    """

    def __init__(self, app: ASGIApp, port: int):
        self.app = app
        self.port = port

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                names = {k.lower() for k, _ in headers}
                if b"content-security-policy" not in names:
                    headers.append((b"content-security-policy", CSP.encode()))
                if b"x-content-type-options" not in names:
                    headers.append((b"x-content-type-options", b"nosniff"))
                if b"referrer-policy" not in names:
                    headers.append((b"referrer-policy", b"no-referrer"))
                message = {**message, "headers": headers}
            await send(message)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        refusal = None
        if not check_host(headers.get("host"), self.port):
            refusal = error_response(400, "bad_host", "Host not allowed")
        elif scope["method"] not in _SAFE_METHODS and not check_origin(headers.get("origin"), self.port):
            refusal = error_response(403, "bad_origin", "Cross-origin request refused")
        if refusal is not None:
            await refusal(scope, receive, send_with_headers)
            return

        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send_with_headers(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            log.exception("Unhandled error serving %s", scope.get("path"))
            if started:
                raise
            await error_response(500, "internal_error", "Internal server error")(
                scope, receive, send_with_headers
            )
