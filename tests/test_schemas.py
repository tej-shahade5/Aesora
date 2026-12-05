"""Validation tests for the event request schemas."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.event import EventCreate, RecurrenceIn


def _base(**overrides):
    data = {
        "title": "Standup",
        "start_time": datetime(2025, 1, 1, 9, tzinfo=timezone.utc),
        "end_time": datetime(2025, 1, 1, 9, 30, tzinfo=timezone.utc),
    }
    data.update(overrides)
    return data


def test_valid_event():
    event = EventCreate(**_base())
    assert event.title == "Standup"


def test_end_before_start_rejected():
    with pytest.raises(ValidationError):
        EventCreate(
            **_base(
                start_time=datetime(2025, 1, 1, 10, tzinfo=timezone.utc),
                end_time=datetime(2025, 1, 1, 9, tzinfo=timezone.utc),
            )
        )


def test_mixed_naive_and_aware_datetimes_do_not_error():
    # A naive end combined with an aware start must not raise a raw TypeError.
    event = EventCreate(
        **_base(end_time=datetime(2025, 1, 1, 9, 30))
    )
    assert event.end_time == datetime(2025, 1, 1, 9, 30)


def test_structured_recurrence_to_rrule():
    event = EventCreate(
        **_base(
            recurrence=RecurrenceIn(
                frequency="WEEKLY", interval=2, count=10
            )
        )
    )
    assert event.resolved_rrule() == "RRULE:FREQ=WEEKLY;INTERVAL=2;COUNT=10"


def test_recurrence_and_raw_rule_conflict():
    with pytest.raises(ValidationError):
        EventCreate(
            **_base(
                recurrence=RecurrenceIn(frequency="DAILY", count=2),
                recurrence_rule="RRULE:FREQ=DAILY",
            )
        )


def test_recurrence_count_and_until_conflict():
    with pytest.raises(ValidationError):
        RecurrenceIn(
            frequency="DAILY",
            count=3,
            until=datetime(2025, 1, 1, tzinfo=timezone.utc),
        )
