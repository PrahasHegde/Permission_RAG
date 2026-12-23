"""ASGI middleware: security headers, cross-site write protection, request size limit.

Plain ASGI rather than BaseHTTPMiddleware, which buffers and gets in the way of streaming.
"""
from __future__ import annotations

import json
from urllib.parse import urlsplit

_CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
_HEADERS = {
    b"x-content-type-options": b"nosniff",
    b"x-frame-options": b"DENY",
    b"referrer-policy": b"no-referrer",
    b"cache-control": b"no-store",  # responses are per-user; static assets set their own below
}
_JSON_BODY_LIMIT = 4 * 1024 * 1024


class SecurityMiddleware:
    def __init__(self, app, get_settings):
        self.app = app
        self.get_settings = get_settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        path = scope["path"]

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message["headers"]}
                extra = dict(_HEADERS)
                if path.startswith("/assets/"):
                    extra[b"cache-control"] = b"public, max-age=31536000, s-maxage=31536000, immutable"  # file names contain a content hash
                if path not in ("/docs", "/redoc"):  # these pages load their scripts from a CDN
                    extra[b"content-security-policy"] = _CSP.encode()
                message = {**message, "headers": [*message["headers"], *((k, v) for k, v in extra.items() if k not in present)]}
            await send(message)

        if scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            settings = self.get_settings()
            origin = headers.get(b"origin", b"").decode("latin-1")
            host = headers.get(b"host", b"").decode("latin-1")
            hosts = {host}
            if settings.serverless:  # set by Vercel, in case Host is an internal name
                hosts.add(headers.get(b"x-forwarded-host", b"").decode("latin-1"))
            if origin and urlsplit(origin).netloc not in hosts and origin not in settings.allowed_origins:
                return await _reject(send_with_headers, 403, "cross-site request refused")
            limit = settings.max_upload_mb * 1024 * 1024 + 65536 if path == "/documents/upload" else _JSON_BODY_LIMIT
            length = headers.get(b"content-length", b"")
            if not length.isdigit() and b"transfer-encoding" in headers:
                return await _reject(send_with_headers, 411, "Content-Length is required")
            if length.isdigit() and int(length) > limit:
                return await _reject(send_with_headers, 413, f"request is too large (limit {limit // (1024 * 1024)} MB)")
        await self.app(scope, receive, send_with_headers)


async def _reject(send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
