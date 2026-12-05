"""Helpers for building and parsing RFC 5545 (RRULE) recurrence strings."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

FREQUENCIES = ("DAILY", "WEEKLY", "MONTHLY")


def _format_until(value: datetime) -> str:
    """Render a datetime as an RRULE ``UNTIL`` value (always UTC)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(timezone.utc)
    return value.strftime("%Y%m%dT%H%M%SZ")


def build_rrule(
    frequency: str,
    interval: int = 1,
    count: Optional[int] = None,
    until: Optional[datetime] = None,
) -> str:
    """Build a single-line ``RRULE`` string from structured input.

    ``count`` and ``until`` are mutually exclusive per the RFC, matching
    Google Calendar's expectations.
    """
    frequency = frequency.upper()
    if frequency not in FREQUENCIES:
        raise ValueError(f"Unsupported recurrence frequency: {frequency}")
    if interval < 1:
        raise ValueError("Recurrence interval must be >= 1")
    if count is not None and until is not None:
        raise ValueError("Provide either 'count' or 'until', not both")

    parts = [f"FREQ={frequency}", f"INTERVAL={interval}"]
    if count is not None:
        if count < 1:
            raise ValueError("Recurrence count must be >= 1")
        parts.append(f"COUNT={count}")
    elif until is not None:
        parts.append(f"UNTIL={_format_until(until)}")

    return "RRULE:" + ";".join(parts)


def parse_rrule(rule: Optional[str]) -> Optional[dict]:
    """Parse an ``RRULE`` string into structured components.

    Returns ``None`` when no rule is present. Unknown keys are ignored.
    """
    if not rule:
        return None

    line = next(
        (part.strip() for part in rule.splitlines() if part.strip().startswith("RRULE:")),
        rule.strip(),
    )
    if line.startswith("RRULE:"):
        line = line[len("RRULE:"):]

    parsed: dict = {"frequency": None, "interval": 1, "count": None, "until": None}
    for pair in line.split(";"):
        if "=" not in pair:
            continue
        key, _, value = pair.partition("=")
        key = key.strip().upper()
        value = value.strip()
        if key == "FREQ":
            parsed["frequency"] = value.upper()
        elif key == "INTERVAL":
            try:
                parsed["interval"] = int(value)
            except ValueError:
                parsed["interval"] = 1
        elif key == "COUNT":
            try:
                parsed["count"] = int(value)
            except ValueError:
                parsed["count"] = None
        elif key == "UNTIL":
            parsed["until"] = _parse_until(value)

    if parsed["frequency"] is None:
        return None
    return parsed


def _parse_until(value: str) -> Optional[datetime]:
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S", "%Y%m%d"):
        try:
            parsed = datetime.strptime(value, fmt)
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    return None
