"""Tests for EventService write-through behaviour using a fake Google client."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models.enums import EventStatus, SyncStatus
from app.models.event import Event
from app.schemas.event import EventCreate, EventUpdate
from app.services.event_service import EventService, event_service


def _google_item(body: dict, *, etag: str = "etag-1", status: str = "confirmed") -> dict:
    return {
        "id": body.get("id", "generated-id"),
        "etag": etag,
        "status": status,
        "summary": body.get("summary"),
        "description": body.get("description"),
        "location": body.get("location"),
        "start": body.get("start"),
        "end": body.get("end"),
        "recurrence": body.get("recurrence"),
    }


class FakeGoogle:
    def __init__(self) -> None:
        self.store: dict[str, dict] = {}
        self.deleted: list[str] = []

    async def create_event(self, body: dict) -> dict:
        item = _google_item(body)
        self.store[item["id"]] = item
        return item

    async def update_event(self, google_id: str, body: dict) -> dict:
        item = _google_item(body, etag="etag-2")
        item["id"] = google_id
        self.store[google_id] = item
        return item

    async def get_event(self, google_id: str) -> dict:
        return self.store[google_id]

    async def delete_event(self, google_id: str) -> None:
        self.store.pop(google_id, None)
        self.deleted.append(google_id)


@pytest.fixture
def fake_google(monkeypatch):
    fake = FakeGoogle()

    async def _fake_service(_session, _account_email=None):
        return fake

    monkeypatch.setattr(EventService, "_google_service", staticmethod(_fake_service))
    return fake


def _payload(**overrides) -> EventCreate:
    data = {
        "title": "Design review",
        "start_time": datetime(2025, 6, 1, 9, tzinfo=timezone.utc),
        "end_time": datetime(2025, 6, 1, 10, tzinfo=timezone.utc),
        "timezone": "UTC",
    }
    data.update(overrides)
    return EventCreate(**data)


async def test_create_persists_and_syncs(session, fake_google):
    event = await event_service.create_event(session, _payload())

    assert event.id is not None
    assert event.sync_status == SyncStatus.SYNCED
    assert event.google_event_id in fake_google.store


async def test_update_applies_and_syncs(session, fake_google):
    event = await event_service.create_event(session, _payload())

    updated = await event_service.update_event(
        session, event.id, EventUpdate(title="Design review v2")
    )

    assert updated.title == "Design review v2"
    assert updated.etag == "etag-2"
    assert updated.sync_status == SyncStatus.SYNCED


async def test_soft_delete_cancels_and_removes_upstream(session, fake_google):
    event = await event_service.create_event(session, _payload())
    google_id = event.google_event_id

    await event_service.delete_event(session, event.id)

    refreshed = await session.get(Event, event.id)
    assert refreshed.status == EventStatus.CANCELLED
    assert google_id not in fake_google.store
    assert google_id in fake_google.deleted


async def test_list_excludes_cancelled_by_default(session, fake_google):
    first = await event_service.create_event(session, _payload(title="A"))
    second = await event_service.create_event(session, _payload(title="B"))
    await event_service.delete_event(session, first.id)

    active = await event_service.list_events(session)
    assert [e.id for e in active] == [second.id]

    all_events = await event_service.list_events(session, include_cancelled=True)
    assert len(all_events) == 2


async def test_database_row_persisted_after_create(session, fake_google):
    event = await event_service.create_event(session, _payload())
    result = await session.execute(select(Event).where(Event.id == event.id))
    assert result.scalar_one().title == "Design review"
