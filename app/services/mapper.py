"""Mapping helpers between ORM events and Google Calendar resources."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from app.models.enums import EventStatus


def _to_rfc3339(value: datetime) -> str:
    """Serialise a datetime to an RFC 3339 string accepted by Google."""
    # Google accepts an explicit offset; ``isoformat`` already produces one
    # for timezone-aware values. Replace the "+00:00" suffix with "Z".
    text = value.isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _parse_datetime(node: dict[str, Any]) -> Optional[datetime]:
    if not node:
        return None
    raw = node.get("dateTime") or node.get("date")
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def event_to_google_body(event) -> dict[str, Any]:
    """Build the request body for ``events.insert`` / ``events.update``."""
    body: dict[str, Any] = {
        "summary": event.title,
        "start": {
            "dateTime": _to_rfc3339(event.start_time),
            "timeZone": event.timezone,
        },
        "end": {
            "dateTime": _to_rfc3339(event.end_time),
            "timeZone": event.timezone,
        },
    }
    if event.description:
        body["description"] = event.description
    if event.location:
        body["location"] = event.location
    if event.recurrence_rule:
        body["recurrence"] = [event.recurrence_rule]
    return body


def google_to_event_fields(item: dict[str, Any], *, existing=None) -> dict[str, Any]:
    """Normalise a Google Calendar event resource into ORM field values.

    ``existing`` (when provided) is used to preserve fields that Google may
    omit on partial updates, such as the timezone.
    """
    start = _parse_datetime(item.get("start", {}))
    end = _parse_datetime(item.get("end", {}))

    timezone = (
        item.get("start", {}).get("timeZone")
        or item.get("end", {}).get("timeZone")
        or (existing.timezone if existing else None)
        or "UTC"
    )

    # ``recurrence`` is a list of lines; store the RRULE line(s) joined.
    recurrence = item.get("recurrence")
    recurrence_rule = "\n".join(recurrence) if recurrence else None

    raw_status = item.get("status")
    status = EventStatus.CANCELLED if raw_status == "cancelled" else EventStatus.ACTIVE

    fields: dict[str, Any] = {
        "title": item.get("summary") or (existing.title if existing else "(no title)"),
        "description": item.get("description"),
        "location": item.get("location"),
        "timezone": timezone,
        "recurrence_rule": recurrence_rule,
        "etag": item.get("etag"),
        "status": status,
    }

    if start is not None:
        fields["start_time"] = start
    elif existing is not None:
        fields["start_time"] = existing.start_time

    if end is not None:
        fields["end_time"] = end
    elif existing is not None:
        fields["end_time"] = existing.end_time

    return fields
