"""Google OAuth 2.0 flow and credential persistence."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional, Tuple

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.models.oauth_token import OAuthToken

logger = get_logger(__name__)

_AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
_TOKEN_URI = "https://oauth2.googleapis.com/token"


class OAuthNotConfiguredError(RuntimeError):
    """Raised when client credentials have not been provided."""


class OAuthCredentialsMissingError(RuntimeError):
    """Raised when no stored token exists for the requested account."""


def _client_config() -> dict:
    if not settings.google_oauth_configured:
        raise OAuthNotConfiguredError(
            "GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not configured"
        )
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": _AUTH_URI,
            "token_uri": _TOKEN_URI,
            "redirect_uris": [settings.google_redirect_uri],
        }
    }


def build_flow() -> Flow:
    return Flow.from_client_config(
        _client_config(),
        scopes=settings.google_scopes_list,
        redirect_uri=settings.google_redirect_uri,
    )


def authorization_url() -> Tuple[str, str]:
    """Return the Google consent URL and the OAuth ``state`` value."""
    flow = build_flow()
    url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    return url, state


def _credentials_from_row(row: OAuthToken) -> Credentials:
    expiry = row.expiry
    if expiry is not None and expiry.tzinfo is not None:
        # google-auth compares against a naive UTC datetime internally.
        expiry = expiry.astimezone(timezone.utc).replace(tzinfo=None)
    return Credentials(
        token=row.access_token,
        refresh_token=row.refresh_token,
        token_uri=row.token_uri,
        client_id=row.client_id,
        client_secret=row.client_secret,
        scopes=row.scopes.split() if row.scopes else None,
        expiry=expiry,
    )


async def _discover_account_email(credentials: Credentials) -> str:
    from app.services.google_calendar import GoogleCalendarService

    service = GoogleCalendarService(credentials)
    calendar = await service.get_primary_calendar()
    return calendar.get("id") or "primary"


async def exchange_code(code: str) -> Tuple[Credentials, str]:
    """Exchange an authorization code for credentials and resolve account."""
    flow = build_flow()
    await asyncio.to_thread(flow.fetch_token, code=code)
    credentials = flow.credentials
    account_email = await _discover_account_email(credentials)
    return credentials, account_email


async def save_credentials(
    session: AsyncSession, credentials: Credentials, account_email: str
) -> OAuthToken:
    """Insert or update the stored token for ``account_email``."""
    result = await session.execute(
        select(OAuthToken).where(OAuthToken.account_email == account_email)
    )
    row = result.scalar_one_or_none()

    expiry = credentials.expiry
    if expiry is not None and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)

    scopes = " ".join(credentials.scopes or settings.google_scopes_list)

    if row is None:
        row = OAuthToken(
            account_email=account_email,
            access_token=credentials.token or "",
            refresh_token=credentials.refresh_token,
            token_uri=credentials.token_uri or _TOKEN_URI,
            client_id=credentials.client_id or settings.google_client_id,
            client_secret=credentials.client_secret or settings.google_client_secret,
            scopes=scopes,
            expiry=expiry,
        )
        session.add(row)
    else:
        row.access_token = credentials.token or row.access_token
        if credentials.refresh_token:
            row.refresh_token = credentials.refresh_token
        row.token_uri = credentials.token_uri or row.token_uri
        row.scopes = scopes
        row.expiry = expiry

    await session.flush()
    return row


async def get_token_row(
    session: AsyncSession, account_email: Optional[str] = None
) -> Optional[OAuthToken]:
    stmt = select(OAuthToken).order_by(OAuthToken.id)
    if account_email:
        stmt = stmt.where(OAuthToken.account_email == account_email)
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_credentials(
    session: AsyncSession, account_email: Optional[str] = None
) -> Credentials:
    """Load stored credentials, refreshing the access token when expired."""
    row = await get_token_row(session, account_email)
    if row is None:
        raise OAuthCredentialsMissingError(
            "No Google credentials stored. Visit /auth/login to authorise."
        )

    credentials = _credentials_from_row(row)
    if credentials.expired and credentials.refresh_token:
        logger.info("Refreshing expired Google access token for %s", row.account_email)
        await asyncio.to_thread(credentials.refresh, Request())
        await save_credentials(session, credentials, row.account_email)
        await session.commit()

    return credentials


async def has_credentials(
    session: AsyncSession, account_email: Optional[str] = None
) -> bool:
    return await get_token_row(session, account_email) is not None
