"""SQLAlchemy model for persisted Google OAuth 2.0 credentials."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class OAuthToken(TimestampMixin, Base):
    """Stores OAuth credentials and incremental-sync bookkeeping per account.

    A single row is used for the default account, while the ``account_email``
    unique constraint keeps the door open for multi-account support.
    """

    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_email: Mapped[str] = mapped_column(
        String(320), unique=True, index=True, nullable=False
    )

    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    token_uri: Mapped[str] = mapped_column(
        String(255), nullable=False, default="https://oauth2.googleapis.com/token"
    )
    client_id: Mapped[str] = mapped_column(String(255), nullable=False)
    client_secret: Mapped[str] = mapped_column(String(255), nullable=False)
    scopes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    expiry: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Opaque token Google returns for incremental (delta) syncs.
    sync_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Optional push-notification channel bookkeeping.
    channel_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    channel_expiration: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"OAuthToken(id={self.id!r}, account_email={self.account_email!r})"
