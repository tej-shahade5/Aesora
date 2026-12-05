"""Enumerations shared across models, schemas and services."""

from __future__ import annotations

import enum


class EventStatus(str, enum.Enum):
    """Lifecycle state of a calendar event."""

    ACTIVE = "active"
    CANCELLED = "cancelled"


class SyncStatus(str, enum.Enum):
    """Result of the last synchronisation attempt."""

    SYNCED = "synced"
    PENDING = "pending"
    FAILED = "failed"
