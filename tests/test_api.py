"""End-to-end HTTP tests exercising the FastAPI layer with a fake Google client."""

from __future__ import annotations

import httpx
import pytest

from app.db.session import get_session
from app.main import app
from app.services.event_service import EventService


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


@pytest.fixture
async def client(session, monkeypatch):
    fake = FakeGoogle()

    async def _fake_service(_session, _account_email=None):
        return fake

    monkeypatch.setattr(EventService, "_google_service", staticmethod(_fake_service))

    async def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        http.fake = fake  # type: ignore[attr-defined]
        yield http
    app.dependency_overrides.clear()


RECURRING_PAYLOAD = {
    "title": "Weekly sync",
    "description": "Team sync",
    "start_time": "2025-08-01T09:00:00+00:00",
    "end_time": "2025-08-01T09:30:00+00:00",
    "timezone": "UTC",
    "location": "Room 2",
    "recurrence": {"frequency": "WEEKLY", "interval": 1, "count": 4},
}


async def test_crud_flow(client):
    create = await client.post("/events", json=RECURRING_PAYLOAD)
    assert create.status_code == 201, create.text
    event = create.json()
    event_id = event["id"]
    assert event["sync_status"] == "synced"
    assert event["recurrence"]["frequency"] == "WEEKLY"
    assert event["recurrence"]["count"] == 4
    assert event["google_event_id"] in client.fake.store

    listing = await client.get("/events")
    assert listing.status_code == 200
    assert len(listing.json()) == 1

    fetched = await client.get(f"/events/{event_id}")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Weekly sync"

    updated = await client.patch(f"/events/{event_id}", json={"title": "Renamed"})
    assert updated.status_code == 200
    assert updated.json()["title"] == "Renamed"

    deleted = await client.delete(f"/events/{event_id}")
    assert deleted.status_code == 204

    gone = await client.get(f"/events/{event_id}")
    assert gone.status_code == 404


async def test_create_validation_error(client):
    bad = dict(RECURRING_PAYLOAD)
    bad["end_time"] = "2025-07-31T00:00:00+00:00"
    response = await client.post("/events", json=bad)
    assert response.status_code == 422


async def test_mixed_datetime_awareness_returns_422_not_500(client):
    # Valid ordering across naive/aware datetimes should be accepted (not a 500).
    ok_payload = dict(RECURRING_PAYLOAD)
    ok_payload["end_time"] = "2025-08-01T09:30:00"
    assert (await client.post("/events", json=ok_payload)).status_code == 201

    # Invalid ordering across naive/aware datetimes should be a 422, not a 500.
    bad_payload = dict(RECURRING_PAYLOAD)
    bad_payload["end_time"] = "2025-08-01T08:30:00"
    assert (await client.post("/events", json=bad_payload)).status_code == 422


async def test_update_to_invalid_range_returns_422(client):
    create = await client.post("/events", json=RECURRING_PAYLOAD)
    event_id = create.json()["id"]
    response = await client.patch(
        f"/events/{event_id}", json={"start_time": "2025-08-01T11:00:00+00:00"}
    )
    assert response.status_code == 422


async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["database"] is True
    assert body["google_connected"] is False
