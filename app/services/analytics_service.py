"""End-to-end analytics query orchestration service."""

from datetime import date

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.analytics import QueryExecutionResult
from app.schemas.query import QueryResponse
from app.services.data_source_service import DataSourceService, get_data_source_service
from app.services.groq_service import GroqServiceError
from app.services.nl_to_sql import NLToSQLService
from app.services.query_executor import SafeQueryExecutor
from app.services.response_formatter import ResponseFormatter
from app.services.sql_validator import SQLValidationError

logger = get_logger(__name__)


class AnalyticsService:
    """Coordinates NL-to-SQL generation, source isolation, validation, execution, and formatting."""

    def __init__(
        self,
        nl_to_sql: NLToSQLService | None = None,
        executor: SafeQueryExecutor | None = None,
        formatter: ResponseFormatter | None = None,
        settings: Settings | None = None,
        data_source_service: DataSourceService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.nl_to_sql = nl_to_sql or NLToSQLService(settings=self.settings)
        self.executor = executor or SafeQueryExecutor(settings=self.settings)
        self.formatter = formatter or ResponseFormatter(settings=self.settings)
        self.data_source_service = data_source_service or get_data_source_service()

    def answer_question(
        self,
        question: str,
        metadata_session: Session | None = None,
        reference_date: date | None = None,
    ) -> QueryResponse:
        """Process a natural-language analytics question against the active data source."""
        if metadata_session is not None:
            self.data_source_service.sync_from_db(metadata_session)
        active_source = self.data_source_service.active_source
        last_synced_str: str | None = None

        cleaned_question = question.strip()
        if not cleaned_question:
            return QueryResponse(
                success=False,
                answer="Please send a valid marketing analytics question.",
                data_source=active_source,
                error="Empty question",
            )

        if metadata_session is not None:
            available, reason, last_synced_at = self.data_source_service.validate_source_available(
                active_source, metadata_session
            )
            if last_synced_at is not None:
                last_synced_str = last_synced_at.isoformat()
            if not available:
                msg = reason or f"Active data source '{active_source}' is unavailable."
                return QueryResponse(
                    success=False,
                    answer=msg,
                    data_source=active_source,
                    last_synced_at=last_synced_str,
                    error=msg,
                )

        try:
            gen_result = self.nl_to_sql.convert(
                question=cleaned_question,
                session=metadata_session,
                reference_date=reference_date,
                data_source=active_source,
            )
        except GroqServiceError as exc:
            logger.error("NL-to-SQL generation error: %s", exc)
            return QueryResponse(
                success=False,
                answer="I couldn't process your question right now. Please try again in a moment.",
                data_source=active_source,
                last_synced_at=last_synced_str,
                error=str(exc),
            )

        if gen_result.clarification_required:
            answer = self.formatter.format_result(
                gen_result,
                QueryExecutionResult(),
                data_source=active_source,
                last_synced_at=last_synced_str,
            )
            return QueryResponse(
                success=True,
                answer=answer,
                intent=gen_result.intent,
                date_range=gen_result.date_range,
                metric=gen_result.metric,
                clarification_required=True,
                data_source=active_source,
                last_synced_at=last_synced_str,
            )

        if not gen_result.sql_query:
            return QueryResponse(
                success=False,
                answer="I couldn't translate that into an analytics query. Could you rephrase your question?",
                intent=gen_result.intent,
                data_source=active_source,
                last_synced_at=last_synced_str,
                error="No SQL query generated",
            )

        params = dict(gen_result.query_parameters)
        if ":data_source" in gen_result.sql_query:
            params["data_source"] = active_source

        try:
            exec_result = self.executor.execute(
                sql=gen_result.sql_query,
                parameters=params,
                required_data_source=active_source,
            )
        except SQLValidationError as exc:
            logger.warning("SQL validation rejected query: %s", exc)
            return QueryResponse(
                success=False,
                answer="I couldn't safely run that query. Please rephrase your analytics question.",
                intent=gen_result.intent,
                data_source=active_source,
                last_synced_at=last_synced_str,
                error=f"SQL validation failed: {exc}",
            )
        except Exception as exc:
            logger.error("Query execution failed: %s", exc)
            return QueryResponse(
                success=False,
                answer="There was an issue querying the marketing database. Please try again.",
                intent=gen_result.intent,
                data_source=active_source,
                last_synced_at=last_synced_str,
                error="Database execution error",
            )

        answer = self.formatter.format_result(
            gen_result,
            exec_result,
            data_source=active_source,
            last_synced_at=last_synced_str,
        )
        return QueryResponse(
            success=True,
            answer=answer,
            intent=gen_result.intent,
            sql_query=gen_result.sql_query,
            date_range=gen_result.date_range,
            metric=gen_result.metric,
            row_count=exec_result.row_count,
            rows=exec_result.rows,
            clarification_required=False,
            data_source=active_source,
            last_synced_at=last_synced_str,
        )
