"""Tests for mapping between ORM events and Google resources."""

from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.mapper import event_to_google_body, google_to_event_fields


def _event(**overrides):
    base = dict(
        title="Dentist",
        description="Bring insurance card",
        location="Clinic",
        start_time=datetime(2025, 3, 1, 8, tzinfo=timezone.utc),
        end_time=datetime(2025, 3, 1, 9, tzinfo=timezone.utc),
        timezone="UTC",
        recurrence_rule="RRULE:FREQ=WEEKLY;INTERVAL=1",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_event_to_google_body():
    body = event_to_google_body(_event())
    assert body["summary"] == "Dentist"
    assert body["start"]["dateTime"] == "2025-03-01T08:00:00Z"
    assert body["start"]["timeZone"] == "UTC"
    assert body["recurrence"] == ["RRULE:FREQ=WEEKLY;INTERVAL=1"]


def test_body_omits_optional_empty_fields():
    body = event_to_google_body(_event(description=None, location=None, recurrence_rule=None))
    assert "description" not in body
    assert "location" not in body
    assert "recurrence" not in body


def test_google_to_event_fields_parses_resource():
    item = {
        "id": "abc",
        "etag": "etag-9",
        "status": "confirmed",
        "summary": "Sync me",
        "start": {"dateTime": "2025-05-01T10:00:00Z", "timeZone": "Europe/London"},
        "end": {"dateTime": "2025-05-01T11:00:00Z", "timeZone": "Europe/London"},
        "recurrence": ["RRULE:FREQ=DAILY;COUNT=3"],
    }
    fields = google_to_event_fields(item)
    assert fields["title"] == "Sync me"
    assert fields["start_time"] == datetime(2025, 5, 1, 10, tzinfo=timezone.utc)
    assert fields["timezone"] == "Europe/London"
    assert fields["recurrence_rule"] == "RRULE:FREQ=DAILY;COUNT=3"
    assert fields["etag"] == "etag-9"


def test_cancelled_status_maps_to_cancelled():
    fields = google_to_event_fields({"id": "x", "status": "cancelled"})
    assert fields["status"].value == "cancelled"
