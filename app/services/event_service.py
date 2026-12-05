"""Business logic for event CRUD with Google Calendar write-through."""

from __future__ import annotations

import base64
import os
from datetime import datetime, timezone
from typing import Optional, Sequence
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError, NotFoundError, SyncError
from app.core.logging import get_logger
from app.models.enums import EventStatus, SyncStatus
from app.models.event import Event
from app.schemas.event import EventCreate, EventUpdate
from app.services import oauth
from app.services.google_calendar import GoogleCalendarError, GoogleCalendarService
from app.services.mapper import event_to_google_body, google_to_event_fields

logger = get_logger(__name__)


def generate_google_event_id() -> str:
    """Generate a Google-compatible event id (lowercase base32hex).

    Supplying a client-generated id makes ``events.insert`` idempotent: a retry
    that reuses the same id cannot create a duplicate event.
    """
    return base64.b32hexencode(os.urandom(16)).decode("ascii").lower().rstrip("=")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(value: Optional[datetime], tz_name: str) -> Optional[datetime]:
    """Attach the event timezone to naive datetimes before persisting."""
    if value is None or value.tzinfo is not None:
        return value
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    return value.replace(tzinfo=tz)


class EventService:
    """CRUD operations that keep PostgreSQL and Google Calendar in lockstep."""

    # -- helpers ---------------------------------------------------------
    @staticmethod
    async def _google_service(
        session: AsyncSession, account_email: Optional[str] = None
    ) -> GoogleCalendarService:
        try:
            credentials = await oauth.get_credentials(session, account_email)
        except oauth.OAuthCredentialsMissingError as exc:
            raise SyncError(
                "Google Calendar is not connected. Visit /auth/login first."
            ) from exc
        return GoogleCalendarService(credentials)

    @staticmethod
    def _apply_google_result(event: Event, result: dict) -> None:
        fields = google_to_event_fields(result, existing=event)
        for key, value in fields.items():
            setattr(event, key, value)
        event.sync_status = SyncStatus.SYNCED
        event.last_synced_at = _now()

    @staticmethod
    async def _mark_failed(session: AsyncSession, event: Event) -> None:
        event.sync_status = SyncStatus.FAILED
        await session.commit()

    # -- create ----------------------------------------------------------
    async def create_event(
        self, session: AsyncSession, payload: EventCreate
    ) -> Event:
        tz_name = payload.timezone or settings.default_timezone
        event = Event(
            google_event_id=generate_google_event_id(),
            title=payload.title,
            description=payload.description,
            location=payload.location,
            start_time=_ensure_aware(payload.start_time, tz_name),
            end_time=_ensure_aware(payload.end_time, tz_name),
            timezone=tz_name,
            recurrence_rule=payload.resolved_rrule(),
            status=EventStatus.ACTIVE,
            sync_status=SyncStatus.PENDING,
        )
        session.add(event)
        await session.flush()  # assign local primary key

        service = await self._google_service(session)
        body = event_to_google_body(event)
        body["id"] = event.google_event_id
        try:
            result = await service.create_event(body)
        except GoogleCalendarError as exc:
            if exc.status_code == 409:
                # Idempotent retry: the event already exists upstream.
                result = await service.get_event(event.google_event_id)
            else:
                logger.exception("Failed to create event in Google Calendar")
                await self._mark_failed(session, event)
                raise SyncError(
                    "Google Calendar rejected the event creation.",
                    extra={"event_id": event.id},
                ) from exc
        except oauth.OAuthNotConfiguredError as exc:
            await self._mark_failed(session, event)
            raise SyncError("Google OAuth is not configured.") from exc

        self._apply_google_result(event, result)
        await session.commit()
        await session.refresh(event)
        return event

    # -- read ------------------------------------------------------------
    async def get_event(
        self,
        session: AsyncSession,
        event_id: int,
        *,
        include_cancelled: bool = False,
    ) -> Event:
        event = await session.get(Event, event_id)
        if event is None or (
            not include_cancelled and event.status == EventStatus.CANCELLED
        ):
            raise NotFoundError(f"Event {event_id} not found")
        return event

    async def list_events(
        self,
        session: AsyncSession,
        *,
        include_cancelled: bool = False,
        start_from: Optional[datetime] = None,
        start_to: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[Event]:
        stmt = select(Event)
        if not include_cancelled:
            stmt = stmt.where(Event.status == EventStatus.ACTIVE)
        if start_from is not None:
            stmt = stmt.where(Event.start_time >= start_from)
        if start_to is not None:
            stmt = stmt.where(Event.start_time <= start_to)
        stmt = stmt.order_by(Event.start_time).limit(limit).offset(offset)
        result = await session.execute(stmt)
        return result.scalars().all()

    # -- update ----------------------------------------------------------
    async def update_event(
        self, session: AsyncSession, event_id: int, payload: EventUpdate
    ) -> Event:
        event = await self.get_event(session, event_id)
        provided = payload.model_dump(exclude_unset=True)

        if payload.title is not None:
            event.title = payload.title
        if "description" in provided:
            event.description = provided["description"]
        if "location" in provided:
            event.location = provided["location"]
        if payload.start_time is not None:
            event.start_time = payload.start_time
        if payload.end_time is not None:
            event.end_time = payload.end_time
        if payload.timezone is not None:
            event.timezone = payload.timezone

        if payload.clear_recurrence:
            event.recurrence_rule = None
        else:
            rrule = payload.resolved_rrule()
            if rrule is not None:
                event.recurrence_rule = rrule

        event.start_time = _ensure_aware(event.start_time, event.timezone)
        event.end_time = _ensure_aware(event.end_time, event.timezone)

        if event.end_time < event.start_time:
            raise AppError(
                "end_time must be greater than or equal to start_time",
                status_code=422,
            )

        event.sync_status = SyncStatus.PENDING
        await session.flush()

        service = await self._google_service(session)
        body = event_to_google_body(event)
        try:
            if event.google_event_id:
                try:
                    result = await service.update_event(event.google_event_id, body)
                except GoogleCalendarError as exc:
                    if exc.status_code == 404:
                        body["id"] = event.google_event_id
                        result = await service.create_event(body)
                    else:
                        raise
            else:
                event.google_event_id = generate_google_event_id()
                body["id"] = event.google_event_id
                result = await service.create_event(body)
        except GoogleCalendarError as exc:
            logger.exception("Failed to update event in Google Calendar")
            await self._mark_failed(session, event)
            raise SyncError(
                "Google Calendar rejected the event update.",
                extra={"event_id": event.id},
            ) from exc

        self._apply_google_result(event, result)
        await session.commit()
        await session.refresh(event)
        return event

    # -- delete ----------------------------------------------------------
    async def delete_event(
        self, session: AsyncSession, event_id: int, *, hard: bool = False
    ) -> None:
        event = await self.get_event(session, event_id, include_cancelled=True)

        if event.google_event_id:
            service = await self._google_service(session)
            try:
                await service.delete_event(event.google_event_id)
            except GoogleCalendarError as exc:
                # Already gone upstream -> treat as success (idempotent delete).
                if exc.status_code not in (404, 410):
                    logger.exception("Failed to delete event in Google Calendar")
                    raise SyncError(
                        "Google Calendar rejected the event deletion.",
                        extra={"event_id": event.id},
                    ) from exc

        if hard:
            await session.delete(event)
        else:
            event.status = EventStatus.CANCELLED
            event.sync_status = SyncStatus.SYNCED
            event.last_synced_at = _now()
        await session.commit()


event_service = EventService()
