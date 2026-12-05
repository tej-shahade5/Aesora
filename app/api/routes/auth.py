"""OAuth 2.0 authorisation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse

from app.api.deps import SessionDep
from app.core.config import settings
from app.services import oauth

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/login")
async def login() -> RedirectResponse:
    """Redirect the user to Google's OAuth consent screen."""
    if not settings.google_oauth_configured:
        raise HTTPException(
            status_code=503,
            detail="Google OAuth is not configured (GOOGLE_CLIENT_ID/SECRET).",
        )
    url, _state = oauth.authorization_url()
    return RedirectResponse(url)


@router.get("/callback")
async def callback(session: SessionDep, code: str = Query(...)) -> dict:
    """Handle the OAuth redirect, persist tokens and return the account."""
    try:
        credentials, account_email = await oauth.exchange_code(code)
    except oauth.OAuthNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # token exchange / discovery failure
        raise HTTPException(
            status_code=400, detail=f"OAuth code exchange failed: {exc}"
        ) from exc

    await oauth.save_credentials(session, credentials, account_email)
    await session.commit()
    return {"status": "connected", "account_email": account_email}


@router.get("/status")
async def status_(session: SessionDep) -> dict:
    """Report whether a Google account has been connected."""
    row = await oauth.get_token_row(session)
    if row is None:
        return {"connected": False}
    return {
        "connected": True,
        "account_email": row.account_email,
        "has_sync_token": bool(row.sync_token),
        "expiry": row.expiry,
    }
