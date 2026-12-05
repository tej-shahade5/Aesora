"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import SessionDep
from app.services import oauth

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(session: SessionDep) -> dict:
    """Report database connectivity and Google connection state."""
    database_ok = True
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        database_ok = False

    connected = await oauth.has_credentials(session)
    return {
        "status": "ok" if database_ok else "degraded",
        "database": database_ok,
        "google_connected": connected,
    }
