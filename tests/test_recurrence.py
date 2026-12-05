"""Unit tests for RRULE building and parsing."""

from datetime import datetime, timezone

import pytest

from app.core.recurrence import build_rrule, parse_rrule


def test_build_daily_with_count():
    assert build_rrule("DAILY", interval=1, count=5) == "RRULE:FREQ=DAILY;INTERVAL=1;COUNT=5"


def test_build_weekly_with_until_normalises_to_utc():
    until = datetime(2025, 12, 31, 10, 30, tzinfo=timezone.utc)
    rule = build_rrule("WEEKLY", interval=2, until=until)
    assert rule == "RRULE:FREQ=WEEKLY;INTERVAL=2;UNTIL=20251231T103000Z"


def test_count_and_until_are_mutually_exclusive():
    with pytest.raises(ValueError):
        build_rrule("MONTHLY", count=3, until=datetime(2025, 1, 1, tzinfo=timezone.utc))


def test_invalid_frequency_rejected():
    with pytest.raises(ValueError):
        build_rrule("YEARLY")


def test_parse_roundtrip():
    parsed = parse_rrule("RRULE:FREQ=MONTHLY;INTERVAL=3;COUNT=4")
    assert parsed == {
        "frequency": "MONTHLY",
        "interval": 3,
        "count": 4,
        "until": None,
    }


def test_parse_none_and_invalid():
    assert parse_rrule(None) is None
    assert parse_rrule("") is None
    assert parse_rrule("FREQ=BOGUS")["frequency"] == "BOGUS"
