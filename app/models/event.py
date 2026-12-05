"""SQLAlchemy model for calendar events."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.models.enums import EventStatus, SyncStatus


class Event(TimestampMixin, Base):
    """A calendar event mirrored between PostgreSQL and Google Calendar.

    A single row represents either a standalone event or the *master* of a
    recurring series. ``google_event_id`` stores the mapping to the upstream
    Google Calendar identifier and is unique to guarantee idempotent syncs.
    """

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("end_time >= start_time", name="ck_events_time_order"),
        Index("ix_events_status_updated_at", "status", "updated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    google_event_id: Mapped[Optional[str]] = mapped_column(
        String(1024), unique=True, index=True, nullable=True
    )

    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)

    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")

    # Full RFC 5545 recurrence rule, e.g. "RRULE:FREQ=WEEKLY;INTERVAL=2;COUNT=5".
    recurrence_rule: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    status: Mapped[EventStatus] = mapped_column(
        Enum(EventStatus, name="event_status", native_enum=False, length=20),
        nullable=False,
        default=EventStatus.ACTIVE,
        index=True,
    )
    sync_status: Mapped[SyncStatus] = mapped_column(
        Enum(SyncStatus, name="sync_status", native_enum=False, length=20),
        nullable=False,
        default=SyncStatus.PENDING,
    )

    etag: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return (
            f"Event(id={self.id!r}, title={self.title!r}, "
            f"google_event_id={self.google_event_id!r}, status={self.status!r})"
        )
