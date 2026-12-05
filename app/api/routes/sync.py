"""Manual synchronisation endpoints (debugging / operations)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SessionDep
from app.services.sync_service import sync_service

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post("/pull")
async def pull(session: SessionDep) -> dict:
    """Manually trigger a Google -> database pull (normally runs in background)."""
    return await sync_service.sync_once(session)


@router.post("/push")
async def push(session: SessionDep) -> dict:
    """Retry pushing locally failed events to Google Calendar."""
    return await sync_service.retry_failed(session)
