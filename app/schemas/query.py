"""Schemas for natural-language query requests, Groq structured output, and API responses."""

from typing import Any

from pydantic import BaseModel, Field


class NLQueryRequest(BaseModel):
    """Request body for POST /api/query."""

    question: str = Field(..., min_length=1, max_length=1000, description="Natural-language analytics question.")
    sender_id: str | None = Field(default=None, description="Optional caller identifier.")


class SQLGenerationResult(BaseModel):
    """Structured JSON output expected from Groq NL-to-SQL generation."""

    intent: str = Field(..., description="Classified analytics intent.")
    sql_query: str | None = Field(default=None, description="Parameterized PostgreSQL SELECT query.")
    query_parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Named bind parameters for the SQL query.",
    )
    date_range: str | None = Field(default=None, description="Human-readable date range applied.")
    metric: str | None = Field(default=None, description="Primary metric requested.")
    explanation: str = Field(default="", description="Short explanation of what the query computes.")
    clarification_required: bool = Field(
        default=False,
        description="True when the question is ambiguous and needs user clarification.",
    )
    clarification_question: str | None = Field(
        default=None,
        description="Clarifying question to ask the user when clarification_required is True.",
    )


class QueryResponse(BaseModel):
    """Response payload returned by the analytics service and /api/query."""

    success: bool
    answer: str
    intent: str | None = None
    sql_query: str | None = None
    date_range: str | None = None
    metric: str | None = None
    row_count: int = 0
    rows: list[dict[str, Any]] = Field(default_factory=list)
    clarification_required: bool = False
    data_source: str | None = None
    last_synced_at: str | None = None
    error: str | None = None
