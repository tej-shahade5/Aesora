"""Asynchronous wrapper around the Google Calendar API client.

The Google client library is synchronous, so every network call is dispatched
to a worker thread via :func:`asyncio.to_thread` to avoid blocking the event
loop. Transient failures (rate limits / 5xx) are retried with exponential
backoff.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any, Optional

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 3


class GoogleCalendarError(RuntimeError):
    """Raised when Google Calendar rejects a request after retries."""

    def __init__(self, message: str, *, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class GoogleCalendarService:
    """Thin async facade over ``googleapiclient`` events endpoints."""

    def __init__(self, credentials, calendar_id: Optional[str] = None):
        self._credentials = credentials
        self.calendar_id = calendar_id or settings.google_calendar_id
        # Build eagerly per instance; the discovery document is cached.
        self._service = build(
            "calendar",
            "v3",
            credentials=credentials,
            cache_discovery=False,
            static_discovery=True,
        )

    # -- low level -------------------------------------------------------
    def _execute(self, request) -> dict[str, Any]:
        """Execute a request synchronously with retry/backoff."""
        delay = 1.0
        last_error: Optional[HttpError] = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                return request.execute()
            except HttpError as exc:  # pragma: no cover - network dependent
                status = getattr(exc.resp, "status", None)
                last_error = exc
                if status in _RETRYABLE_STATUS and attempt < _MAX_ATTEMPTS:
                    sleep_for = delay + random.uniform(0, 0.5)
                    logger.warning(
                        "Google API error %s (attempt %s/%s), retrying in %.1fs",
                        status,
                        attempt,
                        _MAX_ATTEMPTS,
                        sleep_for,
                    )
                    # Blocking sleep is fine: we already run in a worker thread.
                    import time

                    time.sleep(sleep_for)
                    delay *= 2
                    continue
                break
        status = getattr(getattr(last_error, "resp", None), "status", None)
        raise GoogleCalendarError(
            f"Google Calendar request failed: {last_error}", status_code=status
        )

    async def _run(self, request) -> dict[str, Any]:
        return await asyncio.to_thread(self._execute, request)

    # -- calendar --------------------------------------------------------
    async def get_primary_calendar(self) -> dict[str, Any]:
        request = self._service.calendars().get(calendarId=self.calendar_id)
        return await self._run(request)

    # -- events ----------------------------------------------------------
    async def create_event(self, body: dict[str, Any]) -> dict[str, Any]:
        request = self._service.events().insert(
            calendarId=self.calendar_id,
            body=body,
            sendUpdates="all",
        )
        return await self._run(request)

    async def get_event(self, google_event_id: str) -> dict[str, Any]:
        request = self._service.events().get(
            calendarId=self.calendar_id,
            eventId=google_event_id,
        )
        return await self._run(request)

    async def list_events(
        self,
        *,
        sync_token: Optional[str] = None,
        time_min: Optional[str] = None,
        page_token: Optional[str] = None,
        show_deleted: bool = True,
        single_events: bool = False,
        max_results: int = 250,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "calendarId": self.calendar_id,
            "maxResults": max_results,
            "singleEvents": single_events,
            "showDeleted": show_deleted,
        }
        if sync_token:
            params["syncToken"] = sync_token
        else:
            if time_min:
                params["timeMin"] = time_min
            params["orderBy"] = "updated" if not single_events else "startTime"
        if page_token:
            params["pageToken"] = page_token

        request = self._service.events().list(**params)
        return await self._run(request)

    async def update_event(
        self, google_event_id: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        request = self._service.events().patch(
            calendarId=self.calendar_id,
            eventId=google_event_id,
            body=body,
            sendUpdates="all",
        )
        return await self._run(request)

    async def delete_event(self, google_event_id: str) -> None:
        request = self._service.events().delete(
            calendarId=self.calendar_id,
            eventId=google_event_id,
            sendUpdates="all",
        )
        await self._run(request)
