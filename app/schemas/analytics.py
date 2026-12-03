"""Schemas for analytics query execution results."""

from typing import Any

from pydantic import BaseModel, Field


class QueryExecutionResult(BaseModel):
    """Result returned by SafeQueryExecutor."""

    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
