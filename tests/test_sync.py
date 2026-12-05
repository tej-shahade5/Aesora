"""Tests for Google -> database synchronisation idempotency and cancellation."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from app.models.enums import EventStatus, SyncStatus
from app.models.event import Event
from app.services.sync_service import sync_service


def _item(**overrides) -> dict:
    item = {
        "id": "google-1",
        "etag": "etag-1",
        "status": "confirmed",
        "summary": "Remote event",
        "start": {"dateTime": "2025-07-01T09:00:00Z", "timeZone": "UTC"},
        "end": {"dateTime": "2025-07-01T10:00:00Z", "timeZone": "UTC"},
    }
    item.update(overrides)
    return item


def _stats() -> dict:
    return {"created": 0, "updated": 0, "cancelled": 0, "skipped": 0}


async def _all_events(session):
    result = await session.execute(select(Event))
    return result.scalars().all()


async def test_new_remote_event_is_inserted(session):
    stats = _stats()
    await sync_service._apply_item(session, _item(), stats)
    await session.commit()

    rows = await _all_events(session)
    assert len(rows) == 1
    assert rows[0].google_event_id == "google-1"
    assert rows[0].sync_status == SyncStatus.SYNCED
    assert stats["created"] == 1


async def test_reprocessing_same_event_is_idempotent(session):
    stats = _stats()
    await sync_service._apply_item(session, _item(), stats)
    await session.commit()

    stats2 = _stats()
    await sync_service._apply_item(session, _item(), stats2)
    await session.commit()

    rows = await _all_events(session)
    assert len(rows) == 1
    assert stats2["skipped"] == 1


async def test_changed_etag_updates_existing(session):
    await sync_service._apply_item(session, _item(), _stats())
    await session.commit()

    updated = _item(etag="etag-2", summary="Renamed remotely")
    stats = _stats()
    await sync_service._apply_item(session, updated, stats)
    await session.commit()

    rows = await _all_events(session)
    assert len(rows) == 1
    assert rows[0].title == "Renamed remotely"
    assert stats["updated"] == 1


async def test_remote_cancellation_soft_deletes(session):
    await sync_service._apply_item(session, _item(), _stats())
    await session.commit()

    stats = _stats()
    await sync_service._apply_item(session, _item(etag="etag-2", status="cancelled"), stats)
    await session.commit()

    rows = await _all_events(session)
    assert len(rows) == 1
    assert rows[0].status == EventStatus.CANCELLED
    assert stats["cancelled"] == 1


async def test_recurring_instances_are_skipped(session):
    stats = _stats()
    instance = _item(id="google-1_20250701T090000Z", recurringEventId="google-1")
    await sync_service._apply_item(session, instance, stats)
    await session.commit()

    assert await _all_events(session) == []
    assert stats["skipped"] == 1


async def test_full_pull_against_fake_service(session):
    class FakeList:
        async def list_events(self, **kwargs):
            return {"items": [_item()], "nextSyncToken": "token-123"}

    stats = await sync_service._pull(session, FakeList(), None)

    assert stats["created"] == 1
    assert stats["next_sync_token"] == "token-123"
    rows = await _all_events(session)
    assert len(rows) == 1
    assert isinstance(rows[0].start_time, datetime)
    # Note: SQLite does not preserve tzinfo; PostgreSQL (timestamptz) does.
    assert rows[0].start_time == datetime(2025, 7, 1, 9)
