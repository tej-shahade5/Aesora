"""Background scheduler that drives periodic Google -> DB synchronisation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import session_scope
from app.services.sync_service import sync_service

logger = get_logger(__name__)

_scheduler: Optional[AsyncIOScheduler] = None


async def _sync_job() -> None:
    try:
        async with session_scope() as session:
            retried = await sync_service.retry_failed(session)
            if retried.get("retried"):
                logger.info("Retry pass: %s", retried)
        async with session_scope() as session:
            stats = await sync_service.sync_once(session)
            if stats.get("status") == "ok":
                logger.info(
                    "Sync run: created=%s updated=%s cancelled=%s skipped=%s",
                    stats.get("created"),
                    stats.get("updated"),
                    stats.get("cancelled"),
                    stats.get("skipped"),
                )
            elif stats.get("status") == "skipped":
                logger.debug("Sync skipped: %s", stats.get("reason"))
    except Exception:  # pragma: no cover - defensive background guard
        logger.exception("Background synchronisation failed")


def start_scheduler() -> Optional[AsyncIOScheduler]:
    global _scheduler
    if not settings.sync_enabled or _scheduler is not None:
        return _scheduler

    _scheduler = AsyncIOScheduler(timezone="UTC")
    _scheduler.add_job(
        _sync_job,
        trigger="interval",
        seconds=settings.sync_poll_interval_seconds,
        id="google-calendar-sync",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc),
    )
    _scheduler.start()
    logger.info(
        "Background sync started (interval=%ss)", settings.sync_poll_interval_seconds
    )
    return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("Background sync stopped")
