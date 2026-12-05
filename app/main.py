"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routes import auth, events, health, sync
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging, get_logger
from app.db.session import dispose_engine
from app.services.scheduler import shutdown_scheduler, start_scheduler

logger = get_logger(__name__)


def _run_migrations() -> None:
    """Apply Alembic migrations up to ``head`` using the sync driver."""
    from alembic import command
    from alembic.config import Config

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    config = Config(os.path.join(project_root, "alembic.ini"))
    config.set_main_option("sqlalchemy.url", settings.database_url_sync)
    command.upgrade(config, "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    logger.info("Starting %s (%s)", settings.app_name, settings.environment)

    if settings.run_migrations_on_startup:
        logger.info("Applying database migrations...")
        await asyncio.to_thread(_run_migrations)
        logger.info("Database migrations applied")

    start_scheduler()
    try:
        yield
    finally:
        shutdown_scheduler()
        await dispose_engine()
        logger.info("Application shutdown complete")


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Two-way synchronisation between a REST API, PostgreSQL and "
        "Google Calendar, including recurring events."
    ),
    lifespan=lifespan,
)


@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    content = {"detail": exc.detail}
    content.update(exc.extra)
    return JSONResponse(status_code=exc.status_code, content=content)


@app.get("/", tags=["health"])
async def root() -> dict:
    return {"name": settings.app_name, "docs": "/docs", "health": "/health"}


app.include_router(events.router)
app.include_router(auth.router)
app.include_router(sync.router)
app.include_router(health.router)
