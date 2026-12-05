"""Application-wide logging configuration."""

from __future__ import annotations

import logging
import sys

from app.core.config import settings

_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def configure_logging() -> None:
    """Configure the root logger once, using the level from settings."""
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    # Avoid adding duplicate handlers if called more than once (e.g. reloads).
    if any(
        isinstance(handler, logging.StreamHandler)
        and getattr(handler, "_calendar_sync_handler", False)
        for handler in root.handlers
    ):
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    handler._calendar_sync_handler = True  # type: ignore[attr-defined]
    root.addHandler(handler)

    # Tame overly chatty third-party loggers.
    for noisy in ("uvicorn.access", "googleapiclient.discovery_cache"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
