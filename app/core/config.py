"""Centralised, environment-driven application configuration."""

from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Strongly typed view over the process environment / ``.env`` file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application ---------------------------------------------------------
    app_name: str = "Calendar Sync API"
    environment: str = "development"
    log_level: str = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # Database ------------------------------------------------------------
    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/calendar_sync"
    )
    database_url_sync: str = (
        "postgresql+psycopg2://postgres:postgres@localhost:5432/calendar_sync"
    )
    run_migrations_on_startup: bool = True

    # Google OAuth --------------------------------------------------------
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/auth/callback"
    google_calendar_id: str = "primary"
    # Stored as a plain string to avoid pydantic-settings' JSON list parsing;
    # exposed as a list through ``google_scopes_list``.
    google_scopes: str = "https://www.googleapis.com/auth/calendar"

    # Synchronization -----------------------------------------------------
    sync_poll_interval_seconds: int = 30
    sync_lookback_minutes: int = 10080
    sync_enabled: bool = True

    # Misc ---------------------------------------------------------------
    default_timezone: str = "UTC"

    @property
    def google_scopes_list(self) -> List[str]:
        """Return the configured scopes as an ordered list."""
        scopes = self.google_scopes.replace(",", " ").split()
        return scopes or ["https://www.googleapis.com/auth/calendar"]

    @property
    def google_oauth_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache
def get_settings() -> Settings:
    """Return a cached ``Settings`` instance."""
    return Settings()


settings = get_settings()
