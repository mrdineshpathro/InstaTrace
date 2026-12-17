"""Token authentication for the dashboard.

Localhost access stays frictionless.  As soon as the server is bound to a
non-loopback interface a token is required (generated and printed by the
launcher if the user did not set one).  Tokens can be supplied through:

* ``Authorization: Bearer <token>`` for scripts,
* ``X-InstaTrace-Token: <token>`` for simple curl usage,
* the login form, which sets a signed HttpOnly session cookie.
"""

from __future__ import annotations

import hashlib
import hmac
from urllib.parse import quote

from fastapi import Request, WebSocket
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

COOKIE_NAME = "instatrace_session"
COOKIE_MAX_AGE = 60 * 60 * 12
PUBLIC_PATHS = {
    "/login",
    "/logout",
    "/favicon.ico",
    "/favicon.svg",
    "/healthz",
    "/api/auth/status",
}


def session_value(token: str) -> str:
    """Derive a stable session cookie from the access token."""
    return hmac.new(token.encode("utf-8"), b"instatrace-session-v2", hashlib.sha256).hexdigest()


def tokens_match(candidate: str, token: str) -> bool:
    if not candidate or not token:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), token.encode("utf-8"))


def request_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    header_token = request.headers.get("x-instatrace-token", "").strip()
    if header_token:
        return header_token
    return request.query_params.get("token", "").strip()


def is_authenticated(request: Request, token: str) -> bool:
    if not token:
        return True
    candidate = request_token(request)
    if tokens_match(candidate, token):
        return True
    cookie = request.cookies.get(COOKIE_NAME, "")
    return bool(cookie) and hmac.compare_digest(cookie, session_value(token))


def websocket_authenticated(websocket: WebSocket, token: str) -> bool:
    if not token:
        return True
    candidate = websocket.query_params.get("token", "").strip()
    if tokens_match(candidate, token):
        return True
    header = websocket.headers.get("authorization", "")
    if header.lower().startswith("bearer ") and tokens_match(header[7:].strip(), token):
        return True
    cookie = websocket.cookies.get(COOKIE_NAME, "")
    return bool(cookie) and hmac.compare_digest(cookie, session_value(token))


class AuthMiddleware(BaseHTTPMiddleware):
    """Protect the dashboard and API when a token is configured."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        token = str(getattr(request.app.state, "web_token", "") or "")
        path = request.url.path
        if not token or path in PUBLIC_PATHS or path.startswith("/static/"):
            return await call_next(request)
        if is_authenticated(request, token):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse(
                {"detail": "Authentication required", "auth_required": True},
                status_code=401,
            )
        target = quote(request.url.path + (f"?{request.url.query}" if request.url.query else ""), safe="")
        return RedirectResponse(f"/login?next={target}", status_code=303)


def check_login(token: str, supplied: str) -> bool:
    if not token:
        return False
    return hmac.compare_digest(token.encode("utf-8"), (supplied or "").encode("utf-8"))


__all__ = [
    "AuthMiddleware",
    "COOKIE_MAX_AGE",
    "COOKIE_NAME",
    "PUBLIC_PATHS",
    "check_login",
    "is_authenticated",
    "request_token",
    "session_value",
    "tokens_match",
    "websocket_authenticated",
]
