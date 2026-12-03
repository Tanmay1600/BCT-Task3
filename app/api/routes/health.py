"""Health check endpoint."""

from fastapi import APIRouter

from app.core.config import get_settings
from app.database.connection import check_db_connection
from app.services.data_source_service import get_data_source_service

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check() -> dict[str, object]:
    """Return application, database, Groq, and Meta configuration status."""
    settings = get_settings()
    db_ok, db_detail = check_db_connection()
    return {
        "status": "ok" if db_ok else "degraded",
        "environment": settings.app_env,
        "timezone": settings.app_timezone,
        "currency": settings.currency,
        "active_data_source": get_data_source_service().active_source,
        "database": {
            "connected": db_ok,
            "detail": "connected" if db_ok else db_detail,
        },
        "integrations": {
            "groq_configured": settings.is_groq_configured,
            "meta_whatsapp_configured": settings.is_meta_configured,
            "meta_ads_configured": settings.is_meta_ads_configured,
        },
    }
