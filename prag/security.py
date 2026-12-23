"""Password hashing, token generation and rate limiting (standard library only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import math
import secrets
import threading
import time
from collections import deque

from .errors import RateLimited

_N, _R, _P = 2**15, 8, 1  # scrypt cost: ~32 MB and tens of milliseconds per hash
MIN_PASSWORD_LENGTH = 10


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return "$".join(["scrypt", str(_N), str(_R), str(_P), _b64(salt), _b64(_scrypt(password, salt, _N, _R, _P))])


def verify_password(password: str, stored: str | None) -> bool:
    """Always does the hashing work, so a missing account takes as long as a wrong password."""
    _, n, r, p, salt, digest = (stored or _DUMMY).split("$")
    actual = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, base64.b64decode(digest)) and stored is not None


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


_DUMMY = hash_password(secrets.token_urlsafe(16))


def new_token(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    """Tokens are 256-bit random values, so a fast hash is enough (unlike passwords)."""
    return hashlib.sha256(token.encode()).hexdigest()


class RateLimiter:
    """Sliding window, per process. Behind several workers each one keeps its own count."""

    def __init__(self, limit: int, window_seconds: float):
        self.limit, self.window = limit, window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, message: str = "Too many requests") -> None:
        """Count one attempt; raise RateLimited if the key is over its limit. limit <= 0 disables."""
        if self.limit <= 0:
            return
        t = time.monotonic()
        with self._lock:
            if len(self._hits) > 10_000:  # forget idle keys so the table can't grow without bound
                self._hits = {k: d for k, d in self._hits.items() if d and t - d[-1] < self.window}
            hits = self._hits.setdefault(key, deque())
            while hits and t - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                wait = max(1, math.ceil(self.window - (t - hits[0])))
                raise RateLimited(f"{message}. Try again in {wait}s.", wait)
            hits.append(t)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)
