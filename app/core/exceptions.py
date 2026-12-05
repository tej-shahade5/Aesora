"""Domain-level exceptions mapped to HTTP responses at the edge."""

from __future__ import annotations

from typing import Any, Optional


class AppError(Exception):
    """Base class for expected, user-facing application errors."""

    status_code: int = 500

    def __init__(
        self,
        detail: str,
        *,
        status_code: Optional[int] = None,
        extra: Optional[dict[str, Any]] = None,
    ):
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code
        self.extra = extra or {}


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class SyncError(AppError):
    """Raised when the upstream Google Calendar call fails."""

    status_code = 502


class ServiceUnavailableError(AppError):
    status_code = 503
