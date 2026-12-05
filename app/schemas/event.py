"""Request / response models for calendar events."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.recurrence import build_rrule, parse_rrule
from app.models.enums import EventStatus, SyncStatus

Frequency = Literal["DAILY", "WEEKLY", "MONTHLY"]


def _as_aware(value: datetime) -> datetime:
    """Return ``value`` as timezone-aware, assuming UTC when it is naive."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _is_invalid_range(start: datetime, end: datetime) -> bool:
    """Compare datetimes safely even when awareness differs (naive vs aware)."""
    return _as_aware(end) < _as_aware(start)


class RecurrenceIn(BaseModel):
    """Structured recurrence definition accepted by the API."""

    frequency: Frequency
    interval: int = Field(default=1, ge=1)
    count: Optional[int] = Field(default=None, ge=1)
    until: Optional[datetime] = None

    @model_validator(mode="after")
    def _check_count_and_until(self) -> "RecurrenceIn":
        if self.count is not None and self.until is not None:
            raise ValueError("Provide either 'count' or 'until', not both")
        return self

    def to_rrule(self) -> str:
        return build_rrule(
            frequency=self.frequency,
            interval=self.interval,
            count=self.count,
            until=self.until,
        )


class RecurrenceOut(BaseModel):
    """Parsed recurrence returned in responses."""

    frequency: str
    interval: int = 1
    count: Optional[int] = None
    until: Optional[datetime] = None


class _EventBase(BaseModel):
    title: str = Field(min_length=1, max_length=1024)
    description: Optional[str] = None
    start_time: datetime
    end_time: datetime
    timezone: Optional[str] = Field(default=None, max_length=64)
    location: Optional[str] = Field(default=None, max_length=1024)


class EventCreate(_EventBase):
    """Payload for ``POST /events``."""

    recurrence: Optional[RecurrenceIn] = None
    recurrence_rule: Optional[str] = None

    @model_validator(mode="after")
    def _validate(self) -> "EventCreate":
        if _is_invalid_range(self.start_time, self.end_time):
            raise ValueError("end_time must be greater than or equal to start_time")
        if self.recurrence is not None and self.recurrence_rule is not None:
            raise ValueError("Provide either 'recurrence' or 'recurrence_rule', not both")
        return self

    def resolved_rrule(self) -> Optional[str]:
        if self.recurrence is not None:
            return self.recurrence.to_rrule()
        return self.recurrence_rule


class EventUpdate(BaseModel):
    """Payload for ``PATCH /events/{id}`` (all fields optional)."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=1024)
    description: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    timezone: Optional[str] = Field(default=None, max_length=64)
    location: Optional[str] = Field(default=None, max_length=1024)
    recurrence: Optional[RecurrenceIn] = None
    recurrence_rule: Optional[str] = None
    clear_recurrence: bool = False

    @model_validator(mode="after")
    def _validate(self) -> "EventUpdate":
        if (
            self.start_time is not None
            and self.end_time is not None
            and _is_invalid_range(self.start_time, self.end_time)
        ):
            raise ValueError("end_time must be greater than or equal to start_time")
        if self.recurrence is not None and self.recurrence_rule is not None:
            raise ValueError("Provide either 'recurrence' or 'recurrence_rule', not both")
        return self

    def resolved_rrule(self) -> Optional[str]:
        if self.recurrence is not None:
            return self.recurrence.to_rrule()
        return self.recurrence_rule


class EventResponse(BaseModel):
    """Representation of an event returned to clients."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    google_event_id: Optional[str] = None
    title: str
    description: Optional[str] = None
    location: Optional[str] = None
    start_time: datetime
    end_time: datetime
    timezone: str
    recurrence_rule: Optional[str] = None
    recurrence: Optional[RecurrenceOut] = None
    status: EventStatus
    sync_status: SyncStatus
    last_synced_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, model) -> "EventResponse":
        parsed = parse_rrule(model.recurrence_rule)
        return cls(
            id=model.id,
            google_event_id=model.google_event_id,
            title=model.title,
            description=model.description,
            location=model.location,
            start_time=model.start_time,
            end_time=model.end_time,
            timezone=model.timezone,
            recurrence_rule=model.recurrence_rule,
            recurrence=RecurrenceOut(**parsed) if parsed else None,
            status=model.status,
            sync_status=model.sync_status,
            last_synced_at=model.last_synced_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
