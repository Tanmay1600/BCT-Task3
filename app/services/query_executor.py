"""Safe, read-only parameterized SQL query executor."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.database.connection import readonly_session
from app.schemas.analytics import QueryExecutionResult
from app.services.sql_validator import SQLValidator

logger = get_logger(__name__)


def _serialize_value(val: Any) -> Any:
    """Convert database types to JSON-safe Python primitives."""
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, (date, datetime)):
        return val.isoformat()
    return val


class SafeQueryExecutor:
    """Validates SQL with SQLValidator and executes it in a read-only transaction."""

    def __init__(
        self,
        validator: SQLValidator | None = None,
        settings: Settings | None = None,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.validator = validator or SQLValidator(max_rows=self.settings.sql_max_rows)
        self.session_factory = session_factory

    def execute(
        self,
        sql: str,
        parameters: dict[str, Any] | None = None,
        required_data_source: str | None = None,
    ) -> QueryExecutionResult:
        """Validate and execute a read-only SQL query with bound parameters."""
        params = parameters or {}
        validated = self.validator.validate(
            sql,
            params,
            required_data_source=required_data_source,
        )
        bound_params = {k: params[k] for k in validated.parameter_names}

        with readonly_session(
            session_factory=self.session_factory,
            timeout_seconds=self.settings.sql_query_timeout_seconds,
        ) as session:
            result = session.execute(text(validated.sql), bound_params)
            columns = list(result.keys())
            raw_rows = result.fetchmany(self.settings.sql_max_rows + 1)
            truncated = len(raw_rows) > self.settings.sql_max_rows
            limited_rows = raw_rows[: self.settings.sql_max_rows]

            rows = [
                {col: _serialize_value(val) for col, val in zip(columns, row)}
                for row in limited_rows
            ]

            return QueryExecutionResult(
                columns=columns,
                rows=rows,
                row_count=len(rows),
                truncated=truncated,
            )
