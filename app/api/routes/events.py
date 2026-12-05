"""Event CRUD endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Query, Response, status

from app.api.deps import SessionDep
from app.schemas.event import EventCreate, EventResponse, EventUpdate
from app.services.event_service import event_service

router = APIRouter(prefix="/events", tags=["events"])


@router.post("", response_model=EventResponse, status_code=status.HTTP_201_CREATED)
async def create_event(payload: EventCreate, session: SessionDep) -> EventResponse:
    """Create an event in PostgreSQL and Google Calendar."""
    event = await event_service.create_event(session, payload)
    return EventResponse.from_model(event)


@router.get("", response_model=List[EventResponse])
async def list_events(
    session: SessionDep,
    include_cancelled: bool = Query(False, description="Include soft-deleted events"),
    start_from: Optional[datetime] = Query(None, description="Filter start_time >="),
    start_to: Optional[datetime] = Query(None, description="Filter start_time <="),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> List[EventResponse]:
    """Retrieve all events (active by default) with filtering and pagination."""
    events = await event_service.list_events(
        session,
        include_cancelled=include_cancelled,
        start_from=start_from,
        start_to=start_to,
        limit=limit,
        offset=offset,
    )
    return [EventResponse.from_model(event) for event in events]


@router.get("/{event_id}", response_model=EventResponse)
async def get_event(event_id: int, session: SessionDep) -> EventResponse:
    """Retrieve a specific event by its local id."""
    event = await event_service.get_event(session, event_id)
    return EventResponse.from_model(event)


@router.patch("/{event_id}", response_model=EventResponse)
async def update_event(
    event_id: int, payload: EventUpdate, session: SessionDep
) -> EventResponse:
    """Update an event in both PostgreSQL and Google Calendar."""
    event = await event_service.update_event(session, event_id, payload)
    return EventResponse.from_model(event)


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: int,
    session: SessionDep,
    hard: bool = Query(False, description="Permanently remove the row"),
) -> Response:
    """Delete an event from both PostgreSQL and Google Calendar."""
    await event_service.delete_event(session, event_id, hard=hard)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
