"""Google Calendar -> PostgreSQL synchronisation.

Changes made directly in Google are pulled either incrementally (using the
stored ``syncToken``) or with a bounded full window when no token is available.
Recurring *instances* are skipped so that a series is represented by exactly one
master row; cancellations are applied as soft deletes.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.models.enums import EventStatus, SyncStatus
from app.models.event import Event
from app.services import oauth
from app.services.google_calendar import GoogleCalendarError, GoogleCalendarService
from app.services.mapper import event_to_google_body, google_to_event_fields

logger = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SyncService:
    """Coordinates pulling remote changes and retrying failed pushes."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    # -- public ----------------------------------------------------------
    async def sync_once(
        self, session: AsyncSession, account_email: Optional[str] = None
    ) -> dict:
        if self._lock.locked():
            return {"status": "skipped", "reason": "already running"}

        async with self._lock:
            if not await oauth.has_credentials(session, account_email):
                return {"status": "skipped", "reason": "no credentials"}

            token_row = await oauth.get_token_row(session, account_email)
            credentials = await oauth.get_credentials(session, account_email)
            service = GoogleCalendarService(credentials)

            sync_token = token_row.sync_token if token_row else None
            try:
                stats = await self._pull(session, service, sync_token)
            except GoogleCalendarError as exc:
                if exc.status_code == 410:
                    logger.warning("syncToken invalidated; performing full resync")
                    if token_row is not None:
                        token_row.sync_token = None
                        await session.commit()
                    stats = await self._pull(session, service, None)
                else:
                    raise

            if token_row is not None and stats.get("next_sync_token"):
                token_row.sync_token = stats["next_sync_token"]
                await session.commit()

            stats.pop("next_sync_token", None)
            return {"status": "ok", **stats}

    async def retry_failed(self, session: AsyncSession) -> dict:
        """Best-effort push of local events whose last sync failed."""
        result = await session.execute(
            select(Event).where(Event.sync_status == SyncStatus.FAILED)
        )
        events = result.scalars().all()
        if not events:
            return {"retried": 0, "recovered": 0}

        try:
            credentials = await oauth.get_credentials(session)
        except oauth.OAuthCredentialsMissingError:
            return {"retried": 0, "recovered": 0, "reason": "no credentials"}

        service = GoogleCalendarService(credentials)
        recovered = 0
        for event in events:
            if event.status == EventStatus.CANCELLED:
                continue
            try:
                await self._push_event(service, event)
                recovered += 1
            except GoogleCalendarError as exc:
                logger.warning("Retry failed for event %s: %s", event.id, exc)

        if recovered:
            await session.commit()
        else:
            await session.rollback()
        return {"retried": len(events), "recovered": recovered}

    # -- internals -------------------------------------------------------
    async def _push_event(self, service: GoogleCalendarService, event: Event) -> None:
        body = event_to_google_body(event)
        if event.google_event_id:
            try:
                result = await service.update_event(event.google_event_id, body)
            except GoogleCalendarError as exc:
                if exc.status_code != 404:
                    raise
                body["id"] = event.google_event_id
                result = await service.create_event(body)
        else:
            from app.services.event_service import generate_google_event_id

            event.google_event_id = generate_google_event_id()
            body["id"] = event.google_event_id
            result = await service.create_event(body)

        fields = google_to_event_fields(result, existing=event)
        for key, value in fields.items():
            setattr(event, key, value)
        event.sync_status = SyncStatus.SYNCED
        event.last_synced_at = _now()

    async def _pull(
        self,
        session: AsyncSession,
        service: GoogleCalendarService,
        sync_token: Optional[str],
    ) -> dict:
        time_min = None
        if not sync_token:
            since = _now() - timedelta(minutes=settings.sync_lookback_minutes)
            time_min = since.isoformat()

        stats = {"created": 0, "updated": 0, "cancelled": 0, "skipped": 0}
        page_token: Optional[str] = None
        next_sync_token: Optional[str] = None

        while True:
            response = await service.list_events(
                sync_token=sync_token,
                time_min=time_min,
                page_token=page_token,
            )
            for item in response.get("items", []):
                await self._apply_item(session, item, stats)

            page_token = response.get("nextPageToken")
            if not page_token:
                next_sync_token = response.get("nextSyncToken")
                break

        await session.commit()
        stats["next_sync_token"] = next_sync_token
        return stats

    async def _find_by_google_id(
        self, session: AsyncSession, google_event_id: str
    ) -> Optional[Event]:
        result = await session.execute(
            select(Event).where(Event.google_event_id == google_event_id)
        )
        return result.scalar_one_or_none()

    async def _apply_item(
        self, session: AsyncSession, item: dict, stats: dict
    ) -> None:
        google_id = item.get("id")
        if not google_id:
            stats["skipped"] += 1
            return

        # Represent a recurring series by its master only.
        if item.get("recurringEventId"):
            stats["skipped"] += 1
            return

        existing = await self._find_by_google_id(session, google_id)

        if item.get("status") == "cancelled":
            if existing is not None and existing.status != EventStatus.CANCELLED:
                existing.status = EventStatus.CANCELLED
                existing.sync_status = SyncStatus.SYNCED
                existing.last_synced_at = _now()
                stats["cancelled"] += 1
            else:
                stats["skipped"] += 1
            return

        if existing is None:
            fields = google_to_event_fields(item)
            if "start_time" not in fields or "end_time" not in fields:
                stats["skipped"] += 1
                return
            event = Event(google_event_id=google_id, **fields)
            event.sync_status = SyncStatus.SYNCED
            event.last_synced_at = _now()
            try:
                async with session.begin_nested():
                    session.add(event)
                    await session.flush()
                stats["created"] += 1
            except IntegrityError:
                # Lost a race; a concurrent insert already stored it.
                stats["skipped"] += 1
            return

        # Idempotency: unchanged etag means nothing to do.
        incoming_etag = item.get("etag")
        if (
            incoming_etag
            and existing.etag == incoming_etag
            and existing.sync_status == SyncStatus.SYNCED
        ):
            stats["skipped"] += 1
            return

        fields = google_to_event_fields(item, existing=existing)
        for key, value in fields.items():
            setattr(existing, key, value)
        existing.sync_status = SyncStatus.SYNCED
        existing.last_synced_at = _now()
        stats["updated"] += 1


sync_service = SyncService()
