"""Errors that map directly to an HTTP response. Messages are shown to the user."""
from __future__ import annotations


class AppError(Exception):
    status = 400


class Forbidden(AppError):
    status = 403


class NotFound(AppError):
    status = 404


class Conflict(AppError):
    status = 409


class Invalid(AppError):
    status = 422


class RateLimited(AppError):
    status = 429

    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


class SetupError(ValueError):
    """A setting is missing. The message is shown to visitors, so it names settings but never their values."""
