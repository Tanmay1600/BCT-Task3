"""Internal natural-language analytics query endpoint for local testing."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import get_db
from app.schemas.query import NLQueryRequest, QueryResponse
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/api", tags=["Analytics"])


def get_analytics_service() -> AnalyticsService:
    """Dependency provider for AnalyticsService."""
    return AnalyticsService()


def _optional_db() -> Session | None:
    """Provide a DB session if DATABASE_URL is configured; otherwise None."""
    settings = get_settings()
    if not settings.is_database_configured:
        return None
    yield from get_db()


@router.post("/query", response_model=QueryResponse)
def run_analytics_query(
    payload: NLQueryRequest,
    db: Session | None = Depends(_optional_db),
    service: AnalyticsService = Depends(get_analytics_service),
) -> QueryResponse:
    """Execute a natural-language marketing analytics query without WhatsApp."""
    return service.answer_question(
        question=payload.question,
        metadata_session=db,
    )
