"""FastAPI application entrypoint with optional periodic Meta incremental sync."""

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from app.api.routes import health, query, sync, webhook
from app.core.config import get_settings
from app.core.logging import get_logger, setup_logging
from app.services.meta_sync_service import MetaSyncService

logger = get_logger(__name__)


async def _periodic_meta_sync_loop(interval_minutes: int) -> None:
    """Run incremental Meta synchronization every `interval_minutes` in the background."""
    interval_seconds = interval_minutes * 60
    sync_service = MetaSyncService()
    logger.info("Background Meta incremental sync enabled (every %d minutes).", interval_minutes)

    while True:
        await asyncio.sleep(interval_seconds)
        try:
            run = await sync_service.run_sync(sync_mode="incremental")
            logger.info(
                "Periodic Meta sync finished: status=%s, campaigns=%d, ad_sets=%d, insights=%d",
                run.status,
                run.campaigns_synced,
                run.ad_sets_synced,
                run.insights_synced,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Periodic Meta sync failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize logging, optional background sync, and report startup configuration."""
    settings = get_settings()
    setup_logging(settings.log_level)
    logger.info(
        "Starting %s (env=%s, tz=%s, currency=%s, source=%s)",
        settings.app_name,
        settings.app_env,
        settings.app_timezone,
        settings.currency,
        settings.active_data_source,
    )

    sync_task: asyncio.Task[None] | None = None
    if (
        settings.app_env.lower() != "test"
        and settings.meta_sync_interval_minutes > 0
        and settings.is_meta_ads_configured
        and settings.is_database_configured
    ):
        sync_task = asyncio.create_task(
            _periodic_meta_sync_loop(settings.meta_sync_interval_minutes)
        )

    try:
        yield
    finally:
        if sync_task is not None:
            sync_task.cancel()
            with suppress(asyncio.CancelledError):
                await sync_task
        logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="AI-Powered WhatsApp Marketing Analytics Bot using Groq, PostgreSQL, and Meta Cloud API.",
        lifespan=lifespan,
    )
    app.include_router(health.router)
    app.include_router(query.router)
    app.include_router(sync.router)
    app.include_router(webhook.router)
    return app


app = create_app()
