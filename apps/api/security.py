"""Who may talk to the server.

Without DHRUV_ACCESS_TOKEN, only this machine. With it, any device that signs
in. Requests that another website makes through the user's browser are refused.
"""

from __future__ import annotations

import hashlib
import hmac
from http.cookies import SimpleCookie
from ipaddress import ip_address
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, RedirectResponse

COOKIE = "dhruv_session"
PUBLIC = (
    "/login", "/api/login", "/healthz", "/static/app.css", "/static/js/login.js", "/static/fonts/",
    "/api/google/callback",  # comes from Google without our cookie; checks its own one-time code
)

SECURITY_HEADERS = {
    # No remote images or scripts: a reply can't leak data by embedding a URL.
    "content-security-policy": (
        "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}


def session_value(token: str) -> str:
    """What the cookie holds, so the token itself is not stored in the browser."""
    return hmac.new(token.encode(), b"dhruv-session-v1", hashlib.sha256).hexdigest()


def token_matches(given: str, token: str) -> bool:
    return hmac.compare_digest(given.encode(), token.encode())


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def opened_at_localhost(scope) -> bool:
    return _is_loopback(urlsplit(f"//{Headers(scope=scope).get('host', '')}").hostname or "")


def is_local(scope) -> bool:
    """The request comes from this machine. The Host check stops DNS rebinding."""
    return opened_at_localhost(scope) and _is_loopback((scope.get("client") or ("", 0))[0])


def set_session(response, request, token: str) -> None:
    forwarded = request.headers.get("x-forwarded-proto", "")
    response.set_cookie(
        COOKIE,
        session_value(token),
        max_age=90 * 24 * 3600,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https" or forwarded == "https",
    )


class AccessMiddleware:
    def __init__(self, app, settings):
        self.app = app
        self._settings = settings

    @property
    def token(self) -> str:
        return self._settings.dhruv_access_token  # can change while running

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        headers = Headers(scope=scope)
        reason = self._refusal(scope, headers)
        if reason is None:
            return await self.app(scope, receive, self._with_headers(send))
        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 4401})
        if reason == "Sign in first" and "text/html" in headers.get("accept", ""):
            response = RedirectResponse("/login", status_code=303)
        else:
            response = JSONResponse({"detail": reason}, status_code=401 if reason == "Sign in first" else 403)
        await response(scope, receive, self._with_headers(send))

    def _refusal(self, scope, headers: Headers) -> str | None:
        origin = headers.get("origin")
        if origin and urlsplit(origin).netloc != headers.get("host"):
            return "Requests from other websites are not allowed"
        if scope["path"] == "/healthz":
            return None
        if not self.token:
            if is_local(scope):
                return None
            return "Set DHRUV_ACCESS_TOKEN to use Dhruv from another device"
        if any(scope["path"] == p or (p.endswith("/") and scope["path"].startswith(p)) for p in PUBLIC):
            return None
        scheme, _, bearer = headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and token_matches(bearer, self.token):
            return None
        cookie = SimpleCookie(headers.get("cookie", "")).get(COOKIE)
        if cookie and token_matches(cookie.value, session_value(self.token)):
            return None
        return "Sign in first"

    @staticmethod
    def _with_headers(send):
        async def wrapped(message):
            if message["type"] == "http.response.start":
                extra = [(k.encode(), v.encode()) for k, v in SECURITY_HEADERS.items()]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        return wrapped
