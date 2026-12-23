"""Keeps the visitors of a public demo apart.

Everyone who opens the demo as "alice" shares one account, so without this they would read
each other's questions. Every browser gets a random ID; conversations, access requests and
audit entries are stored with it and only shown to it. Outside a public demo the ID is "".
"""
from __future__ import annotations

import re
import secrets
from contextvars import ContextVar
from http.cookies import CookieError, SimpleCookie

from .security import token_hash

COOKIE = "prag_visitor"
_current: ContextVar[str] = ContextVar("visitor", default="")


def current_visitor() -> str:
    return _current.get()


class VisitorMiddleware:
    """Also refuses every write that isn't needed to try the demo."""

    _ALLOWED = re.compile(r"/(chat|query|demo/login|auth/logout|access-requests|conversations(/\w+(/share)?)?|messages/\w+/feedback)")

    def __init__(self, app, secure: bool):
        self.app, self.secure = app, secure

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["method"] not in ("GET", "HEAD", "OPTIONS") and not self._ALLOWED.fullmatch(scope["path"]):
            body = b'{"detail":"This is a public demo, so changes are switched off."}'
            await send({"type": "http.response.start", "status": 403, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            return await send({"type": "http.response.body", "body": body})

        token = _cookie(scope)
        new = None if token else secrets.token_urlsafe(24)

        async def send_with_cookie(message):
            if new and message["type"] == "http.response.start" and not scope["path"].startswith("/assets/"):
                cookie = f"{COOKIE}={new}; Path=/; Max-Age=604800; HttpOnly; SameSite=Strict" + ("; Secure" if self.secure else "")
                message = {**message, "headers": [*message["headers"], (b"set-cookie", cookie.encode())]}
            await send(message)

        reset = _current.set(token_hash(token or new)[:32])
        try:
            await self.app(scope, receive, send_with_cookie)
        finally:
            _current.reset(reset)


def _cookie(scope) -> str | None:
    raw = dict(scope["headers"]).get(b"cookie", b"").decode("latin-1")
    try:
        found = SimpleCookie(raw).get(COOKIE)
    except CookieError:
        return None
    return found.value if found and 20 <= len(found.value) <= 64 else None
